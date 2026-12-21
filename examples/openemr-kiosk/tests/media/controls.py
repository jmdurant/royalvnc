"""Synthetic input tests confined to the two X displays in the disposable VM."""

import json
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

PAYLOAD = "Synthetic test file"


def expect(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def key(page, letter, *, control=False):
    def send(event, name, code, number, modifier):
        page.call(
            "Input.dispatchKeyEvent",
            type=event,
            key=name,
            code=code,
            windowsVirtualKeyCode=number,
            modifiers=modifier,
        )

    if control:
        send("rawKeyDown", "Control", "ControlLeft", 17, 2)
    for event in ("rawKeyDown", "keyUp"):
        send(
            event,
            letter,
            "Key" + letter.upper(),
            ord(letter.upper()),
            2 if control else 0,
        )
    if control:
        send("keyUp", "Control", "ControlLeft", 17, 0)


def controls(guest, viewer, home):
    # These are isolated Chromium instances on distinct Xvfb displays. No
    # system clipboard is read before replacing it with a synthetic marker.
    for page, origin in (
        (guest, "http://127.0.0.1:8765"),
        (viewer, "https://localhost:8443"),
    ):
        expect(page.eval("location.origin") == origin, "Not the local media test")
        page.call(
            "Browser.grantPermissions",
            origin=origin,
            permissions=[
                "clipboardReadWrite",
                "clipboardSanitizedWrite",
                "audioCapture",
                "videoCapture",
            ],
        )
        page.call("Page.bringToFront")
    expect(
        viewer.eval(
            "location.pathname==='/open' && !!document.querySelector('iframe')"
        ),
        "Expected managed viewer",
    )
    guest.eval("""(() => {
        const input = document.createElement('textarea');
        input.id='controlInput';
        input.style.cssText='position:fixed;inset:0;width:100vw;height:100vh;z-index:9999';
        document.body.append(input);
        input.focus();
        window.guestDrops=0;
        input.addEventListener('drop',e=>{guestDrops+=e.dataTransfer.files.length;e.preventDefault()});
    })()""")
    for event in ("mousePressed", "mouseReleased"):
        viewer.call(
            "Input.dispatchMouseEvent",
            type=event,
            x=440,
            y=320,
            button="left",
            clickCount=1,
        )
    time.sleep(0.4)
    key(viewer, "q")
    time.sleep(0.6)
    expect(
        guest.eval("controlInput.value==='q'"), "Missing ordinary viewer keyboard input"
    )
    print("PASS viewer keyboard reaches guest", flush=True)

    local = "viewer-" + secrets.token_hex(12)
    remote = "guest-" + secrets.token_hex(12)

    def write(page, marker):
        page.eval("navigator.clipboard.writeText(" + json.dumps(marker) + ")")

    def check(page, marker):
        return page.eval(
            "navigator.clipboard.readText().then(text=>text==="
            + json.dumps(marker)
            + ")"
        )

    write(guest, remote)
    write(viewer, local)
    time.sleep(0.7)
    expect(
        check(guest, remote) and check(viewer, local),
        "Automatic clipboard synchronization",
    )
    guest.eval("controlInput.value='';controlInput.focus()")
    key(viewer, "v", control=True)
    time.sleep(1)
    expect(
        guest.eval("controlInput.value===" + json.dumps(remote)),
        "Guest did not paste its own marker",
    )
    expect(
        check(viewer, local) and check(guest, remote),
        "Clipboard changed on viewer paste",
    )
    print("PASS viewer paste uses guest clipboard only", flush=True)

    sample = "copy-" + secrets.token_hex(12)
    guest.eval("controlInput.value=" + json.dumps(sample) + ";controlInput.select()")
    key(viewer, "c", control=True)
    time.sleep(1)
    expect(check(guest, sample), "Remote copy did not reach the guest clipboard")
    expect(check(viewer, local), "Guest clipboard leaked into viewer")
    print("PASS guest copy does not replace viewer clipboard", flush=True)
    drop(viewer, guest)
    guest.eval("controlInput.remove();delete window.guestDrops")
    download(viewer, guest, home)


def download(viewer, guest, home):
    """Save one synthetic browser download inside the kiosk's private home."""
    folder = home / "Downloads"
    folder.mkdir(exist_ok=True)
    viewer.call(
        "Browser.setDownloadBehavior", behavior="allow", downloadPath=str(folder)
    )
    expect(not list(folder.iterdir()), "Viewer download directory already in use")

    def save(page, name):
        page.eval(
            """(() => {
            const link=document.createElement('a');
            link.download="""
            + json.dumps(name)
            + """;
            link.href=URL.createObjectURL(new Blob(["""
            + json.dumps(PAYLOAD)
            + """],{type:'text/plain'}));
            document.body.append(link);
            link.click();
            link.remove();
            setTimeout(()=>URL.revokeObjectURL(link.href),2000);
        })()"""
        )

    local = "control-" + secrets.token_hex(12) + ".txt"
    save(viewer, local)
    for _ in range(30):
        if (folder / local).is_file():
            break
        time.sleep(0.1)
    expect(
        (folder / local).read_bytes() == PAYLOAD.encode(),
        "Viewer download control failed",
    )
    sample = "guest-" + secrets.token_hex(12) + ".txt"
    save(guest, sample)
    time.sleep(3)
    saved = subprocess.check_output(
        [
            "sudo",
            "-n",
            "find",
            "/run/dod-kiosk",
            "-name",
            sample,
            "-type",
            "f",
            "-size",
            f"{len(PAYLOAD.encode())}c",
            "-print",
            "-quit",
        ],
        timeout=5,
    )
    expect(saved, "Missing synthetic guest download")
    expect(
        list(folder.iterdir()) == [folder / local], "Viewer received a second download"
    )
    print("PASS guest download present only on guest", flush=True)


def drop(viewer, guest):
    """Attempt one harmless drag into Selkies and check the guest home and input."""
    with tempfile.TemporaryDirectory() as folder:
        sample = Path(folder) / ("probe-" + secrets.token_hex(12) + ".txt")
        sample.write_text(PAYLOAD)
        viewer.eval("""(() => {
            const doc = document.querySelector('iframe').contentDocument;
            window.fileEvents = [];
            window.fileDropped = '';
            for (const name of ['dragenter','dragover','drop']) {
                doc.addEventListener(name, e=>{
                    if(e.dataTransfer.types.includes('Files')) fileEvents.push(name);
                    if(name==='drop') fileDropped=e.dataTransfer.files[0]?.name;
                },{capture:true,passive:true});
                // Allow the page's normal handlers first, then suppress only
                // the browser's default navigation to the local test file.
                doc.defaultView.addEventListener(name, e=>e.preventDefault());
            }
        })()""")
        for kind in ("dragEnter", "dragOver", "drop"):
            viewer.call(
                "Input.dispatchDragEvent",
                type=kind,
                x=440,
                y=320,
                data={"items": [], "files": [str(sample)], "dragOperationsMask": 1},
            )
        time.sleep(1.5)
        expect(
            viewer.eval(
                "['dragenter','dragover','drop'].every(e=>fileEvents.includes(e)) && fileDropped==="
                + json.dumps(sample.name)
            ),
            "Drop did not reach the viewer",
        )
        expect(guest.eval("guestDrops===0"), "Guest received a file drop")
        paths = subprocess.check_output(
            [
                "sudo",
                "-n",
                "find",
                "/run/dod-kiosk",
                "-name",
                sample.name,
                "-print",
                "-quit",
            ],
            timeout=5,
        )
        expect(not paths, "Guest home contains dropped file")
        print(
            "PASS synthetic file dropped in viewer absent from guest home and input",
            flush=True,
        )
