"""Synthetic NetBird services on a private frontend peer. No public listener."""

import contextlib
import os
import secrets
import subprocess
import time
from pathlib import Path

if __package__:
    from . import pilot
else:
    import pilot

PROXY = "netbirdio/reverse-proxy:0.85.2@sha256:18c335ee67f6bb986efaf0f5d7a11352e58ea01c2af76e5b44ef6936d7a9a8a1"
PYTHON = (
    "python@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e"
)
DOMAIN = "workspace-test.invalid"
SERVICES = "/api/reverse-proxies/services"
TOKENS = "/api/reverse-proxies/proxy-tokens"
CLUSTERS = "/api/reverse-proxies/clusters"


def service_specs(peers, groups, *, deployment=None):
    cfg = deployment or pilot.profile()

    def target(role, port, path):
        return {
            "target_id": peers[role],
            "target_type": "peer",
            "path": path,
            "protocol": "https",
            "port": port,
            "enabled": True,
            "access_action": "inherit",
            "options": {"skip_tls_verify": False},
        }

    def service(label, group, targets):
        return {
            "name": "DOD " + label,
            "domain": label + "." + (cfg.domain if deployment else DOMAIN),
            "mode": "http",
            "enabled": True,
            "pass_host_header": True,
            "targets": targets,
            "auth": {
                "bearer_auth": {"enabled": True, "distribution_groups": [groups[group]]}
            },
        }

    desktops = (
        [(m.desktop, m.tester_group, m.peer_prefix + "-guests") for m in cfg.profiles()]
        if deployment
        else [("desk", cfg.provider_group, "guests")]
    )
    allowed = [groups["DOD users"], *(groups[group] for _, group, _ in desktops)]
    destinations = [peers["broker"], *(peers[key] for _, _, key in desktops)]
    if any(
        len(set(values)) != len(values) or not all(values)
        for values in (allowed, destinations)
    ):
        raise ValueError("Expected a separate peer and group for each desktop")
    services = [
        service(
            cfg.workspace if deployment else "workspace",
            "DOD users",
            [target("broker", 8445, "/")],
        ),
    ]
    for label, group, key in desktops:
        services.append(
            service(
                label,
                group,
                [
                    target("broker", 8445, "/workspace"),
                    target(key, 8444, "/open"),
                    target(key, 8443, "/"),
                ],
            )
        )
    return services


# Run on the mobile peer with the test CA. Never follow a redirect or print state.
CHECK = r"""
import http.client,re,ssl,sys,socket,time,urllib.parse
ip,host,path,method,issuer,phase=sys.argv[1:]
tls=ssl.create_default_context(cafile='/trust.crt')
# Management can report the cluster as online before the first TCP listener
# opens. Wait only for that listener. Never retry a request or a TLS error.
deadline=time.monotonic()+20
while True:
    try:
        raw=socket.create_connection((ip,443),timeout=6)
        break
    except ConnectionRefusedError:
        if phase != "startup" or time.monotonic() >= deadline:
            raise
        time.sleep(0.25)
with raw:
    with tls.wrap_socket(raw,server_hostname=host) as sock:
        headers = [
            method+' '+path+' HTTP/1.1', 'Host: '+host, 'Accept: text/html',
            'Content-Length: 0', 'Connection: close',
        ]
        if method == 'POST':
            headers.extend(['Origin: https://'+host, 'X-DOD-Request: 1',
                            'X-NetBird-User: test@example.invalid'])
        sock.sendall(('\r\n'.join(headers)+'\r\n\r\n').encode())
        reply=http.client.HTTPResponse(sock)
        reply.begin()
        location=urllib.parse.urlsplit(reply.getheader("Location",""))
        params=urllib.parse.parse_qs(location.query,keep_blank_values=True)
        expected = {
            'client_id': ['netbird-dashboard'],
            'response_type': ['code'],
            'redirect_uri': [issuer+'/api/reverse-proxy/callback'],
            'scope': ['openid profile email'],
            'code_challenge_method': ['S256'],
        }
        if (reply.status != 302 or location.scheme != 'https'
                or location.netloc != urllib.parse.urlsplit(issuer).netloc or location.path != '/oauth2/auth'
                or location.fragment or set(params) != set(expected) | {'state','code_challenge'}
                or any(params.get(k) != v for k,v in expected.items())
                or len(params['state']) != 1 or not params['state'][0]
                or len(params['code_challenge']) != 1
                or not re.fullmatch('[A-Za-z0-9_-]{43}', params['code_challenge'][0])):
            sys.exit("Expected private NetBird OIDC redirect with S256 PKCE")
        print("sign-in required")
"""


def check(docker, names, addresses, groups, folder, label):
    if (
        pilot.api(SERVICES)
        or any(not row["revoked"] for row in pilot.api(TOKENS) or [])
        or pilot.api(CLUSTERS)
    ):
        raise ValueError("Expected an isolated pilot with no proxy registrations")
    if os.getuid() != 1000:
        raise ValueError("Test container needs a certificate readable by uid 1000")
    peers = {
        r: p["id"]
        for p in pilot.api("/api/peers")
        for r, n in names.items()
        if p["name"] == n
    }
    specs = service_specs(peers, groups)
    certs = Path(folder) / "proxy"
    certs.mkdir()
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=" + DOMAIN,
            "-addext",
            "subjectAltName=DNS:*." + DOMAIN + ",DNS:" + DOMAIN,
            "-keyout",
            str(certs / "tls.key"),
            "-out",
            str(certs / "tls.crt"),
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    name = "dod-proxy-" + secrets.token_hex(5)
    token = pilot.api(TOKENS, "POST", {"name": name, "expires_in": 3600})

    # Attempt every cleanup even if one operation fails.
    def remove_cluster():
        if any(c["address"] == DOMAIN for c in pilot.api(CLUSTERS) or []):
            pilot.api(CLUSTERS + "/" + DOMAIN, "DELETE")

    with contextlib.ExitStack() as cleanup:
        cleanup.callback(remove_cluster)
        cleanup.callback(pilot.api, TOKENS + "/" + token["id"], "DELETE")
        p = subprocess.run(
            [
                "docker",
                "run",
                "--detach",
                "--label",
                label,
                "--network",
                "container:" + names["frontend"],
                "--name",
                name,
                "--security-opt=no-new-privileges",
                "--cpus=0.75",
                "--memory=384m",
                "-v",
                f"{certs}:/certs:ro",
                "-v",
                f"{pilot.PRIVATE}/tls.crt:/trust.crt:ro",
                "-e",
                "SSL_CERT_FILE=/trust.crt",
                "-e",
                "NB_PROXY_TOKEN",
                "-e",
                "NB_PROXY_MANAGEMENT_ADDRESS=" + pilot.local_origin(),
                "-e",
                "NB_PROXY_DOMAIN=" + DOMAIN,
                "-e",
                "NB_PROXY_ADDRESS=" + addresses["frontend"] + ":443",
                "-e",
                "NB_PROXY_CERTIFICATE_DIRECTORY=/certs",
                "-e",
                "NB_PROXY_SUPPORTS_CUSTOM_PORTS=false",
                # These disposable routes have no geographic rules. Do not
                # wait for a new GeoLite download on each isolated run.
                "-e",
                "NB_PROXY_DISABLE_GEOLOCATION=true",
                PROXY,
            ],
            env=dict(os.environ, NB_PROXY_TOKEN=token["plain_token"]),
            capture_output=True,
            check=False,
            text=True,
            timeout=90,
        )
        if p.returncode:
            raise RuntimeError("Could not launch isolated proxy")
        cid = p.stdout.strip()
        cleanup.callback(docker, "rm", "-f", cid)
        for _ in range(25):
            clusters = pilot.api(CLUSTERS) or []
            if any(c["address"] == DOMAIN and c["online"] for c in clusters):
                break
            if docker("inspect", "-f", "{{.State.Running}}", cid) != "true":
                break
            time.sleep(1)
        else:
            raise RuntimeError("No proxy heartbeat")
        if not any(c["address"] == DOMAIN and c["online"] for c in clusters):
            raise RuntimeError("Proxy did not register")
        for spec in specs:
            response = pilot.api(SERVICES, "POST", spec)
            cleanup.callback(pilot.api, SERVICES + "/" + response["id"], "DELETE")
            actual = pilot.api(SERVICES + "/" + response["id"])
            bearer = actual["auth"]["bearer_auth"]
            if (
                bearer != spec["auth"]["bearer_auth"]
                or not actual["pass_host_header"]
                or len(actual["targets"]) != len(spec["targets"])
                or any(
                    t.get("access_action", "inherit") != "inherit"
                    or (t.get("options") or {}).get("skip_tls_verify")
                    for t in actual["targets"]
                )
            ):
                raise ValueError("Unexpected authentication or TLS policy")
        print("Proxy registered. SSO readback passed.")
        phase = "startup"
        for spec in specs:
            probes = [("GET", t["path"]) for t in spec["targets"]]
            if spec["domain"] == "desk." + DOMAIN:
                probes.append(("POST", "/workspace/wake"))
            for method, path in probes:
                result = docker(
                    "run",
                    "--rm",
                    "--label",
                    label,
                    "--network",
                    "container:" + names["mobile"],
                    "--security-opt=no-new-privileges",
                    "--memory=96m",
                    "--cpus=0.5",
                    "-v",
                    f"{certs}/tls.crt:/trust.crt:ro",
                    PYTHON,
                    "python",
                    "-B",
                    "-c",
                    CHECK,
                    addresses["frontend"],
                    spec["domain"],
                    path,
                    method,
                    pilot.local_origin(),
                    phase,
                    timeout=90,
                )
                if result != "sign-in required":
                    raise RuntimeError("Expected private NetBird OIDC redirect")
                phase = "ready"
                print("PASS", spec["name"], method, path, "requires sign-in")
