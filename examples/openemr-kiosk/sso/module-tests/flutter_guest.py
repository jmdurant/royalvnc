"""Run only inside the disposable Debian VM with an empty clinic on a private forward."""

import functools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

import desktop_request
from access_check import AccessCheck

URL = "http://127.0.0.1:8765/staff/"
SERVER = "https://localhost:18449"
CLIENT = "workspace-test"


class Static(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def check_build():
    root = Path("web/staff")
    assert not any(p.is_symlink() for p in Path("web").rglob("*"))
    assert (root / ".dod-handoff").read_text() == "provider-v1\n"
    config = json.loads((root / "assets/assets/config.json").read_bytes())
    expected = {
        "OPENEMR_URL": SERVER,
        "OAUTH_CLIENT_ID": CLIENT,
        "IS_PATIENT_APP": False,
        "ALLOW_URL_MODIFICATION": False,
        "ENABLE_FIREBASE": False,
        "OAUTH_CLIENT_SECRET": "",
        "ALLOW_GOOGLE_SIGNIN": True,
        "WEB_BASE_PATH": "/staff/",
        "PACKAGE_NAME": "com.developmentalondemand.openemr.provider",
    }
    assert all(config[key] == val for key, val in expected.items())
    assert b"Content-Security-Policy" in (root / "index.html").read_bytes()


def main():
    check_build()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/dev/shm") as directory:
        home = Path(directory)
        os.environ.update(
            HOME=directory,
            XDG_RUNTIME_DIR=directory,
            XDG_CONFIG_HOME=str(home / ".config"),
            XDG_CACHE_HOME=str(home / ".cache"),
        )
        cert = home / "loop.crt"
        source = json.load(sys.stdin)
        cert.write_text(source["cert"])
        ca = home / "manager.crt"
        ca.write_text(source["ca"])
        check = AccessCheck(source["manager"], source["asset"], ca)
        nss = home / ".pki/nssdb"
        nss.mkdir(parents=True)
        subprocess.run(
            ["certutil", "-d", "sql:" + str(nss), "-N", "--empty-password"], check=True
        )
        subprocess.run(
            [
                "certutil",
                "-d",
                "sql:" + str(nss),
                "-A",
                "-n",
                "clinic",
                "-t",
                "P,,",
                "-i",
                cert,
            ],
            check=True,
        )

        claimed = threading.Event()
        deadline = time.monotonic() + 25

        def issue(args, reply):
            if (
                args != {"server": SERVER, "client_id": CLIENT}
                or time.monotonic() >= deadline
            ):
                return reply("403 Forbidden")
            if claimed.is_set():
                return reply("425 Too Early")
            status, data = check.claim(source["session"], SERVER, CLIENT)
            if status != 200 or time.monotonic() >= deadline:
                print("Guest claim refused", status, file=sys.stderr, flush=True)
                return reply("403 Forbidden")
            claimed.set()
            return reply("200 OK", data)

        def endpoint(env, start):
            return desktop_request.handle(env, start, URL, issue)

        static = functools.partial(Static, directory="web")
        with (
            ThreadingHTTPServer(("127.0.0.1", 8765), static) as web,
            make_server("127.0.0.1", 8766, endpoint, handler_class=Quiet) as listener,
        ):
            for server in (web, listener):
                threading.Thread(target=server.serve_forever, daemon=True).start()
            chrome = subprocess.Popen(
                [
                    "chromium",
                    "--no-first-run",
                    "--disable-background-networking",
                    "--disable-sync",
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
                    "--user-data-dir=" + str(home / "chrome"),
                    "--window-size=1280,860",
                    "--app=" + URL + "?workspace=1",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                ok = claimed.wait(22)
                if ok:
                    time.sleep(5)
                    subprocess.run(["scrot", "-o", "home.png"], check=True)
                    subprocess.run(
                        ["xdotool", "mousemove", "898", "193", "click", "1"], check=True
                    )
                    time.sleep(1)
                    subprocess.run(
                        [
                            "xdotool",
                            "mousemove",
                            "370",
                            "164",
                            "click",
                            "1",
                            "type",
                            "--delay",
                            "50",
                            "labtest",
                        ],
                        check=True,
                    )
                    time.sleep(4)
                assert chrome.poll() is None
                subprocess.run(
                    ["scrot", "-o", "empty-clinic.png"],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
                assert ok
                assert check.claim(source["session"], SERVER, CLIENT) == (425, b"")
            finally:
                chrome.terminate()
                try:
                    chrome.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    chrome.kill()
                    chrome.wait()
                listener.shutdown()
                web.shutdown()
        print("complete", flush=True)


if __name__ == "__main__":
    main()
