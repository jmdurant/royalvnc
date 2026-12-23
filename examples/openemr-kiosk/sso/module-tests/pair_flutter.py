"""Two provider browsers and real launcher leases on the isolated clinic pair."""

import base64
import hashlib
import inspect
import io
import json
import os
import re
import runpy
import secrets
import shlex
import subprocess
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pair_vms import KIOSK, PREFIX, command, selected

from pilot import manager

HERE = Path(__file__).resolve().parent
OFFLINE = runpy.run_path(str(KIOSK / "tests/offline_pair.py"))
FILES = (
    "start",
    "endpoint.py",
    "browser-access",
    "launcher/launcher.py",
    "launcher/capture.py",
    "launcher/desktop_request.py",
    "launcher/launch.html",
    "launcher/access_check.py",
    "launcher/idle.py",
    "sso/module-tests/clinic_desktop.py",
)

# Manager-side operations always check the isolated VM and hardware identity.
# No session identifier, grant, ticket, name or clinical record in argv.
EXECUTE = r"""
import sys,base64,io,tarfile,tempfile
req=json.load(sys.stdin)
vm,prefix=req["vm"],req["prefix"]
assert clinic_uuid(vm,prefix,live=True)==req["uuid"]
isolated(vm,prefix)
gateway,source=subnet(prefix)
code=req["code"]
data=req.get("data")
if "files" in req:
    files=req["files"]
    settings=req["settings"]
    settings["gateway"]=gateway
    files["desktop.json"]=base64.b64encode(json.dumps(settings).encode()).decode()
    with tempfile.TemporaryDirectory() as tmp:
        deb=Path(req["nss"])
        assert deb.is_absolute() and deb.resolve()==deb and deb.is_file()
        expected=output("apt-cache","show","libnss3-tools").split("SHA256: ")[1].splitlines()[0]
        assert hashlib.sha256(deb.read_bytes()).hexdigest()==expected
        output("dpkg-deb","-x",str(deb),tmp)
        files["certutil"]=base64.b64encode((Path(tmp)/"usr/bin/certutil").read_bytes()).decode()
    bundle=io.BytesIO()
    with tarfile.open(fileobj=bundle,mode="w:gz") as tar:
        for name,raw in files.items():
            assert re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z]+)?",name)
            body=base64.b64decode(raw,validate=True)
            info=tarfile.TarInfo(name)
            info.size=len(body)
            tar.addfile(info,io.BytesIO(body))
    data=base64.b64encode(bundle.getvalue()).decode()
    assert len(data)<950000
guard='''
set -euo pipefail
umask 077
[[ $(hostname) == "dod-clinic-$1" && $(cat /sys/class/dmi/id/product_uuid) == "$2" ]]
[[ -f /etc/dod-kiosk-ready && ! -e /etc/netbird/config.json && ! -e /etc/dod-kiosk/launcher ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ $(ls /sys/class/net | xargs) == 'eth0 lo' ]]
cd /run
'''
timeout=req["timeout"]
result=subprocess.run(["qm","guest","exec",vm,"--timeout",str(timeout),*(["--pass-stdin","1"] if data else []),"--",
    "/bin/bash","-ec",guard+code,"clinic",vm,req["uuid"],*req.get("args",[])],
    input=data.encode() if data else None, capture_output=True,timeout=timeout+8,check=True)
reply=json.loads(result.stdout)
if reply.get("exitcode")!=0 or reply.get("out-truncated"):
    lines=re.findall(r'(?:guest step |line )(\d+)',reply.get("err-data",""))
    sys.exit("Clinic browser check failed on VM "+vm+" (status "+str(reply.get("exitcode"))+", lines "+str(lines[-3:])+")")
print(reply.get("out-data","").strip())
"""

LEASE = (
    inspect.getsource(manager.guest_lease)
    + """
import sys,json
try:
    ok=guest_lease(json.load(sys.stdin))
except (OSError, ValueError):
    ok=False
print("active" if ok else "inactive")
"""
)
CHECK = "python3 -IB -c " + shlex.quote(LEASE)
GUEST = (HERE / "clinic_guest").read_text()
LAUNCH = "python3 -IB /run/dod-clinic-test/clinic_desktop.py "


def invoke(employee, code, *, timeout=20, **payload):
    desk = employee.desk
    assert str(desk.vmid) in selected()
    request = dict(
        vm=str(desk.vmid),
        uuid=desk.uuid,
        prefix=PREFIX,
        code=code,
        timeout=timeout,
        **payload,
    )
    result = subprocess.run(
        command(EXECUTE),
        input=json.dumps(request).encode(),
        stdout=subprocess.PIPE,
        timeout=timeout + 21,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Check isolated browser on VM {desk.vmid}")
    return result.stdout.decode().strip()


def verify_lease(participants, cfg, desk, key, digest):
    # Check the actual systemd invocation, launcher lease, controller and asset.
    e = next(e for e in participants if e.desk == desk)
    if e.adapter.cfg != cfg or key != e.key or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Unexpected clinic assignment")
    expected = {
        "guest": f"dod-clinic-{desk.vmid}",
        "uuid": desk.uuid,
        "asset": key,
        "digest": digest,
    }
    try:
        if invoke(e, CHECK, data=json.dumps(expected), timeout=4) != "active":
            raise ValueError("Lease not active")
    except RuntimeError as exc:
        raise ValueError("Inactive test desktop") from exc


CLIENTS = ("workspace-test", "workspace-secondary")


def provider(client, *, credentialing=False):
    if client not in CLIENTS or (credentialing and client != CLIENTS[1]):
        raise ValueError("Unrecognized test registration")
    release = (
        Path(
            os.environ[
                "DOD_CREDENTIALING_RELEASES" if credentialing else "DOD_PAIR_RELEASES"
            ]
        )
        / client
    )
    data = subprocess.check_output(
        [
            sys.executable,
            "-B",
            KIOSK / "tests/package_pair.py",
            "--credentialing" if credentialing else "--clinic",
            client,
            release,
        ],
        timeout=90,
    )
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        mount = tar.extractfile("mount").read().decode()
        web = tar.extractfile("web.tgz").read()
    assert re.fullmatch(r"/(?:[a-zA-Z0-9_-][a-zA-Z0-9._-]*/)*", mount)
    return mount, hashlib.sha256(web).hexdigest(), web


def prepare(e, cert, mount, digest):
    items = {Path(f).name: (KIOSK / f).read_bytes() for f in FILES}
    items["probe.js"] = (
        OFFLINE["PROBE"].removeprefix("<script>").removesuffix("</script>").encode()
    )
    items["edge.crt"] = cert.encode()
    settings = {
        "guest": f"dod-clinic-{e.desk.vmid}",
        "asset": e.key,
        "proxy": e.desk.proxy,
        "host": e.desk.host,
        "email": e.desk.email,
        "staff": e.record["uuid"],
        "mount": mount,
        "client": e.client,
        "server": e.workspace.handoff.server,
    }
    assert settings["server"] == "https://clinic.invalid/openemr" and settings[
        "email"
    ].endswith(".invalid")
    result = invoke(
        e,
        GUEST,
        timeout=45,
        args=["prepare", digest, e.overlay],
        settings=settings,
        files={k: base64.b64encode(v).decode() for k, v in items.items()},
        nss=os.environ["DOD_PAIR_NSS"],
    )
    assert result == "prepared"


def begin(e):
    session, viewer = invoke(e, LAUNCH + "begin", timeout=25).split()
    assert re.fullmatch("[a-f0-9]{32}", session) and re.fullmatch(
        "[a-f0-9]{64}", viewer
    )
    e.session = session
    e.digest = hashlib.sha256(session.encode()).hexdigest()
    e.claim["HTTP_X_DOD_SESSION"] = session
    e.bind()
    return viewer


def offer(e):
    grant = e.redeem()
    payload = {"session": e.session, "asset": e.key, "grant": grant}
    assert invoke(e, LAUNCH + "offer", data=json.dumps(payload)) == "offered"


def observe(e):
    code = (
        "work=/run/dod-clinic-test; tokens=/run/dod-kiosk-access/tokens.json\n"
        + OFFLINE["OBSERVE"]
    )
    token, sid, timing, memory, elapsed = invoke(e, code, timeout=32).splitlines()
    assert sid == e.session and re.fullmatch("[a-f0-9]{64}", token)
    assert re.fullmatch(r"[1-9]\d*-[1-9]\d*-(skwasm|canvas)", timing)
    assert status(e) == "delivered"
    print(
        f"PASS VM {e.desk.vmid} Flutter frame-staff-renderer {timing}, kiosk {int(memory) // 2**20} MiB, service to probe {int(elapsed)} ms",
        flush=True,
    )
    return token


def status(e):
    return invoke(e, LAUNCH + "status", data=e.session)


def end(e):
    assert invoke(e, LAUNCH + "end", data=e.session) == "ended"
    assert invoke(e, CLEAN) == "clean"


CLEAN = """
[[ ! -e /run/dod-kiosk && ! -e /run/dod-capture && ! -e /run/dod-launch/offer ]]
[[ -z $(pgrep -u dod-kiosk || :) && $(cat /run/dod-kiosk-access/tokens.json) == '{}' ]]
[[ -z $(ss -Hlt 'sport = :8443 or sport = :8765') ]]
echo clean
"""

# Send a real click and keystrokes to the kiosk's X server, without an
# automation port, browser privileges or a test API in the Flutter app.
X11 = r"""
export DISPLAY=:90 XAUTHORITY=/run/dod-kiosk/.Xauthority
runuser -u dod-kiosk --preserve-environment -- python3 -IB - "$3" <<'X'
import ctypes as c,sys,time
x=c.CDLL('libX11.so.6')
t=c.CDLL('libXtst.so.6')
x.XOpenDisplay.restype=c.c_void_p
d=c.c_void_p(x.XOpenDisplay(None))
assert d.value
def click(px,py):
    assert t.XTestFakeMotionEvent(d,-1,px,py,0)
    for down in (1,0):
        assert t.XTestFakeButtonEvent(d,1,down,0)
    x.XSync(d,0)
def key(name):
    code=x.XKeysymToKeycode(d,x.XStringToKeysym(name.encode()))
    assert code
    for down in (1,0):
        assert t.XTestFakeKeyEvent(d,code,down,0)
    x.XSync(d,0)
# Sample only the synthetic kiosk's navigation chrome. Never export pixels.
x.XDefaultRootWindow.restype=c.c_ulong
x.XGetImage.restype=c.c_void_p
x.XGetPixel.restype=c.c_ulong
root=c.c_ulong(x.XDefaultRootWindow(d))
def sample(points):
    raw=c.c_void_p(x.XGetImage(d,root,0,0,1280,200,c.c_ulong(-1),2))
    assert raw.value
    try:
        return [((v>>16)&255,(v>>8)&255,v&255) for v in
                (x.XGetPixel(raw,px,py) for px,py in points)]
    finally:
        x.XDestroyImage(raw)
def dashboard():
    # Check the five card backgrounds away from the icons, text and mouse.
    row=sample([(px,129) for px in (60,310,565,810,1070)])
    return all(max(abs(a-b) for a,b in zip(actual,want))<48
               for actual,want in zip(row,[(100,180,100),(90,100,190),
                              (255,162,20),(48,155,245),(24,155,140)]))
def field():
    # A neutral input spans the card row. Its top and bottom borders darken
    # across the width. Avoid assuming the staff-storage event means it exists.
    strip=sample([(px,py) for px in (370,830) for py in range(61,133)])
    for col in (strip[:72],strip[72:]):
        if not all(min(c)>221 and max(c)-min(c)<13 for c in col[26:42]):
            return False
        if not any(min(c)<195 for c in col[:25]) or not any(min(c)<195 for c in col[43:]):
            return False
    return True
def wait_for(fn):
    start=time.monotonic()
    for _ in range(95):
        if fn():
            time.sleep(.12)
            if fn():
                return round(1000*(time.monotonic()-start))
        time.sleep(.1)
    print("missing-"+fn.__name__)
    sys.exit(0)
X
"""

INPUT = (
    X11.removesuffix("X\n")
    + r"""
home=0
if sys.argv[1]=="first":
    home=wait_for(dashboard)
    click(898,135)
ready=wait_for(field)
click(370,96)
time.sleep(.3)
if sys.argv[1]=="next":
    for _ in range(7):key("BackSpace")
for ch in "labtest":
    key(ch)
    time.sleep(.035)
print(home, ready)
X
"""
)


# Disposable 1280x720 pair only. Follow Admin Tools > Unified Verification >
# Approval Queue. Locate the drawer buttons by their icons at the bottom of
# the list. No patient data, credentials, pixels or desktop text leave Xvfb.
ADMIN_QUEUE = (
    X11.removesuffix("X\n").replace("1280,200,", "1280,720,")
    + r"""
def admin_card():
    return dashboard() and all(min(rgb)<205 for rgb in sample([(814,275),(993,288)]))
wait_for(admin_card)
click(900,282)
def tools():
    # Flutter rechecks the administrator after opening the tile. A click on
    # the spinner is silently discarded. Wait for the four colored tool icons.
    def contains(x,y,color):
        return any(max(abs(a-b) for a,b in zip(pixel,color))<32 for pixel in
                   sample([(px,py) for px in range(x-15,x+15,2) for py in range(y-14,y+14,2)]))
    return (contains(166,196,(33,150,243)) and contains(482,196,(76,175,80))
        and contains(797,196,(244,67,54)) and contains(1113,196,(255,152,0)))
wait_for(tools)
click(157,197)
time.sleep(1.8)
click(27,30)
time.sleep(.7)
assert t.XTestFakeMotionEvent(d,-1,125,571,0)
for _ in range(22):
    for down in (1,0):
        assert t.XTestFakeButtonEvent(d,5,down,0)
    x.XSync(d,0)
    time.sleep(.06)
time.sleep(.7)
# Two blue icons mark Approval Queue and Applications and Invitations.
# The orange icon above them marks Check Manual Queue.
points=[(px,py) for py in range(130,631,2) for px in range(13,110,2)]
pixels=sample(points)
def bands(condition):
    rows=sorted({py for (px,py),rgb in zip(points,pixels) if condition(*rgb)})
    result=[]
    for y in rows:
        if result and y-result[-1][-1]<=5:
            result[-1].append(y)
        else:
            result.append([y])
    return [int(sum(b)/len(b)) for b in result if len(b)>=4]
blue=bands(lambda r,g,b: r<100 and 100<g<202 and b>210)
orange=bands(lambda r,g,b: r>220 and 100<g<200 and b<90)
# The two export controls above Manual Queue may also be blue.
if len(orange)==1:
    blue=[y for y in blue if y>orange[0]]
if len(orange)!=1 or len(blue)!=2 or not (62<blue[0]-orange[0]<112 and 24<blue[1]-blue[0]<54):
    print("unexpected drawer",blue,orange)
    sys.exit(0)
click(116,blue[0])
print("opened")
X
"""
)


def credentialing(e):
    from unittest.mock import patch

    import check as lab

    from pilot import clinic

    assert e.adapter.cfg.clinic_access == "credentialing"

    completed = []
    original = e.adapter.read

    def record(path, query, bearer):
        response = original(path, query, bearer)
        if path == clinic.QUEUE and response[0] == 200:
            completed.append(query.get("scope"))
        return response

    with patch.object(e.adapter, "read", new=record):
        return check_queue(e, lab, completed)


def check_queue(e, lab, completed):
    ready = invoke(e, ADMIN_QUEUE, args=["admin"], timeout=40)
    if ready != "opened":
        if not re.fullmatch(r"missing-[a-z_]+|unexpected drawer [0-9 ,\[\]]+", ready):
            ready = "unknown state"
        raise RuntimeError(
            f"Check administrator navigation on VM {e.desk.vmid}: {ready[:100]}"
        )
    until = time.monotonic() + 12
    while time.monotonic() < until:
        rows = lab.db(
            f"SELECT user_id,request_url LIKE '%scope=active%',request_url LIKE '%scope=pre_review%' FROM api_log WHERE client_id='{e.client}' AND method='GET' AND request_url LIKE '%/fhir/ProviderOnboarding?%'"
        ).splitlines()
        if len(rows) >= 2 and len(completed) >= 2:
            break
        time.sleep(0.25)
    uid = str(e.record["staff_id"])
    assert sorted(completed) == ["active", "pre_review"], (
        "completed queue responses",
        len(completed),
        "audit rows",
        len(rows),
    )
    assert sorted(rows) == [uid + "\t0\t1", uid + "\t1\t0"], (
        "queue receipts",
        len(rows),
    )
    assert lab.db(
        f"SELECT COUNT(*) FROM api_log WHERE client_id='{e.client}' AND user_id={uid} AND method='GET' AND request_url LIKE '%/fhir/LicenseVerification/access%'"
    ) in ("2", "3")
    assert (
        lab.db(
            f"SELECT COUNT(*) FROM api_log WHERE client_id='{e.client}' AND request_url LIKE '%/fhir/Patient?%'"
        )
        == "0"
    )
    return uid


def search(e, *, repeat=False):
    before = e.timing()
    assert before["total"] == int(repeat)
    started = time.time_ns()
    ready = invoke(e, INPUT, args=["next" if repeat else "first"], timeout=32)
    if ready in ("missing-dashboard", "missing-field"):
        raise RuntimeError(f"VM {e.desk.vmid} Flutter {ready} before search")
    if not re.fullmatch(r"\d+ \d+", ready):
        raise RuntimeError("Check Flutter readiness probe")
    print(f"VM {e.desk.vmid} dashboard and search field waits, ms {ready}", flush=True)
    until = time.monotonic() + 10
    while time.monotonic() < until and e.timing() == before:
        time.sleep(0.1)
    result = e.timing()
    if result["total"] != before["total"] + 1 or result["run"] != before["run"]:
        raise RuntimeError(
            f"VM {e.desk.vmid} expected one new Flutter search receipt, saw {result['total'] - before['total']}"
        )
    assert started <= result["completed_ns"] <= time.time_ns()
    import check as lab

    users = lab.db(
        f"SELECT user_id FROM api_log WHERE client_id='{e.client}' AND method='GET' AND request_url LIKE '%/fhir/Patient?%'"
    ).splitlines()
    assert users == [str(e.record["staff_id"])] * result["total"]
    return result["run"]


def cleanup(e):
    result = invoke(
        e,
        "if [[ ! -e /run/dod-clinic-test ]]; then echo absent; exit; fi\n" + GUEST,
        args=["clear", e.overlay],
        timeout=32,
    )
    assert result in ("absent", "cleared")


def exercise_browsers(a, b, transport, publish, together, wait_for_cleanup):
    from functools import partial
    from unittest.mock import patch

    import check as lab

    participants = (a, b)
    for e in participants:
        e.overlay = secrets.token_hex(16)
    assert __debug__ and transport.guests and transport.edge
    assert (lab.lab / "pair-lab").is_file() and not (
        lab.lab / "retained-clinic"
    ).exists()
    assert {str(e.desk.vmid) for e in participants} == set(selected())
    builds = {
        e.client: provider(e.client, credentialing=bool(e.adapter.cfg.clinic_access))[
            :2
        ]
        for e in participants
    }
    print("Verified Customizer provider for both private desktop sessions", flush=True)
    with patch.object(manager, "verify_lease", partial(verify_lease, participants)):
        try:
            together(a, b, lambda e: prepare(e, transport.edge.cert, *builds[e.client]))
            print(
                "PASS isolated launcher and per-browser certificate preparation",
                flush=True,
            )
            publish(a, b)
            together(a, b, lambda e: e.begin())
            together(a, b, lambda e: e.consent())
            together(a, b, lambda e: e.complete(bind=False))
            started = time.monotonic()
            first, second, _ = together(a, b, begin)
            assert first != second and a.session != b.session
            print(
                "PASS distinct live kiosk invocations and controller grants", flush=True
            )
            with patch("http.client.HTTPSConnection", transport):
                together(a, b, offer)
            assert a.auth != b.auth
            print(
                "PASS broker exchanged both authorizations against live guest leases",
                flush=True,
            )
            first_seen, second_seen, _ = together(a, b, observe)
            assert (first_seen, second_seen) == (first, second)
            assert a.tokens() == b.tokens() == (1, 1)
            print(
                f"PASS both Flutter identities observed after {time.monotonic() - started:.2f}s including guest probes",
                flush=True,
            )
            publish(a, b)
            together(a, b, status)
            if b.adapter.cfg.clinic_access:
                left, _, ms = together(
                    a, b, lambda e: search(e) if e is a else credentialing(e)
                )
                print(
                    "PASS Flutter clinician search and two administrator queue views with separate audit identities, ms",
                    ms,
                    flush=True,
                )
                end(b)
                wait_for_cleanup(b)
                assert b.tokens() == (0, 0)
                assert status(a) == "delivered" and a.tokens() == (1, 1)
                assert search(a, repeat=True) == left
                end(a)
                wait_for_cleanup(a)
                assert a.tokens() == (0, 0) and a.native_status() in (401, 403)
                print(
                    "PASS administrator logout, clinician repeat search and both grants revoked",
                    flush=True,
                )
                return
            left, right, ms = together(a, b, search)
            assert left != right
            print(
                "PASS two Flutter searches with independent receipts and audit users, ms",
                ms,
                flush=True,
            )
            assert status(b) == "delivered"
            end(a)
            wait_for_cleanup(a)
            assert a.tokens() == (0, 0) and a.native_status() in (401, 403)
            assert status(b) == "delivered" and b.tokens() == (1, 1)
            assert search(b, repeat=True) == right
            print(
                "PASS real launcher logout revoked one grant while the other browser searched again",
                flush=True,
            )
            end(b)
            wait_for_cleanup(b)
            assert b.tokens() == (0, 0) and b.native_status() in (401, 403)
        finally:
            together(a, b, cleanup)
            print(
                "PASS cleared both browser profiles, tokens and temporary guest overlays",
                flush=True,
            )


# Send verified archives only to the isolated, unassigned clinic clones.
# No test grants, private keys or employee data go in this cache.
CACHE = r"""
import sys,concurrent.futures
vms,prefix,items=json.loads(sys.stdin.buffer.readline(1024))
assert len(vms)==len(set(vms))==2
assert len(items)==2
builds={}
for digest,size in items:
    assert 0<size<=80*2**20
    web=sys.stdin.buffer.read(size)
    assert len(web)==size and hashlib.sha256(web).hexdigest()==digest
    builds[digest]=web
assert len(builds)==2
def stage(vm):
    uid=clinic_uuid(vm,prefix)
    isolated(vm,prefix)
    def send(step,digest,chunk=None):
        code='''
set -euo pipefail
umask 077
[[ $(hostname) == "dod-clinic-$1" && $(cat /sys/class/dmi/id/product_uuid) == "$2" ]]
[[ -f /etc/dod-kiosk-ready && $(systemctl is-enabled dod-kiosk || :) == disabled ]]
[[ ! -e /etc/dod-kiosk/asset && ! -e /etc/dod-kiosk/launcher && ! -e /etc/netbird/config.json ]]
[[ ! -e /run/dod-clinic-test && ! -e /run/dod-launch && ! -e /run/dod-kiosk ]]
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
[[ $(ls /sys/class/net | xargs) == 'eth0 lo' ]]
d=/var/tmp/dod-clinic-provider
if [[ ! -e $d ]]; then mkdir "$d"; touch "$d/owned"; fi
[[ ! -L $d && $(stat -c %u:%a "$d") == 0:700 && -f $d/owned ]]
cd "$d"
[[ ! -L "$3.next" && ! -L "$3.tgz" ]]
''' + step
        response=subprocess.run(["qm","guest","exec",vm,"--timeout","20",*(["--pass-stdin","1"] if chunk else []),
            "--","/bin/bash","-ec",code,"cache",vm,uid,digest],input=chunk,check=True,capture_output=True,timeout=32)
        result=json.loads(response.stdout)
        assert result.get("exitcode")==0 and not result.get("out-truncated")
        return result.get("out-data","").strip()
    for digest,web in builds.items():
        if send('if [[ -f "$3.tgz" && $(sha256sum "$3.tgz" | cut -d" " -f1) == "$3" ]]; then echo cached; else : > "$3.next"; fi',digest)=="cached":
            continue
        size=768*1024
        for pos in range(0,len(web),size):
            send('cat >>"$3.next"',digest,web[pos:pos+size])
        send('[[ $(sha256sum "$3.next" | cut -d" " -f1) == "$3" ]]; mv -T "$3.next" "$3.tgz"',digest)
    assert clinic_uuid(vm,prefix)==uid
    isolated(vm,prefix)
    print("PASS verified provider cache on clinic VM",vm,flush=True)
with concurrent.futures.ThreadPoolExecutor(2) as pool:
    list(pool.map(stage,vms))
"""


def cache(*, credentialing=False):
    builds = [
        provider(c, credentialing=credentialing and c == CLIENTS[1]) for c in CLIENTS
    ]
    items = [(digest, len(web)) for mount, digest, web in builds]
    if any(not size or size > 80 * 2**20 for _, size in items):
        raise ValueError("Unexpected provider size")
    header = json.dumps([selected(), PREFIX, items]).encode() + b"\n"
    subprocess.run(
        command(CACHE),
        input=header + b"".join(row[2] for row in builds),
        check=True,
        timeout=320,
    )


if __name__ == "__main__":
    if sys.argv[1:] not in (["--cache"], ["--cache-credentialing"]) or not __debug__:
        sys.exit(
            "Usage: python3 -B sso/module-tests/pair_flutter.py --cache|--cache-credentialing"
        )
    cache(credentialing=sys.argv[1] == "--cache-credentialing")
