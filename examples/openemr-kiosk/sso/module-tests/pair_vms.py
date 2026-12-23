"""Exercise the disposable clinic from two dedicated Proxmox guests."""

import inspect
import json
import os
import re
import shlex
import subprocess
from contextlib import contextmanager
from pathlib import Path

from pilot import clinic_relay, deployment, workspace

KIOSK = Path(__file__).resolve().parents[2]
MANAGER = (
    (KIOSK / "pilot/guest_network.py").read_text()
    + "\n"
    + (KIOSK / "tests/clinic_guests.py").read_text()
)
PREFIX = os.environ.get("DOD_PAIR_PREFIX", "192.0.2.0/30")

# Only the empty clinic's transient test bearers travel on guest-agent stdin.
# Check the guest's own machine identity and routing before any TLS request.
GUEST = r"""
import http.client,json,os,socket,ssl,subprocess,sys,time
from pathlib import Path
data=json.load(sys.stdin)
assert os.getuid()!=0 and socket.gethostname()=="dod-clinic-"+data["id"]
assert data["uuid"]==sys.argv[1]
assert Path("/etc/dod-kiosk-ready").is_file()
assert set(os.listdir("/sys/class/net"))=={"lo","eth0"}
link,=json.loads(subprocess.check_output(["ip","-j","route","show"]))
assert link["dev"]=="eth0" and link["dst"]==data["prefix"] and link["prefsrc"]==data["source"]
assert not subprocess.check_output(["ip","-6","route","show","default"])
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
ctx.load_verify_locations(cadata=data["cert"])
def request(method,path,auth=None):
    headers={"Origin":"http://127.0.0.1:8765","X-DOD-Authority":"wrong.invalid","X-DOD-Clinic":"token"}
    if auth: headers["Authorization"]=auth
    if method=="OPTIONS":headers["Access-Control-Request-Method"]="GET"
    conn=http.client.HTTPSConnection("clinic.invalid",timeout=10,context=ctx)
    try:
        with socket.create_connection((data["gateway"],8443),timeout=10) as raw:
            conn.sock=ctx.wrap_socket(raw,server_hostname="clinic.invalid")
            conn.request(method,path,headers=headers)
            resp=conn.getresponse()
            body=resp.read(131073)
            assert len(body)<=131072
            if resp.status==403:
                assert b"Bundle" not in body and b"access_token" not in body
                return 403
            if path=="/_pilot/clinic":
                assert resp.status==200 and body==data["profile"].encode("ascii")
                return 200
            assert resp.getheader("Access-Control-Allow-Origin")==headers["Origin"]
            if resp.status==204:
                assert method=="OPTIONS" and not body
                return 204
            assert resp.status==200 and method=="GET"
            reply=json.loads(body)
            assert reply["resourceType"]=="Bundle" and reply["total"]==0 and not reply.get("entry")
            return 200
    finally:
        conn.close()
search="/apis/default/fhir/Patient?name=labtest&_count=50"
if data["auth"] is None:
    assert request("GET","/_pilot/clinic")==200
    assert request("GET","/oauth2/default/scope-authorize-confirm")==403
    assert request("POST","/oauth2/default/token")==403
    if data["credentialing"]:
        assert request("OPTIONS",search)==403
        assert request("OPTIONS","/apis/default/fhir/LicenseVerification/access")==204
        assert request("OPTIONS","/apis/default/fhir/ProviderOnboarding?attention=true&scope=active&limit=100")==204
    else:
        assert request("OPTIONS",search)==204
    assert request("GET",search)==403
    print("ready")
else:
    start=time.monotonic_ns()
    status=request("GET",search,data["auth"])
    print(status,time.monotonic_ns()-start)
"""

# The manager has no address on either guest bridge. In browser mode the
# probe and Chromium listeners both point at the same per-guest API socket.
RELAY = (
    inspect.getsource(clinic_relay.sockets)
    + r"""
import grp,select,stat,sys,time
from contextlib import ExitStack
# Read a single record. EOF on this stream is reserved for teardown.
vms,prefix,folder,uid,gid,browsers=json.loads(sys.stdin.readline(1024))
assert len(vms)==len(set(vms))==2 and uid>0 and gid>0
assert re.fullmatch(r"/run/dod-clinic-[a-zA-Z0-9]{8}",folder)
info=Path(folder).lstat()
assert uid==int(os.environ["SUDO_UID"]) and info.st_uid==uid and info.st_gid==gid==grp.getgrnam(CLINIC_GROUP).gr_gid
assert info.st_mode&0o7777==0o2710 and Path(folder).resolve()==Path(folder)
sockets(Path(folder),vms,uid,gid,connect=True)
sockets(Path(folder),vms,uid,gid)
try:
    sockets(Path(folder),vms[:1],uid,gid)
except ValueError:
    pass
else:
    raise RuntimeError("Incomplete VM set accepted")
gateway,source=subnet(prefix)
def stop(process):
    if process.poll() is None:
        process.terminate()
    process.wait(timeout=5)
with ExitStack() as stack:
    for vm in vms:
        verify(vm,prefix)
        isolated(vm,prefix)
        _,ns,_=names(vm)
        path=folder+"/"+vm+".sock"
        assert Path(path).is_socket() and Path(path).lstat().st_uid==uid
        for port in ((443,8443) if browsers else (8443,)):
            proc=relay(ns,gateway,port,path)
            stack.callback(stop,proc)
            until=time.monotonic()+4
            while not output("ip","netns","exec",ns,"ss","-Hlt","sport = :"+str(port)):
                assert proc.poll() is None and time.monotonic()<until
                time.sleep(.05)
            assert proc.poll() is None
    print("ready",flush=True)
    if select.select([sys.stdin],[],[],165)[0]:
        sys.stdin.readline()
print("closed",flush=True)
"""
)

INVENTORY = r"""
import sys
vms,prefix=json.load(sys.stdin)
assert len(vms)==len(set(vms))==2
result=[]
for vm in vms:
    fields=verify(vm,prefix)
    isolated(vm,prefix)
    result.append([int(vm),dict(part.split("=",1) for part in fields["smbios1"].split(","))["uuid"]])
print(json.dumps(result))
"""

# Never send shell parameters or credentials in the guest's command line.
PROBE = r"""
import sys
data=json.load(sys.stdin)
vm=data["id"]
assert dict(part.split("=",1) for part in verify(vm,data["prefix"])["smbios1"].split(","))["uuid"]==data["uuid"]
isolated(vm,data["prefix"])
data["gateway"],data["source"]=subnet(data["prefix"])
code=data.pop("program")
reply=json.loads(output("qm","guest","exec",vm,"--timeout","20","--pass-stdin","1","--",
    "/bin/bash","-ec",'''
    for marker in /etc/dod-kiosk/{asset,launcher} /etc/netbird/config.json; do
        test ! -e "$marker" && test ! -L "$marker" || exit 1
    done
    exec /usr/bin/setpriv --reuid=nobody --regid=nogroup --clear-groups --no-new-privs /usr/bin/python3 -IB -c "$1" "$(cat /sys/class/dmi/id/product_uuid)"
    ''',
    "check",code,data=json.dumps(data)))
if reply.get("exitcode")!=0 or reply.get("out-truncated"):
    lines=re.findall(r'File "<string>", line ([0-9]+)',reply.get("err-data",""))
    sys.exit("Guest probe failed at "+str(lines[-1:]))
value=reply["out-data"].strip()
assert value=="ready" or re.fullmatch(r"(?:200|403) [1-9][0-9]{0,11}",value)
print(value)
"""


def selected():
    raw = os.environ["DOD_PAIR_VMS"]
    if not re.fullmatch("[1-9][0-9]{2,7},[1-9][0-9]{2,7}", raw):
        raise ValueError("Set DOD_PAIR_VMS to two distinct isolated clinic VM IDs")
    vms = raw.split(",")
    if len(set(vms)) != 2:
        raise ValueError("Expected different VMs")
    return vms


def command(script):
    app = workspace.Workspace(deployment.load())
    program = "__name__ = 'clinic_guests'\n" + MANAGER + "\n" + script
    return [
        *app.manager_ssh(),
        app.cfg.node,
        "sudo -n python3 -IBu -c " + shlex.quote(program),
    ]


def inventory():
    return json.loads(
        subprocess.check_output(
            command(INVENTORY),
            input=json.dumps([selected(), PREFIX]).encode(),
            timeout=25,
        )
    )


class Guests:
    def __init__(self, employees, cert):
        self.cert = cert
        self.desks = {e.address: e.desk for e in employees}
        self.profiles = {e.address: e.adapter.cfg.fingerprint() for e in employees}
        self.credentialing = {
            e.address for e in employees if e.adapter.cfg.clinic_access
        }
        self.search_ms = {address: [] for address in self.desks}

    def query(self, address, auth=None):
        desk = self.desks[address]
        payload = {
            "cert": self.cert,
            "auth": auth,
            "id": str(desk.vmid),
            "uuid": desk.uuid,
            "profile": self.profiles[address],
            "credentialing": address in self.credentialing,
            "prefix": PREFIX,
            "program": GUEST,
        }
        probe = subprocess.run(
            command(PROBE),
            check=False,
            input=json.dumps(payload).encode(),
            stdout=subprocess.PIPE,
            timeout=45,
        )
        if probe.returncode:
            raise RuntimeError("Check clinic guest " + payload["id"])
        result = probe.stdout
        if auth is None:
            assert result == b"ready\n"
        else:
            match = re.fullmatch(rb"(200|403) ([1-9][0-9]{0,11})\n", result)
            assert match
            status, elapsed_ns = map(int, match.groups())
            if status == 200:
                self.search_ms[address].append(round(elapsed_ns / 1e6, 1))
            return status


@contextmanager
def connected(edge, employees):
    import select

    app = workspace.Workspace(deployment.load())
    ssh = [*app.manager_ssh(), app.cfg.node]
    info = subprocess.check_output(
        [
            *ssh,
            """set -eu
group=$(getent group dod-clinic-link | cut -d: -f3)
test -n "$group"
dir=$(sudo -n mktemp -d /run/dod-clinic-XXXXXXXX)
sudo -n chown "$(id -u):$group" "$dir"
sudo -n chmod 2710 "$dir"
echo "$dir"
id -u
echo "$group" """,
        ],
        text=True,
        timeout=12,
    )
    folder, uid, gid = info.splitlines()
    assert re.fullmatch("/run/dod-clinic-[A-Za-z0-9]{8}", folder)
    vms = selected()
    try:
        forwards = edge.links.manager_forwards(folder, map(int, vms))
        with subprocess.Popen(
            [*app.manager_ssh(), *forwards, app.cfg.node, "echo ready; cat >/dev/null"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as link:
            try:
                assert (
                    select.select([link.stdout], [], [], 15)[0]
                    and link.stdout.readline() == b"ready\n"
                )
                with subprocess.Popen(
                    command(RELAY), stdin=subprocess.PIPE, stdout=subprocess.PIPE
                ) as relay:
                    try:
                        relay.stdin.write(
                            (
                                json.dumps(
                                    [
                                        vms,
                                        PREFIX,
                                        folder,
                                        int(uid),
                                        int(gid),
                                        os.environ.get("DOD_PAIR_FLUTTER") == "1",
                                    ]
                                )
                                + "\n"
                            ).encode()
                        )
                        relay.stdin.flush()
                        assert (
                            select.select([relay.stdout], [], [], 22)[0]
                            and relay.stdout.readline() == b"ready\n"
                        )
                        guests = Guests(employees, edge.cert)
                        for e in employees:
                            guests.query(e.address)
                        print(
                            "PASS isolated Proxmox guests, assigned clinic profiles, TLS, CORS and refusal of guest browser and token requests",
                            flush=True,
                        )
                        yield guests
                    finally:
                        relay.stdin.close()
                        assert (
                            relay.wait(timeout=18) == 0
                            and relay.stdout.read() == b"closed\n"
                        )
            finally:
                link.stdin.close()
                link.wait(timeout=12)
    finally:
        subprocess.run(
            [
                *ssh,
                f"cd {folder} && rm -f -- {vms[0]}.sock {vms[1]}.sock && sudo -n rmdir {folder}",
            ],
            check=True,
            timeout=12,
        )
    print("PASS Proxmox relay and forwarding sockets closed", flush=True)
