"""Issue one pending desktop certificate on the original, stopped split gateway."""

import fcntl
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

if __package__:
    from pilot import deployment
else:
    import deployment

CA = "acme-v02.api.letsencrypt.org-directory"
EXTENSIONS = ("crt", "key", "json")
CADDY = """{
    admin off
    persist_config off
    auto_https disable_redirects
    cert_issuer acme {
        dir https://acme-v02.api.letsencrypt.org/directory
        dns cloudflare {env.CLOUDFLARE_API_TOKEN}
        propagation_delay 35s
        propagation_timeout -1
    }
}
https://HOSTNAME:9443 {
    bind 127.0.0.1
    respond 404
}
"""


def require(ok):
    if not ok:
        raise ValueError("Check the pending desktop, private issuer and credentials")


def private(path, *, folder=False):
    mode = path.lstat()
    require(
        path.resolve() == path
        and mode.st_uid == os.getuid()
        and not mode.st_mode & 0o077
    )
    if folder:
        require(stat.S_ISDIR(mode.st_mode))
    else:
        require(
            stat.S_ISREG(mode.st_mode)
            and mode.st_nlink == 1
            and 0 < mode.st_size <= 131072
        )
    return path


def cli(*args, timeout=20):
    return subprocess.run(
        args, check=True, timeout=timeout, capture_output=True
    ).stdout.strip()


def verify(folder, name):
    private(folder, folder=True)
    paths = [private(folder / (name + "." + ext)) for ext in EXTENSIONS]
    cert, key, meta = paths
    metadata = json.loads(meta.read_bytes(), object_pairs_hook=deployment.unique)
    require(set(metadata) == {"sans", "issuer_data"} and metadata["sans"] == [name])
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password=b"")
    cli(
        "openssl",
        "verify",
        "-purpose",
        "sslserver",
        "-verify_hostname",
        name,
        "-untrusted",
        cert,
        cert,
    )
    cli("openssl", "x509", "-noout", "-in", cert, "-checkend", "604800")
    require(
        cli("openssl", "x509", "-noout", "-in", cert, "-ext", "subjectAltName")
        .splitlines()[-1]
        .strip()
        == b"DNS:" + name.encode()
    )
    return paths


def check_dns(zone, name, token):
    def read(path):
        conn = urllib.request.Request(
            "https://api.cloudflare.com/client/v4/" + path,
            headers={"Authorization": "Bearer " + token},
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect
        )
        with opener.open(conn, timeout=12) as res:
            data = json.load(res)
        require(data["success"] is True)
        return data["result"]

    (record,) = read("zones?" + urllib.parse.urlencode({"name": zone}))
    require(
        record["name"] == zone
        and record["status"] == "active"
        and re.fullmatch("[0-9a-f]{32}", record["id"])
    )
    for fqdn in (name, "_acme-challenge." + name):
        require(
            read(
                "zones/"
                + record["id"]
                + "/dns_records?"
                + urllib.parse.urlencode({"name": fqdn})
            )
            == []
        )


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def issue(private_root, env, name, dns, folder):
    # A separate data tree contains only the existing ACME account and the
    # pending certificate. Neither the old gateway nor the controller starts.
    print("step=isolated-issuer", file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory(dir=private_root) as tmp:
        temp = Path(tmp)
        account = private(private_root / "data/caddy/acme" / CA, folder=True)
        for item in account.rglob("*"):
            private(item, folder=item.is_dir())
        shutil.copytree(account, temp / "data/caddy/acme" / CA)
        config = temp / "Caddyfile"
        config.write_text(CADDY.replace("HOSTNAME", name))
        container = "dod-issue-" + os.urandom(12).hex()
        command = [
            "docker",
            "run",
            "--pull=never",
            "--rm",
            "--name",
            container,
            "--log-driver=none",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--cap-drop=ALL",
            # Match the pinned Caddy executable's file capability.
            "--cap-add=NET_BIND_SERVICE",
            "--pids-limit=96",
            "--memory=192m",
            "--cpus=0.75",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--tmpfs",
            "/tmp:mode=1777",
            "-e",
            "XDG_CONFIG_HOME=/tmp",
            "-e",
            "XDG_DATA_HOME=/data",
            "-v",
            str(temp / "data") + ":/data",
            "-v",
            str(config) + ":/etc/caddy/Caddyfile:ro",
            "-v",
            str(dns) + ":/run/secrets/dns:ro",
            "--entrypoint",
            "/bin/sh",
            env["DOD_CADDY_IMAGE"],
            "-ec",
            'export CLOUDFLARE_API_TOKEN="$(cat /run/secrets/dns)"; exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile',
        ]
        validation = [*command[:-1], command[-1].replace("caddy run", "caddy validate")]
        print("step=validate-image", file=sys.stderr, flush=True)
        cli(*validation)
        print("step=acme", file=sys.stderr, flush=True)
        with subprocess.Popen(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as proc:
            root = temp / "data/caddy/certificates" / CA / name
            try:
                for _ in range(100):
                    require(proc.poll() is None)
                    if all((root / (name + "." + ext)).is_file() for ext in EXTENSIONS):
                        print("step=verify-new-cert", file=sys.stderr, flush=True)
                        verify(root, name)
                        break
                    time.sleep(2)
                else:
                    raise TimeoutError
            finally:
                if proc.poll() is None:
                    cli("docker", "stop", "--time", "12", container, timeout=25)
                proc.wait(timeout=15)
        files = verify(root, name)
        require(not os.path.lexists(folder))
        stage = temp / "checked"
        stage.mkdir(mode=0o700)
        for file in files:
            shutil.copyfile(file, stage / file.name)
        verify(stage, name)
        stage.rename(folder)


def run(site, name, apply):
    os.umask(0o077)
    require(not apply or (not sys.stdout.isatty() and not sys.stdin.isatty()))
    root = Path.cwd()
    require(root == Path.home() / "dod-private-edge" and os.getuid() != 0)
    cfg = deployment.load(root / "deployment.json")
    require(
        cfg.fingerprint() == site
        and name.endswith("." + cfg.domain)
        and re.fullmatch(deployment.LABEL + "\\." + re.escape(cfg.domain), name)
        and name not in cfg.plan()["dns"]
    )
    directory = private(root / "private", folder=True)
    env = deployment.unique(
        [
            l.split("=", 1)
            for l in private(directory / "edge.env").read_text().splitlines()
            if "=" in l
        ]
    )
    image = env["DOD_CADDY_IMAGE"]
    require(
        re.fullmatch("sha256:[a-f0-9]{64}", image)
        and env["DOD_UID"] == str(os.getuid())
        and env["DOD_GID"] == str(os.getgid())
    )
    require(not cli("docker", "ps", "-q", "--filter", "name=dod-"))
    dns = private(Path(env["DOD_DNS_FILE"]))
    token = dns.read_text().strip()
    require(
        re.fullmatch(r"(?:[A-Za-z0-9_-]{35,50}|cf[au]t_[A-Za-z0-9_-]{30,256})", token)
    )
    pending = directory / "pending-certificates"
    folder = pending / name
    with private(directory / "edge.env").open() as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print("step=issuer-dns", file=sys.stderr, flush=True)
        check_dns(cfg.zone, name, token)
        if not os.path.lexists(folder):
            if not apply:
                print("ready")
                return
            pending.mkdir(exist_ok=True, mode=0o700)
            private(pending, folder=True)
            issue(directory, env, name, dns, folder)
            print("step=check-cleanup", file=sys.stderr, flush=True)
            check_dns(cfg.zone, name, token)
        private(pending, folder=True)
        files = verify(folder, name)
        if not apply:
            print("retained")
            return
        # Only the named certificate, key and Caddy metadata cross pinned SSH.
        print(json.dumps({p.suffix[1:]: p.read_text() for p in files}))


def install(site, name, data):
    """Receive only an unassigned leaf and matching key on the transferred gateway."""
    os.umask(0o077)
    root = Path.cwd()
    require(root == Path.home() / "dod-private-edge" and os.getuid() != 0)
    cfg = deployment.load(root / "deployment.json")
    require(
        cfg.fingerprint() == site
        and name not in cfg.plan()["dns"]
        and re.fullmatch(deployment.LABEL + "\\." + re.escape(cfg.domain), name)
    )
    directory = private(root / "private", folder=True)
    parent = private(directory / "data/caddy/certificates", folder=True)
    target = private(parent / CA, folder=True)
    require(not list(parent.glob("*/" + name)))
    payload = json.loads(data, object_pairs_hook=deployment.unique)
    require(set(payload) == set(EXTENSIONS))
    print("step=stage-certificate", file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        folder = Path(tmp) / name
        folder.mkdir(mode=0o700)
        for ext, content in payload.items():
            require(isinstance(content, str) and 0 < len(content) <= 131072)
            with (folder / (name + "." + ext)).open("x") as file:
                file.write(content)
        verify(folder, name)
        require(
            not os.path.lexists(target / name)
            and deployment.load(root / "deployment.json") == cfg
        )
        folder.rename(target / name)
    verify(target / name, name)
    print("verified")


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], sys.argv[3] == "issue")
