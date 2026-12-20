"""Run as an unprivileged tester in a disposable Debian VM with a local test kiosk."""

import argparse
import json
import math
import os
import struct
import subprocess
import tempfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

import websocket
from measure import snapshot, summarize


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def wait(func, limit=15):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        try:
            x = func()
            if x:
                return x
        except OSError:
            pass
        time.sleep(0.2)
    raise RuntimeError("timed out")


class Page:
    def __init__(self, port):
        pages = wait(
            lambda: json.load(
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2)
            )
        )
        page = next(p for p in pages if p["type"] == "page")
        require(
            page["webSocketDebuggerUrl"].startswith(f"ws://127.0.0.1:{port}/devtools/page/"),
            "Expected local CDP",
        )
        self.ws = websocket.create_connection(
            page["webSocketDebuggerUrl"], suppress_origin=True, timeout=34
        )
        self.i = 0

    def call(self, method, **kw):
        self.i += 1
        self.ws.send(json.dumps({"id": self.i, "method": method, "params": kw}))
        while True:
            v = json.loads(self.ws.recv())
            if v.get("id") == self.i:
                if "error" in v:
                    raise RuntimeError(method + " failed")
                return v["result"]

    def eval(self, expression):
        out = self.call(
            "Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True
        )
        if "exceptionDetails" in out:
            raise RuntimeError(out["result"].get("description", "exception").split("\n")[0][:100])
        return out["result"].get("value")

    def permit(self, origin):
        self.call(
            "Browser.grantPermissions", origin=origin, permissions=["audioCapture", "videoCapture"]
        )


def sources(d, motion):
    with wave.open(str(d / "test.wav"), "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", "NONE"))
        f.writeframes(
            b"".join(
                struct.pack("<h", int(8500 * math.sin(2 * math.pi * 440 * i / 48000)))
                for i in range(48000 * 2)
            )
        )
    w, h = (1280, 720) if motion else (320, 240)
    # A textured pan on luma keeps the red/green delivery check intact.
    if motion:
        texture = bytes(
            int(21 * math.sin(x / 9) + 12 * math.cos((x + y) / 3) + 8 * math.sin(y / 11)) + 42
            for y in range(120)
            for x in range(w)
        )
        texture *= h // 120
    with (d / "test.y4m").open("wb") as f:
        f.write(f"YUV4MPEG2 W{w} H{h} F15:1 Ip A1:1 C420jpeg\n".encode())
        for i in range(30):
            y, u, v = (81, 90, 240) if i < 15 else (145, 54, 34)
            luminance = bytes([y]) * (w * h)
            if motion:
                offset = i * (7 * w + 11)
                luminance = (texture[offset:] + texture[:offset]).translate(
                    bytes(min(255, max(0, j + y - 42)) for j in range(256))
                )
            f.write(b"FRAME\n" + luminance + bytes([u]) * (w * h // 4) + bytes([v]) * (w * h // 4))


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stop-kiosk", action="store_true", help="Stop the lab unit during the call"
    )
    parser.add_argument(
        "--motion", action="store_true", help="Pan a 720p texture for a higher-load check"
    )
    args = parser.parse_args()
    require(
        os.geteuid() != 0 and command("pactl", "get-default-sink") == "viewer",
        "Expected a test user with a viewer null sink",
    )
    settings = command("sudo", "cat", "/etc/dod-kiosk/config").splitlines()
    require(
        set(settings)
        == {
            "DOD_MEDIA=browser",
            "DOD_HOST=localhost",
            "DOD_INTERFACE=lo",
            "DOD_URL=http://127.0.0.1:8765/",
        },
        "Only a fresh loopback lab is supported",
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as dd:
        d = Path(dd)
        sources(d, args.motion)
        home = d / "home"
        db = home / ".pki/nssdb"
        db.mkdir(parents=True)
        cert = command("sudo", "cat", "/etc/dod-kiosk/server.crt")
        (d / "cert").write_text(cert + "\n")
        command("certutil", "-d", "sql:" + str(db), "-N", "--empty-password")
        command(
            "certutil",
            "-d",
            "sql:" + str(db),
            "-A",
            "-n",
            "lab",
            "-t",
            "C,,",
            "-i",
            str(d / "cert"),
        )
        p = subprocess.Popen(
            [
                "chromium",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-extensions",
                "--disable-dev-shm-usage",
                "--user-data-dir=" + str(d / "profile"),
                "--window-size=1280,720",
                "--remote-debugging-port=0",
                "--autoplay-policy=no-user-gesture-required",
                "--use-fake-device-for-media-stream",
                "--use-file-for-fake-video-capture=" + str(d / "test.y4m"),
                "--use-file-for-fake-audio-capture=" + str(d / "test.wav"),
                "about:blank",
            ],
            env=dict(os.environ, HOME=str(home)),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        audio = None
        try:
            remote = Page(
                int(wait(lambda: (d / "profile/DevToolsActivePort").read_text()).splitlines()[0])
            )
            port = int(command("sudo", "head", "-1", "/run/dod-kiosk/profile/DevToolsActivePort"))
            guest = Page(port)
            require(
                guest.eval(
                    "location.href==='http://127.0.0.1:8765/' && document.title==='Media probe' && typeof openDevices==='function'"
                ),
                "Expected the lab fixture",
            )
            guest.permit("http://127.0.0.1:8765")
            print("guest", guest.eval("[document.title,typeof openDevices,typeof interop]"))
            remote.permit("https://localhost:8443")
            remote.call("Page.enable")
            remote.call(
                "Page.addScriptToEvaluateOnNewDocument",
                source="""window.seen=[];
const orig=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia=async function(o){
  try{const stream=await orig(o);seen.push(...stream.getTracks());return stream}
  catch(e){seen.push(e.name);throw e}
};
window.states=()=>seen.map(t=>typeof t==='string'?t:[t.kind,t.readyState]);""",
            )
            token = next(
                iter(json.loads(command("sudo", "cat", "/run/dod-kiosk-access/tokens.json")))
            )
            remote.call("Page.navigate", url="https://localhost:8443/#token=" + token)
            time.sleep(3)

            require(
                remote.eval("typeof window.states==='function' && !states().length"),
                "Viewer was unavailable or captured before demand",
            )
            print("opening", guest.eval("openDevices()"))
            time.sleep(3)
            require(
                sorted(remote.eval("states()")) == [["audio", "live"], ["video", "live"]],
                "Viewer inputs unavailable",
            )
            guest.eval("connectCall()")
            audio = subprocess.Popen(
                [
                    "parec",
                    "--device=viewer.monitor",
                    "--format=s16le",
                    "--rate=48000",
                    "--channels=1",
                    "--raw",
                ],
                stdout=subprocess.PIPE,
            )
            values = []

            def record():
                while True:
                    chunk = audio.stdout.read(9600)
                    if len(chunk) < 9600:
                        break
                    samples = struct.unpack("<4800h", chunk)

                    def power(hz, samples):
                        real = sum(
                            x * math.cos(2 * math.pi * hz * i / 48000)
                            for i, x in enumerate(samples)
                        )
                        imag = sum(
                            x * math.sin(2 * math.pi * hz * i / 48000)
                            for i, x in enumerate(samples)
                        )
                        return round(2 * math.hypot(real, imag) / (len(samples) * 32768), 5)

                    values.append([power(440, samples), power(800, samples)])

            monitor = threading.Thread(target=record, daemon=True)
            monitor.start()
            samples = []
            points = [snapshot()]
            for _ in range(24):
                time.sleep(0.4)
                samples.append(guest.eval("sample()"))
                points.append(snapshot())
            stats = summarize(points, samples)
            audio.terminate()
            audio.wait(timeout=4)
            monitor.join(1)
            playback = sum(a > 0.005 and a > 5 * b for a, b in values)
            require(
                sorted(remote.eval("states()")) == [["audio", "live"], ["video", "live"]],
                "Lost capture mid-call",
            )
            started = time.monotonic()
            if args.stop_kiosk:
                command("sudo", "systemctl", "stop", "dod-kiosk")
            else:
                require(guest.eval("closeCall()") == ["ended", "ended"], "Guest capture still live")
            release = {}
            while time.monotonic() - started < 16 and len(release) < 2:
                time.sleep(0.25)
                for kind, state in remote.eval("states()"):
                    if state == "ended":
                        release.setdefault(kind, round(time.monotonic() - started, 2))
            last = samples[-1]
            reds = sum(s["pixel"][0] > 150 and s["pixel"][1] < 60 for s in samples)
            greens = sum(s["pixel"][1] > 150 and s["pixel"][0] < 60 for s in samples)
            tones = sum(s["amplitude"] > 0.005 for s in samples)
            print(
                json.dumps(
                    {
                        "last": last,
                        "motion": args.motion,
                        "resources": stats,
                        "red": reds,
                        "green": greens,
                        "tones": tones,
                        "playback": playback,
                        "intervals": len(values),
                        "release_seconds": release,
                        "stop_kiosk": args.stop_kiosk,
                    }
                )
            )
            require(not any(s["errors"] or s["failures"] for s in samples), "Transform error")
            require(
                last["connection"] == "connected"
                and last["codec"] == "video/VP8"
                and last["audioCodec"] == "audio/opus",
                "Unexpected media path",
            )
            for name in (
                "decoded",
                "decrypted",
                "audioDecrypted",
                "receivedAudio",
                "receivedVideo",
                "returned",
            ):
                require(last.get(name, 0) - samples[2].get(name, 0) > 10, "No sustained " + name)
            require(min(reds, greens) >= 4 and tones >= 12, "Missing pattern or incoming tone")
            require(len(values) > 50 and playback > len(values) * 0.5, "Missing return audio")
            require(
                stats["viewer_rx_mbps"] > 0 and stats["viewer_tx_mbps"] > 0, "No viewer traffic"
            )
            require(set(release) == {"audio", "video"}, "Viewer capture still live")
        finally:
            if audio and audio.poll() is None:
                audio.kill()
                audio.wait()
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


if __name__ == "__main__":
    main()
