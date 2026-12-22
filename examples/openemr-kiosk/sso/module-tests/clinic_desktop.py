"""Disposable clinic VM adapter. No connection to the installed pilot or Google."""

import grp
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import access_check

SETTINGS = json.loads((HERE / "desktop.json").read_bytes())
ROOT = Path("/run/dod-launch")
OFFER = ROOT / "offer"
URL = "http://127.0.0.1:8765" + SETTINGS["mount"]


class LocalBroker:
    """Guest agent delivers the disposable broker response into tmpfs once."""

    def __call__(self):
        return (
            Path("/etc/dod-kiosk/asset").read_text().strip() == SETTINGS["asset"]
            and (HERE / "armed").is_file()
        )

    def claim(self, session, server, client):
        if (server, client) != (SETTINGS["server"], SETTINGS["client"]):
            return 403, b""
        try:
            data = json.loads(OFFER.read_bytes())
        except FileNotFoundError:
            return 425, b""
        OFFER.unlink()
        if data["session"] != session or data["asset"] != SETTINGS["asset"]:
            return 403, b""
        grant = data["grant"]
        if (grant["server"], grant["client_id"]) != (
            server,
            client,
        ) or "refresh_token" in grant:
            return 403, b""
        return 200, json.dumps(grant).encode()


def load():
    assert __debug__ and HERE == Path("/run/dod-clinic-test")
    assert not Path("/etc/netbird/config.json").exists()
    assert os.uname().nodename == SETTINGS["guest"]
    assert SETTINGS["server"] == "https://clinic.invalid/openemr"
    assert access_check.provider_identity(URL) == (
        SETTINGS["server"],
        SETTINGS["client"],
    )
    os.environ.update(
        DOD_INTERFACE="lo",
        DOD_LAUNCH_HOST=SETTINGS["host"],
        DOD_ASSIGNEE=SETTINGS["email"],
        DOD_PROXY_IP=SETTINGS["proxy"],
        DOD_ACCESS="directory",
        DOD_URL=URL,
        DOD_HANDOFF="1",
        DOD_MEDIA="browser",
        CREDENTIALS_DIRECTORY=str(HERE),
    )
    # Substitute the isolated management transport, leaving the launcher,
    # lease, browser endpoint and one-use grant checks intact.
    access_check.configured = lambda *args, **kwargs: LocalBroker()
    import launcher

    return launcher


class Quiet(WSGIRequestHandler):
    def log_request(self, code, size=None):
        print("Claim status", int(code), file=sys.stderr, flush=True)

    def log_message(self, *args):
        pass


def main():
    launcher = load()
    op = sys.argv[1]
    if op == "serve":
        assert os.getuid() != 0
        with make_server(
            "127.0.0.1", 8766, launcher.desktop, handler_class=Quiet
        ) as server:
            server.serve_forever()
        return
    # Match the listener's identity for every lease and handoff file. Only
    # the two fixed systemd actions require privilege on these lab clones.
    owner = ROOT.lstat()
    assert owner.st_uid != 0 and owner.st_gid != 0 and not ROOT.is_symlink()
    os.setgroups([grp.getgrnam("dod-kiosk").gr_gid])
    os.setegid(owner.st_gid)
    os.seteuid(owner.st_uid)
    os.umask(0o077)
    control = launcher.systemctl

    def systemctl(*args):
        if args not in (("start",), ("stop",)):
            return control(*args)
        os.seteuid(0)
        try:
            return control(*args)
        finally:
            os.seteuid(owner.st_uid)

    launcher.systemctl = systemctl
    if op == "offer":
        data = json.load(sys.stdin)
        assert data["asset"] == SETTINGS["asset"]
        assert launcher.eligible(data["session"])
        assert launcher.handoff_status(data["session"]) == "waiting"
        assert not OFFER.exists()
        path = ROOT / "offer.tmp"
        with path.open("x") as out:
            json.dump(data, out)
        path.replace(OFFER)
        print("offered")
    else:
        assert op in ("begin", "end", "status")
        env = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/" + op,
            "REMOTE_ADDR": SETTINGS["proxy"],
            "HTTP_X_NETBIRD_USER": SETTINGS["email"],
            "HTTP_HOST": SETTINGS["host"],
            "HTTP_ORIGIN": "https://" + SETTINGS["host"],
            "HTTP_X_DOD_REQUEST": "1",
        }
        if op != "begin":
            env["HTTP_X_DOD_SESSION"] = sys.stdin.read().strip()
        replies = []
        (body,) = launcher.application(env, lambda s, h: replies.append(s))
        if op == "begin":
            assert replies == ["200 OK"]
            data = json.loads(body)
            assert (
                data["handoff"]
                and not data["resumed"]
                and re.fullmatch("[a-f0-9]{32}", data["session"])
            )
            print(data["session"], hashlib.sha256(data["token"].encode()).hexdigest())
        elif op == "end":
            assert replies == ["204 No Content"]
            print("ended")
        else:
            assert replies == ["200 OK"]
            print(json.loads(body)["handoff"])


if __name__ == "__main__":
    main()
