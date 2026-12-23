"""Validate the generated two-desktop edge with the controller's local Caddy image."""

import hashlib
import json
import os
import re
import runpy
import secrets
import ssl
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import deployment
from clinic_routes import clinical_routes


def output(*args):
    return subprocess.check_output(args, timeout=15, text=True).strip()


COMMAND = [
    "15",
    "caddy",
    "validate",
    "--config",
    "/etc/caddy/Caddyfile",
    "--adapter",
    "caddyfile",
]


MAC_CHECK = ["15", "/bin/sh", "/run/routes/verify-local"]
# Keep the private listener inside a disposable network namespace. Both
# reverse proxies deliberately have no upstream, so 502 proves the route was
# selected. No user, token, resolver, real certificate or clinic is involved.
PROBE = r"""
set -eu
caddy run --config /etc/caddy/Caddyfile --adapter caddyfile &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
request() {
    curl -q --noproxy '*' --max-time 2 -sS -o /dev/null -w '%{http_code}' \
        --cacert "${SYSTEM_CA:-/run/site/$1.crt}" --resolve "$2:$PORT:$3" \
        -H 'X-DOD-Clinic: api' -H 'X-NetBird-User: invalid@example.invalid' \
        -X "$4" "https://$2:$PORT$5"
}
i=0
for host in $BROWSER_NAMES; do
    if [ "$i" = 0 ]; then
        n=0
        until [ "$(request "$i" "$host" 127.0.0.3 GET /_pilot/tls 2>/dev/null)" = 204 ]; do
            kill -0 "$pid"
            n=$((n+1))
            [ "$n" -lt 40 ] || exit 1
            sleep 0.1
        done
    fi
    [ "$(request "$i" "$host" 127.0.0.3 GET /_pilot/tls)" = 204 ]
    case "$host" in
        "$DOD_CLINIC_HOST")
            [ "$(request "$i" "$host" 127.0.0.3 POST /oauth2/default/token)" = 403 ]
            [ "$(request "$i" "$host" 127.0.0.3 GET /apis/default/fhir/Patient)" = 403 ]
            [ "$(request "$i" "$host" 127.0.0.3 GET /apis/default/fhir/ProviderOnboarding)" = 403 ]
            [ "$(request "$i" "$host" 127.0.0.1 GET /apis/default/fhir/ProviderOnboarding)" = 403 ]
            api() {
                curl -q --noproxy '*' --max-time 2 -sS -o /dev/null -w '%{http_code}' \
                    --cacert "${SYSTEM_CA:-/run/site/$i.crt}" --unix-socket "$socket" \
                    -H 'X-DOD-Clinic: token' -X "$1" "https://$host:$PORT$2"
            }
            for listener in $CLINIC_LISTENERS; do
                socket="/run/ingress/${listener%:*}.sock"
                [ -S "$socket" ]
                case "${listener#*:}" in
                    credentialing) patient=403; queue=502 ;;
                    search) patient=502; queue=403 ;;
                    *) exit 1 ;;
                esac
                [ "$(api GET /apis/default/fhir/Patient)" = "$patient" ]
                [ "$(api GET /apis/default/fhir/ProviderOnboarding)" = "$queue" ]
                [ "$(api GET /apis/default/fhir/LicenseVerification/access)" = 502 ]
                [ "$(api POST /apis/default/fhir/ProviderOnboarding)" = 403 ]
                [ "$(api POST /oauth2/default/token)" = 403 ]
            done
            [ "$(request "$i" "$host" 127.0.0.1 POST /oauth2/default/token)" = 502 ]
            ;;
        "$DOD_LOGIN_HOST")
            [ "$(request "$i" "$host" 127.0.0.3 GET /api/users)" = 503 ]
            ;;
        *)
            [ "$(request "$i" "$host" 127.0.0.3 GET /)" = 502 ]
            [ "$(request "$i" "$host" 127.0.0.1 GET /)" = 503 ]
            ;;
    esac
    i=$((i+1))
done
[ "$i" = "$EXPECTED_HOSTS" ]
"""


def retained(image, base, expected):
    """Confirm the recorded local build before starting a validation container."""
    if not re.fullmatch("sha256:[0-9a-f]{64}", image):
        raise ValueError("Use the recorded full image ID")
    tag = "dod-workspace-caddy:arm64-" + image[7:27]
    item, parent = json.loads(output("docker", "image", "inspect", image, base))

    def settings(entry):
        return {k: v for k, v in entry["Config"].items() if k != "Image"}

    layers = item["RootFS"]["Layers"]
    if (
        item["Id"] != image
        or parent["Id"] != base
        or tag not in (item["RepoTags"] or [])
        or layers[:-1] != parent["RootFS"]["Layers"]
        or settings(item) != settings(parent)
    ):
        raise ValueError("Expected the approved local Caddy build and pinned base")
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
        file = Path(tmp) / "caddy"
        cid = output("docker", "create", "--network=none", "--pull=never", image)
        try:
            output("docker", "cp", cid + ":/usr/bin/caddy", str(file))
            if (
                file.is_symlink()
                or not file.is_file()
                or file.stat().st_size > 80 * 2**20
                or hashlib.sha256(file.read_bytes()).hexdigest() != expected
            ):
                raise ValueError("Unexpected retained Caddy executable")
        finally:
            output("docker", "rm", cid)


def abandoned(info, image, home):
    """An interrupted create may only become visible after the SSH check exits."""
    label = (info["Config"].get("Labels") or {}).get("dod.route-check", "")
    if not (
        re.fullmatch("[0-9a-f]{32}", label)
        and info["State"]["Status"] == "created"
        and info["Image"] == image
        and info["HostConfig"]["AutoRemove"]
        and info["HostConfig"]["ReadonlyRootfs"]
        and info["HostConfig"]["NetworkMode"] == "none"
        and info["Config"]["User"] == f"{os.getuid()}:{os.getgid()}"
        and info["Path"] == "/usr/bin/timeout"
        and (info["Args"] == COMMAND or info["Args"] == MAC_CHECK)
    ):
        return False
    mounts = info["Mounts"]
    mac = info["Args"] == MAC_CHECK
    if len(mounts) != (5 if mac else 4) or any(
        m["Type"] != "bind" or m["RW"] for m in mounts
    ):
        return False
    paths = {m["Destination"]: Path(m["Source"]) for m in mounts}
    if "/run/routes" not in paths:
        return False
    base = paths["/run/routes"].parent
    return (
        base.parent == home
        and re.fullmatch(r"\.dod-route-check\.[a-zA-Z0-9]{8}", base.name) is not None
        and paths
        == {
            "/etc/caddy/Caddyfile": base / ("Caddyfile.local" if mac else "Caddyfile"),
            **({"/run/site": base / "site"} if mac else {}),
            "/run/routes": base / "pair",
            "/run/controller.crt": base / "pair/proxy.crt",
            "/run/clinical": base / "pair/clinical",
        }
        and not os.path.lexists(base)
    )


def cleanup_previous(image):
    # No broad prune. A concurrent check still has its private staging directory.
    ids = output(
        "docker",
        "container",
        "ls",
        "-aq",
        "--no-trunc",
        "--filter",
        "label=dod.route-check",
        "--filter",
        "status=created",
    ).split()
    if not ids:
        return
    if not all(re.fullmatch("[0-9a-f]{64}", i) for i in ids):
        raise ValueError("Unexpected validator reference")
    rows = json.loads(output("docker", "container", "inspect", *ids))
    for info in rows:
        if info["Id"] in ids and abandoned(info, image, Path.home()):
            output("docker", "container", "rm", info["Id"])


def validate(args):
    # A Docker client can time out after create but before start. --rm only
    # applies after the container runs. Never force-remove a running container.
    label = "dod.route-check=" + secrets.token_hex(16)
    try:
        subprocess.run(
            ["docker", "run", "--label", label, *args],
            check=True,
            timeout=60,
        )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        try:
            created = output(
                "docker",
                "container",
                "ls",
                "-aq",
                "--no-trunc",
                "--filter",
                "label=" + label,
                "--filter",
                "status=created",
            )
            if re.fullmatch("[0-9a-f]{64}", created):
                output("docker", "container", "rm", created)
        except (OSError, subprocess.SubprocessError):
            # Preserve the launch error even when the engine is unavailable.
            print("edge-cleanup=unconfirmed", file=sys.stderr)
        raise


def check(image=None):
    if image is None:
        (edge,) = output(
            "docker",
            "ps",
            "-q",
            "--filter",
            "label=com.docker.compose.project=dod-private-edge",
            "--filter",
            "label=com.docker.compose.service=tls",
        ).split()
        image = output("docker", "inspect", "-f", "{{.Image}}", edge)
    if not re.fullmatch("sha256:[a-f0-9]{64}", image):
        raise ValueError("Missing pinned edge image")
    cleanup_previous(image)
    # Operate only inside the new temporary check directory. No live TLS
    # material, DNS credentials or network access for the validation container.
    folder = Path.cwd() / "pair"
    folder.mkdir(mode=0o700)
    cfg = deployment.load(Path("deployment.json"))
    second_id = next(i for i in range(100, 103) if i not in (cfg.vmid, cfg.template))
    second_ip = next(
        str(ip)
        for ip in cfg.subnet.hosts()
        if str(ip) not in (cfg.gateway, cfg.guest_ip, cfg.frontend_ip)
    )
    pair = replace(
        cfg,
        zone="example.invalid",
        domain="pair.example.invalid",
        workspace="portal",
        desktop="primary",
        login="login",
        clinic="clinic",
        provider_group="Test providers",
        tester_group="Primary staff",
        provider_client="primary-user",
        additional_desktops=(
            deployment.Desktop(
                "secondary", second_id, second_ip, "secondary-user", "Other staff"
            ),
        ),
    )
    (folder / "site.json").write_text(json.dumps(pair.settings()))
    sites = dict(
        line.split("=", 1)
        for line in output(
            sys.executable, "-B", "deployment.py", "edge", str(folder / "site.json")
        ).splitlines()
    )
    if set(sites["DOD_SITES"].split(", ")) != {
        "https://" + name + ("" if pair.https_port == 443 else f":{pair.https_port}")
        for name in pair.plan()["dns"]
    }:
        raise ValueError("Missing desktop authority")
    cert = folder / "proxy.crt"
    names = [pair.host("workspace"), *(m.host("desktop") for m in pair.profiles())]
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=" + pair.domain,
            "-addext",
            "subjectAltName=DNS:" + ",DNS:".join(names),
            "-keyout",
            "/dev/null",
            "-out",
            cert,
        ],
        check=True,
        timeout=10,
        stderr=subprocess.DEVNULL,
    )
    routes = runpy.run_path("render-routes")["render"](pair, cert, 28443)
    for name in names:
        if (
            routes.count("host " + name + "\n") != 1
            or routes.count("tls_server_name " + name + "\n") != 1
        ):
            raise ValueError("Incorrect virtual host or upstream TLS name")
    (folder / "employees.caddy").write_text(routes)
    clinical = folder / "clinical"
    clinical.mkdir(mode=0o700)
    (clinical / "clinic.caddy").write_text(clinical_routes(pair))
    root = Path.cwd()
    args = arguments(image, folder, clinical, cert, sites, "172.20.0.0/24")
    validate(
        [
            "-v",
            str(root / "Caddyfile") + ":/etc/caddy/Caddyfile:ro",
            "-e",
            "CLOUDFLARE_API_TOKEN=" + "test" * 10,
            "-e",
            "DOD_PRIVATE_IP=100.64.0.10",
            *args,
            *COMMAND,
        ]
    )
    # The Mac serves a separate certificate per name. Exercise the actual
    # renderer and TLS loader with private, synthetic input and no DNS token.
    import mac_gateway

    for name in pair.plan()["dns"]:
        source = root / "data/caddy/certificates/test" / name
        source.mkdir(mode=0o700, parents=True)
        crt, key = (source / (name + "." + ext) for ext in ("crt", "key"))
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-days",
                "10",
                "-subj",
                "/CN=" + name,
                "-addext",
                "subjectAltName=DNS:" + name,
                "-keyout",
                key,
                "-out",
                crt,
            ],
            check=True,
            timeout=10,
            stderr=subprocess.DEVNULL,
        )
        crt.chmod(0o600)
        key.chmod(0o600)
    # A rejected final pair must leave no partially populated site directory.
    first = pair.plan()["dns"][0]
    seed = root / "data/caddy/certificates/test" / first
    last_key, last_cert = key.read_bytes(), crt.read_bytes()
    key.write_bytes((seed / (first + ".key")).read_bytes())
    try:
        mac_gateway.stage_pairs(root, pair)
    except ssl.SSLError:
        pass
    else:
        raise ValueError("Accepted a mismatched key")
    crt.write_bytes((seed / (first + ".crt")).read_bytes())
    try:
        mac_gateway.stage_pairs(root, pair)
    except (ValueError, subprocess.CalledProcessError):
        pass
    else:
        raise ValueError("Accepted another hostname")
    if (root / "site").exists():
        raise ValueError("Published an incomplete browser certificate set")
    key.unlink()
    crt.write_bytes(last_cert)
    try:
        mac_gateway.stage_pairs(root, pair)
    except FileNotFoundError:
        pass
    else:
        raise ValueError("Accepted missing private key")
    if (root / "site").exists():
        raise ValueError("Published partial credentials")
    key.write_bytes(last_key)
    key.chmod(0o600)
    mac_gateway.stage_pairs(root, pair)
    mac_gateway.stage_pairs(root, pair)
    (folder / "verify-local").write_text(PROBE)
    local = root / "Caddyfile.local"
    local.write_text(mac_gateway.caddy((root / "Caddyfile").read_text(), pair))
    verify_local(root, pair, args)


def arguments(image, folder, clinical, cert, sites, network):
    return [
        "--rm",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--cap-drop=ALL",
        "--cap-add=NET_BIND_SERVICE",
        "--security-opt=no-new-privileges",
        "--memory=128m",
        "--pids-limit=64",
        "--tmpfs",
        "/tmp:mode=1777,nosuid,nodev,noexec",
        "-v",
        str(folder) + ":/run/routes:ro",
        "-v",
        str(clinical) + ":/run/clinical:ro",
        "-v",
        str(cert) + ":/run/controller.crt:ro",
        "-e",
        "XDG_CONFIG_HOME=/tmp/config",
        "-e",
        "XDG_DATA_HOME=/tmp/data",
        "-e",
        "DOD_CONTROLLER_NET=" + network,
        *(arg for key, value in sites.items() for arg in ("-e", key + "=" + value)),
        "--entrypoint",
        "/usr/bin/timeout",
        image,
    ]


def verify_local(root, site, args):
    local = root / "Caddyfile.local"
    members = site.clinicians()
    listeners = " ".join(
        m.clinic_route() + ":" + (m.clinic_access or "search")
        for m in members
        if len(members) > 1
    )
    validate(
        [
            "-v",
            str(local) + ":/etc/caddy/Caddyfile:ro",
            "-v",
            str(root / "site") + ":/run/site:ro",
            "-e",
            "CLINIC_LISTENERS=" + listeners,
            "-e",
            "DOD_CONTROLLER_IP=127.0.0.2",
            "-e",
            "DOD_PRIVATE_IP=127.0.0.3",
            "-e",
            "BROWSER_NAMES=" + " ".join(site.plan()["dns"]),
            "-e",
            f"PORT={site.https_port}",
            "-e",
            f"EXPECTED_HOSTS={len(site.plan()['dns'])}",
            "--tmpfs",
            "/run/ingress:mode=1777,nosuid,nodev,noexec",
            "--log-driver=none",
            *args,
            *MAC_CHECK,
        ]
    )


def failure_kind(error):
    # Return only fixed diagnostics. Never print the constructed command.
    if isinstance(error, subprocess.TimeoutExpired):
        if error.cmd[:2] == ["docker", "run"]:
            return "docker-timeout"
        return "prerequisite-timeout"
    if isinstance(error, subprocess.CalledProcessError) and error.cmd[:2] == [
        "docker",
        "run",
    ]:
        if error.returncode == 124:
            return "validator-timeout"
        if error.returncode in (125, 126, 127):
            return "docker-launch"
        return "validation"
    return "setup"


if __name__ == "__main__":
    try:
        check()
    except (
        OSError,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        ValueError,
    ) as error:
        sys.exit("edge-failed=" + failure_kind(error))
