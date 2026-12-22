#!/usr/bin/env python3
"""Run from the local Application Support copy. No secrets or browser overrides."""

import concurrent.futures
import hashlib
import ipaddress
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __package__:
    from . import deployment, status_view
else:
    import deployment
    import status_view

HOME = Path.home()
BASE = deployment.BASE
SCRIPT = BASE / "workspace.py"
CLT_PYTHON = "/Library/Developer/CommandLineTools/usr/bin/python3"
EMPLOYEE_ROUTES = {
    "bookmark": ("workspace", "/"),
    "desktop": ("desktop", "/workspace"),
    "launcher": ("desktop", "/open"),
    "viewer": ("desktop", "/"),
    "wake": ("desktop", "/workspace/wake"),
}
LIMA = "/opt/homebrew/bin/limactl"
LABEL = "com.desktopondemand.openemr"
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
CLINIC_PLIST = PLIST.with_name(LABEL + ".clinic.plist")
SSH = [
    "/usr/bin/ssh",
    "-F",
    "/dev/null",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=7",
    "-o",
    "ServerAliveInterval=15",
    "-o",
    "ServerAliveCountMax=3",
    "-o",
    "BatchMode=yes",
    "-o",
    "ExitOnForwardFailure=yes",
    "-o",
    "ControlPath=none",
    "-o",
    "ControlMaster=no",
    "-T",
]

# Run only over the controller's pinned operator channel. The browser-facing
# certificates are independently checked with the Mac's normal trust store.
CONTROL_TLS = """
import hashlib,json,socket,ssl,sys
from pathlib import Path
import pilot,retained_proxy
cfg=pilot.profile()
record=pilot.check_private(retained_proxy.TOKEN)
if (cfg.fingerprint()!=sys.argv[1] or record["profile"]!=cfg.fingerprint()
    or record["name"]!=cfg.peer_prefix+"-proxy" or type(record["port"]) is not int
    or not 1024<=record["port"]<=65535):
    raise ValueError("Wrong controller")
edge=Path.home()/"dod-private-edge"
if (edge/"deployment.json").read_bytes()!=(pilot.ROOT/"deployment.json").read_bytes():
    raise ValueError("Wrong private edge")
def check(pin,copy,port,names):
    if pin.is_symlink() or copy.is_symlink() or pin.read_bytes()!=copy.read_bytes():
        raise ValueError("Wrong edge pin")
    expected=ssl.PEM_cert_to_DER_cert(pin.read_text())
    context=ssl.create_default_context(cafile=str(pin))
    for name in names:
        with socket.create_connection(("127.0.0.1",port),timeout=3) as raw:
            with context.wrap_socket(raw,server_hostname=name) as conn:
                if conn.getpeercert(binary_form=True)!=expected:
                    raise ValueError("Wrong served certificate")
                expires=int(ssl.cert_time_to_seconds(conn.getpeercert()["notAfter"]))
    return expires
pin=pilot.PRIVATE/"tls.crt"
members=cfg.profiles() if getattr(cfg,"additional_desktops",()) else (cfg,)
report={
    "controller":check(pin,edge/"private/controller.crt",cfg.controller_port,["localhost"]),
    "proxy":check(retained_proxy.ROOT/"tls/tls.crt",edge/"private/routes/proxy.crt",
        record["port"],[cfg.host("workspace"),*(m.host("desktop") for m in members)]),
    "pin":hashlib.sha256(pin.read_bytes()).hexdigest(),
}
print(json.dumps(report))
"""


def browser_expiry(cfg):
    """Read the earliest served expiry over the exact Mac-only browser path."""
    context = ssl.create_default_context()
    expiries = []
    names = cfg.plan()["dns"]
    if len(names) != len(deployment.ROLES) + len(cfg.additional_desktops) or len(
        set(names)
    ) != len(names):
        raise ValueError("Expected distinct local HTTPS names for every assignment")
    for name in names:
        if set(socket.gethostbyname_ex(name)[2]) != {"127.0.0.1"}:
            raise ValueError("Browser name is not local")
        with (
            socket.create_connection(("127.0.0.1", cfg.https_port), timeout=4) as raw,
            context.wrap_socket(raw, server_hostname=name) as conn,
        ):
            expiries.append(
                int(ssl.cert_time_to_seconds(conn.getpeercert()["notAfter"]))
            )
    return min(expiries)


def certificate_report(values, manager_pin, now, *, browser=None):
    if (
        not isinstance(values, dict)
        or set(values) != {"controller", "proxy", "pin"}
        or not re.fullmatch("[0-9a-f]{64}", manager_pin)
        or manager_pin != values["pin"]
        or any(
            type(values[key]) is not int or not now < values[key] <= 253402300799
            for key in ("controller", "proxy")
        )
    ):
        raise ValueError("Cannot confirm private certificates")
    roles = ["controller", "proxy"]
    if browser is not None:
        if type(browser) is not int or not now < browser <= 253402300799:
            raise ValueError("Cannot confirm browser certificates")
        values = dict(values, browser=browser)
        roles.append("browser")
    return {
        key: {
            "expires_utc": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(values[key])
            ),
            "renew_within_30_days": values[key] - now <= 30 * 86400,
            "days_left": int((values[key] - now) // 86400),
        }
        for key in roles
    }


def agent_python():
    """Use an installed binary independent of xcode-select and removable drives."""
    binary = Path(os.environ.get("DOD_AGENT_PYTHON", CLT_PYTHON))
    if (
        not binary.is_absolute()
        or binary == Path("/usr/bin/python3")
        or not binary.is_file()
        or not os.access(binary, os.X_OK)
        or binary.stat().st_dev != BASE.stat().st_dev
        or binary.stat().st_uid not in (0, os.getuid())
        or binary.stat().st_mode & 0o022
    ):
        raise ValueError("Choose a local Python interpreter for the login agents")
    # Reject shims that delegate to an external Xcode, pyenv or checkout.
    code = (
        "import json, os, sys, ssl, socketserver, concurrent.futures; "
        "print(json.dumps([sys.version_info >= (3, 9), sys.executable, sys.base_prefix]))"
    )
    ok, exe, prefix = json.loads(output([str(binary), "-I", "-B", "-c", code]))
    if (
        not ok
        or not binary.samefile(exe)
        or Path(prefix).stat().st_dev != BASE.stat().st_dev
    ):
        raise ValueError("Use a local Python 3.9+ installation")
    return str(binary)


def boot_marker():
    value = output(["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"], timeout=3)
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value):
        raise ValueError("No Mac boot identity")
    return hashlib.sha256(value.lower().encode("ascii")).hexdigest()


def boot_record(previous, profile, marker, now):
    """Count launchd retries without confusing one with a Mac restart."""
    matching = (
        isinstance(previous, dict)
        and previous.get("profile") == profile
        and isinstance(previous.get("marker"), str)
        and bool(re.fullmatch("[0-9a-f]{64}", previous["marker"]))
        and type(previous.get("started")) is int
        and 0 < previous["started"] <= now
        and type(previous.get("attempts")) is int
        and previous["attempts"] > 0
        and type(previous.get("new_boot")) is bool
    )
    same = matching and previous["marker"] == marker
    record = {
        "profile": profile,
        "marker": marker,
        "new_boot": previous["new_boot"] if same else matching,
        "started": previous["started"] if same else now,
        "attempts": previous["attempts"] + 1 if same else 1,
    }
    if (
        same
        and type(previous.get("healthy")) is int
        and record["started"] <= previous["healthy"] <= now
    ):
        record["healthy"] = previous["healthy"]
    return record


class Startup:
    """Local observation only. Never open a bookmark, authenticate or power a VM."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.file = BASE / "startup.json"
        previous = None
        if self.file.is_file():
            previous = json.loads(self.file.read_bytes())
        self.record = boot_record(
            previous, cfg.fingerprint(), boot_marker(), int(time.time())
        )
        self.save()

    def save(self):
        tmp = self.file.with_suffix(".next")
        tmp.write_text(json.dumps(self.record) + "\n")
        tmp.replace(self.file)

    def check(self, checks):
        if not status_view.healthy(checks) or "healthy" in self.record:
            return
        site = plistlib.loads((BASE / "OpenEMR Workspace.webloc").read_bytes())
        if site != {"URL": self.cfg.plan()["bookmark"]}:
            return
        for path, label, action in (
            (PLIST, LABEL, "supervise"),
            (CLINIC_PLIST, LABEL + ".clinic", "serve-clinic"),
        ):
            job = plistlib.loads(path.read_bytes())
            if (
                job["Label"] != label
                or job.get("RunAtLoad") is not True
                or job.get("KeepAlive") is not True
                or job["WorkingDirectory"] != str(BASE)
                or job["ProgramArguments"]
                != [sys.executable, "-B", str(SCRIPT), action]
            ):
                return
            state = output(
                ["/bin/launchctl", "print", f"gui/{os.getuid()}/{label}"], timeout=3
            )
            if not re.search(r"^\tstate = running$", state, re.MULTILINE):
                return
        self.record["healthy"] = int(time.time())
        try:
            self.save()
        except OSError:
            del self.record["healthy"]
            raise


class BackgroundMonitor:
    """Keep slow operator SSH probes off the short-lived proxy refresh path."""

    def __init__(self, message, interval):
        self.message = message
        self.interval = interval
        self.pending = None
        self.refresh_at = 0
        self.report = {"pending": True}

    def start(self, pool, probe):
        if self.pending is None and time.monotonic() >= self.refresh_at:
            self.pending = pool.submit(probe)

    def poll(self, pool, probe):
        self.start(pool, probe)
        now = time.monotonic()
        if self.pending is not None and self.pending.done():
            try:
                self.report = {"checked": int(time.time()), **self.pending.result()}
                self.refresh_at = now + self.interval
            except Exception:  # noqa: BLE001 - probes must never interrupt sign-in.
                # Never export SSH args, remote output or credential paths.
                self.report = {
                    "checked": int(time.time()),
                    "error": self.message,
                }
                self.refresh_at = now + 120
            self.pending = None
        return self.report


def private_socket(path, limit=103):
    name = str(path)
    if (
        not re.fullmatch(r"/[-A-Za-z0-9_./ ]+", name)
        or ".." in Path(path).parts
        or len(os.fsencode(name)) > limit
    ):
        raise ValueError("Invalid private socket path")
    return name


def relay_flags(site, root, remote, *, manager=False):
    """Forward only the clinical subset, with a separate SSH socket per VM."""
    flags = []
    for m in site.clinicians():
        tls = private_socket(root / m.clinic_socket("tls"))
        if manager:
            dest = private_socket(remote / f"{m.vmid}.sock", 107)
            flags.extend(["-R", f"{dest}:{tls}"])
        else:
            api = private_socket(root / m.clinic_socket("api"))
            name = m.clinic_route() + ".sock"
            incoming = private_socket(remote / "ingress" / name, 107)
            outgoing = private_socket(remote / "links" / name, 107)
            flags.extend(["-L", f"{tls}:{incoming}", "-R", f"{outgoing}:{api}"])
    return flags


# Remote forward files survive a dropped SSH session on Linux. Refuse to
# unlink a listener, link, foreign file or an unexpected entry.
CLEAN_LINKS = r"""
import os,stat,subprocess,sys
from pathlib import Path
root=Path(sys.argv[1])
if not root.is_absolute():
    root=Path.home()/root
info=root.lstat()
if (root.resolve()!=root or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid()
    or stat.S_IMODE(info.st_mode)!=int(sys.argv[2],8)):
    sys.exit(1)
paths=[root/name for name in sys.argv[3:]]
if set(root.iterdir())-set(paths):
    sys.exit(1)
active=subprocess.check_output(["ss","-xlH"],text=True,timeout=4).split()
for path in paths:
    if path.is_symlink() or str(path) in active:
        sys.exit(1)
    if path.exists():
        info=path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1:
            sys.exit(1)
        path.unlink()
print(root)
"""


def clean_links(ssh, host, root, mode, files):
    cmd = shlex.join(["python3", "-IB", "-c", CLEAN_LINKS, str(root), mode, *files])
    return output([*ssh, host, cmd])


MANAGER_LINKS = Path("/run/dod-clinic-guests")


def operator_template(template, user):
    """Give the dedicated SSH operator the proxy image's file owner in a new VM."""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}", user) or user in {
        "root",
        "daemon",
        "nobody",
        "docker",
        "dodcontrol",
    }:
        raise ValueError("Choose a dedicated controller operator")
    # Quote even syntactically valid names like 'yes' that YAML could coerce.
    return (
        template
        + (f'\nuser:\n  name: "{user}"\n  uid: 1000\n  home: /home/{user}\n').encode()
    )


def lima_controller(machine, manager):
    """Verify the local instance and template before starting or contacting it."""
    if not re.fullmatch(deployment.LABEL, machine) or machine == manager:
        raise ValueError("Expected a dedicated controller VM")
    folder = HOME / ".lima" / machine
    config = folder / "lima.yaml"
    if (
        folder.is_symlink()
        or config.is_symlink()
        or config.stat().st_uid != os.getuid()
        or config.stat().st_mode & 0o022
    ):
        raise ValueError("Check the controller VM template")
    template = Path(__file__).with_name("controller.yaml").read_bytes()
    actual = config.read_bytes()
    operator = None
    if actual != template:
        match = re.search(rb'\nuser:\n  name: "([a-z][a-z0-9_-]{0,30})"\n', actual)
        operator = match[1].decode() if match else None
        if not operator or actual != operator_template(template, operator):
            raise ValueError("Check the controller VM template")
    row = json.loads(output([LIMA, "list", "--json", machine]))
    spec = row["config"]
    if operator:
        owner = spec["user"]
        if (
            owner["name"] != operator
            or owner["uid"] != 1000
            or owner["home"] != "/home/" + operator
        ):
            raise ValueError("Check the controller VM template and operator")
    if (
        row["name"] != machine
        or row["hostname"] != "lima-" + machine
        or row["status"] not in ("Stopped", "Running")
        or spec.get("plain") is not True
        or spec["arch"] != "aarch64"
        or spec["vmType"] != "vz"
        or spec.get("mounts")
        or spec.get("networks")
        or spec["ssh"].get("forwardAgent")
        or spec["ssh"].get("loadDotSSHPubKeys")
    ):
        raise ValueError("Unexpected controller VM configuration")
    return row


def controller_key(machine):
    alias = "lima-" + machine
    key = BASE / ("known-" + machine)
    if (
        not key.is_file()
        or key.is_symlink()
        or key.stat().st_uid != os.getuid()
        or key.stat().st_mode & 0o077
        or key.stat().st_nlink != 1
        or not re.fullmatch(
            re.escape(alias) + r" ssh-ed25519 [A-Za-z0-9+/]{68}\n", key.read_text()
        )
    ):
        raise ValueError("Check the controller SSH host key")
    return key


def local_ssh(machine, manager, user):
    row = lima_controller(machine, manager)
    port = row["sshLocalPort"]
    if (
        row["status"] != "Running"
        or row["sshAddress"] != "127.0.0.1"
        or type(port) is not int
        or not 1024 <= port <= 65535
        or user != row["config"]["user"]["name"]
    ):
        raise ValueError("Check the local controller endpoint")
    key = controller_key(machine)
    # Avoid Lima's existing multiplexed connection and generated SSH defaults.
    # Use only its local private key and this guest's pinned Ed25519 host key.
    alias = row["hostname"]
    return [
        *SSH,
        "-i",
        str(HOME / ".lima/_config/user"),
        "-p",
        str(port),
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "IdentityAgent=none",
        "-o",
        "HostKeyAlias=" + alias,
        "-o",
        "HostName=127.0.0.1",
        "-o",
        "NoHostAuthenticationForLocalhost=no",
        "-o",
        'UserKnownHostsFile="' + str(key) + '"',
        "-o",
        "GlobalKnownHostsFile=/dev/null",
        "-o",
        "UpdateHostKeys=no",
    ], user + "@" + alias


def require_lab_machine(site, machine):
    reserved = {site.controller, site.manager}
    binding = BASE / "controller-local.json"
    if os.path.lexists(binding):
        reserved.add(local_binding(site, binding).controller)
    # The destination has live material even before the binding is installed.
    folder = BASE / "controller-local"
    if os.path.lexists(folder / "credentials.tar"):
        reserved.add(deployment.load(folder / "destination.json").controller)
    if machine in reserved:
        raise ValueError("Choose a separate controller lab")


def local_operator(site, machine):
    require_lab_machine(site, machine)
    row = lima_controller(machine, site.manager)
    from dataclasses import replace

    return Workspace(
        replace(
            site,
            controller_transport="lima",
            controller=machine,
            ssh_user=row["config"]["user"]["name"],
        )
    )


def local_binding(cfg, path):
    """The machine running an enrolled site can change without reassigning guests."""
    from dataclasses import replace

    if not os.path.lexists(path):
        return None
    info = path.lstat()
    if (
        path.is_symlink()
        or not path.is_file()
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
        or info.st_mode & 0o077
        or info.st_size > 2048
    ):
        raise ValueError("Check the private local controller binding")
    data = json.loads(path.read_bytes(), object_pairs_hook=deployment.unique)
    if (
        not isinstance(data, dict)
        or set(data) != {"profile", "controller", "ssh_user"}
        or cfg.controller_transport != "tailscale"
        or cfg.assignment != "https"
        or cfg.platform_ip
        or cfg.https_port < 1024
        or data["profile"] != cfg.fingerprint()
        or data["controller"] == cfg.controller
    ):
        raise ValueError("Binding does not match this enrolled site")
    target = replace(
        cfg,
        controller_transport="lima",
        controller=data["controller"],
        ssh_user=data["ssh_user"],
    )
    operator_template(b"", target.ssh_user)
    return target


class Workspace:
    def __init__(self, cfg):
        self.cfg = cfg
        self.local = None
        binding = BASE / "controller-local.json"
        if (
            os.path.lexists(binding)
            and getattr(cfg, "controller_transport", None) == "tailscale"
            and deployment.MAC.exists()
        ):
            installed = deployment.load()
            if installed.fingerprint() == cfg.fingerprint():
                self.local = local_binding(cfg, binding)
        self.desk = BASE / cfg.desktop
        self.ssh_config = HOME / ".lima" / cfg.manager / "ssh.config"

    def machine(self):
        row = json.loads(output([LIMA, "list", "--json", self.cfg.manager]))
        if row["name"] != self.cfg.manager:
            raise ValueError("Unexpected manager")
        return row["status"]

    def manager_disk(self):
        # An external volume can mount after the login agent starts. Let
        # launchd retry without asking Lima to open a missing or empty disk.
        path = (self.ssh_config.parent / "disk").resolve(strict=True)
        if (
            not path.is_file()
            or path.stat().st_size == 0
            or not os.access(path, os.R_OK | os.W_OK)
        ):
            raise ValueError("Existing Lima disk unavailable")
        return path

    def storage(self):
        # A relocated sparse disk can fill its host volume before Proxmox fills.
        mac = shutil.disk_usage(self.manager_disk()).free // (1024**2)
        setting = self.desk / "storage-reserve-mib"
        raw = setting.read_text().strip() if setting.exists() else "8192"
        if not re.fullmatch("[1-9][0-9]{0,8}", raw):
            raise ValueError("Check storage reserve")
        command = (
            "/usr/bin/python3 -I -B -c 'import shutil; "
            'print(shutil.disk_usage("/var/lib/vz/images").free//1048576)\''
        )
        value = output([*self.manager_ssh(), self.cfg.node, command], timeout=8)
        if not re.fullmatch("[0-9]{1,12}", value):
            raise ValueError("Unexpected storage response")
        return {"mac_mib": mac, "manager_mib": int(value), "reserve_mib": int(raw)}

    def employees(self, *, rehearse=False):
        if self.cfg.assignment != "https":
            raise ValueError("Requires commissioned HTTPS deployment")
        action = "rehearse" if rehearse else "audit"
        command = (
            "cd /opt/dod-workspace && sudo -n /usr/bin/python3 -B -m pilot.employees "
            + action
            + " "
            + self.cfg.fingerprint()
        )
        data = json.loads(
            output([*self.manager_ssh(), self.cfg.node, command], timeout=55)
        )
        return status_view.employees({**data, "checked": int(time.time())})

    def advisories(self, desktop=None):
        if self.cfg.assignment != "https":
            raise ValueError("Requires commissioned HTTPS deployment")
        command = (
            "cd /opt/dod-workspace && sudo -n /usr/bin/python3 -B -m pilot.package_check status "
            + self.cfg.fingerprint()
        )
        if desktop is not None:
            if not any(member.desktop == desktop for member in self.cfg.profiles()):
                raise ValueError("Unknown desktop label")
            command += " --desktop " + shlex.quote(desktop)
        return json.loads(
            output([*self.manager_ssh(), self.cfg.node, command], timeout=30)
        )

    def certificates(self):
        if self.cfg.assignment != "https":
            raise ValueError("Requires commissioned HTTPS deployment")
        ssh, host = self.controller_ssh()
        command = (
            "cd ~/dod-netbird-pilot && python3 -B -c "
            + shlex.quote(CONTROL_TLS)
            + " "
            + self.cfg.fingerprint()
        )
        report = json.loads(output([*ssh, host, command]))
        pin = output(
            [*self.manager_ssh(), self.cfg.node, "sudo -n sha256sum /root/nb/ca.crt"]
        )
        return certificate_report(
            report,
            pin.removesuffix("  /root/nb/ca.crt"),
            time.time(),
            browser=browser_expiry(self.cfg) if self.local else None,
        )

    def ensure_controller(self):
        target = self.local or self.cfg
        if target.controller_transport != "lima":
            return
        machine = target.controller
        row = lima_controller(machine, self.cfg.manager)
        controller_key(machine)
        if target.ssh_user != row["config"]["user"]["name"]:
            raise ValueError("Check the configured controller operator")
        if row["status"] == "Stopped":
            disk = (HOME / ".lima" / machine / "disk").resolve(strict=True)
            if (
                not disk.is_file()
                or disk.stat().st_uid != os.getuid()
                or disk.stat().st_mode & 0o077
                or not disk.stat().st_size
                or not os.access(disk, os.R_OK | os.W_OK)
            ):
                raise ValueError("Existing controller disk unavailable")
            output([LIMA, "start", "--tty=false", "--timeout=180s", machine], 210)
        ssh, host = self.controller_ssh()
        if output([*ssh, host, "hostname"]) != row["hostname"]:
            raise ValueError("Different controller host")

    def controller_ssh(self):
        target = self.local or self.cfg
        if target.controller_transport == "lima":
            return local_ssh(target.controller, target.manager, target.ssh_user)
        peers = json.loads(output(["/usr/local/bin/tailscale", "status", "--json"]))[
            "Peer"
        ]
        (host,) = (
            p["DNSName"]
            for p in peers.values()
            if p["HostName"].lower() == self.cfg.controller and p["Online"]
        )
        known = HOME / "Library/Application Support/Tailscale/ssh_known_hosts"
        if not host.endswith(".ts.net.") or not output(
            ["/usr/bin/ssh-keygen", "-F", host, "-f", str(known)]
        ):
            raise ValueError("Missing trusted controller host")

        return (
            SSH + ["-o", f'UserKnownHostsFile="{known}"', "-o", "HostKeyAlias=" + host],
            self.cfg.ssh_user + "@" + host[:-1],
        )

    def private_clinics(self):
        return len(self.cfg.clinicians()) > 1

    def supervisor_links(self):
        def forward(port):
            return f"127.0.0.1:{port}:127.0.0.1:{port}"

        ssh, host = self.controller_ssh()
        manager = self.manager_ssh()
        extra = []
        if self.private_clinics():
            self.enable_relays("prepare")
            names = [f"{m.vmid}.sock" for m in self.cfg.clinicians()]
            if clean_links(manager, self.cfg.node, MANAGER_LINKS, "2710", names) != str(
                MANAGER_LINKS
            ):
                raise ValueError("Untrusted manager relay directory")
            extra = relay_flags(self.cfg, BASE, MANAGER_LINKS, manager=True)
        browser = []
        if self.local:
            # The VM's .1 listener permits private clinic operations. Mac
            # browsers must reach only the separate .3 listener in the VM.
            port = self.cfg.https_port
            browser = ["-L", f"127.0.0.1:{port}:127.0.0.3:{port}"]
        return [
            [*ssh, "-N", "-L", forward(self.cfg.controller_port), *browser, host],
            [
                *manager,
                "-N",
                "-R",
                forward(self.cfg.controller_port),
                "-R",
                forward(self.cfg.clinic_port),
                *extra,
                self.cfg.node,
            ],
        ]

    def clinic_link(self):
        ssh, host = self.controller_ssh()
        names = ["clinic.sock"]
        if self.private_clinics():
            names.extend(m.clinic_route() + ".sock" for m in self.cfg.clinicians())
        remote = clean_links(ssh, host, "dod-private-edge/private/links", "700", names)
        if not re.fullmatch(
            r"/[-A-Za-z0-9_./]+/dod-private-edge/private/links", remote
        ):
            raise ValueError("Invalid private edge directory")
        extra = []
        if self.private_clinics():
            extra = relay_flags(self.cfg, BASE, Path(remote).parent)
            for m in self.cfg.clinicians():
                path = BASE / m.clinic_socket("tls")
                if path.exists() or path.is_symlink():
                    if (
                        path.is_symlink()
                        or not path.is_socket()
                        or path.stat().st_uid != os.getuid()
                    ):
                        raise ValueError("Unsafe local socket")
                    import errno

                    with socket.socket(socket.AF_UNIX) as probe:
                        if probe.connect_ex(str(path)) != errno.ECONNREFUSED:
                            raise ValueError("Clinic TLS connection still active")
                    path.unlink()
        return [
            *ssh,
            "-N",
            "-L",
            f"127.0.0.1:{self.cfg.clinic_port}:127.0.0.1:{self.cfg.https_port}",
            "-R",
            f"{remote}/clinic.sock:{BASE / 'clinic.sock'}",
            *extra,
            host,
        ]

    def clinic_check(self):
        cfg = self.cfg
        args = ["/usr/bin/curl", "-q", "--noproxy", "*", "--max-time", "6", "-fsS"]
        endpoint = "/_pilot/site" if self.private_clinics() else "/_pilot/clinic"
        reply = output(
            [
                *args,
                "--connect-to",
                f"{cfg.host('clinic')}:{cfg.https_port}:127.0.0.1:{cfg.clinic_port}",
                cfg.origin("clinic") + endpoint,
            ]
        )
        if reply != cfg.fingerprint():
            return False
        if self.private_clinics():
            for m in cfg.clinicians():
                if (
                    output(
                        [
                            *args,
                            "--unix-socket",
                            str(BASE / m.clinic_socket("tls")),
                            cfg.origin("clinic") + "/_pilot/clinic",
                        ]
                    )
                    != m.fingerprint()
                ):
                    return False
        return True

    def enable_relays(self, action="connect"):
        if action not in ("prepare", "connect"):
            raise ValueError("Unknown relay action")
        script = (
            "cd /opt/dod-workspace && sudo -n python3 -B -m pilot.clinic_relay "
            + action
            + " "
            + self.cfg.fingerprint()
        )
        if output([*self.manager_ssh(), self.cfg.node, script], timeout=25) != "ready":
            raise ValueError("Could not verify manager clinic sockets")

    def manager_ssh(self):
        known = self.desk / "manager_hosts"
        if (
            self.desk.is_symlink()
            or self.desk.stat().st_uid != os.getuid()
            or self.desk.stat().st_mode & 0o077
            or not known.is_file()
            or known.is_symlink()
            or known.stat().st_uid != os.getuid()
            or known.stat().st_mode & 0o022
        ):
            raise ValueError("Check the pinned manager host key")
        return [
            *SSH[:2],
            str(self.ssh_config),
            *SSH[3:],
            "-o",
            f'UserKnownHostsFile="{known}"',
            "-o",
            "HostKeyAlias=" + self.cfg.manager,
            "-o",
            "NoHostAuthenticationForLocalhost=no",
        ]

    def sync_proxy(self):
        ssh, host = self.controller_ssh()
        try:
            source = output(
                ssh
                + [host, "cd ~/dod-netbird-pilot && python3 -B proxy_source.py source"]
            )
            if json.loads(source)["profile"] != self.cfg.fingerprint():
                raise ValueError("Unexpected proxy controller")
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            source = "{}"
        cmd = (
            "cd /opt/dod-workspace && sudo -n /usr/bin/python3 -B -m pilot.manager proxy --profile-id "
            + self.cfg.fingerprint()
        )
        subprocess.run(
            self.manager_ssh() + [self.cfg.node, cmd],
            input=source,
            text=True,
            timeout=15,
            capture_output=True,
            check=False,
        )

    def manager(self, action):
        if action not in ("check", "stop", "start"):
            raise ValueError("Unknown VM operation")
        return output(
            self.manager_ssh()
            + [
                self.cfg.node,
                "cd /opt/dod-workspace && sudo -n /usr/bin/python3 -B -m pilot.manager "
                + action
                + " --profile-id "
                + self.cfg.fingerprint(),
            ],
            200 if action != "check" else 30,
        )

    def ensure(self):
        state = self.machine()
        if state == "Running":
            return
        if (
            state != "Stopped"
            or "plain: true"
            not in (self.ssh_config.parent / "lima.yaml").read_text().splitlines()
        ):
            raise RuntimeError("Manager unavailable or automatic forwarding enabled")
        self.manager_disk()
        output([LIMA, "start", "--tty=false", "--timeout=180s", self.cfg.manager], 210)

    def routes(self):
        """Exercise the signed-out employee entry points without following redirects."""
        if self.cfg.assignment != "https":
            raise ValueError("Requires commissioned HTTPS deployment")
        results = {}
        for route, (label, _) in EMPLOYEE_ROUTES.items():
            members = self.cfg.profiles() if label == "desktop" else (self.cfg,)
            for i, member in enumerate(members, 1):
                key = route if i == 1 else f"{route}_{i}"
                try:
                    results[key] = self.probe(
                        label,
                        bookmark=True,
                        route=route,
                        member=member if label == "desktop" else None,
                    )
                except (OSError, ValueError, subprocess.SubprocessError):
                    results[key] = False
        return results

    def probe(self, label, *, discovery=False, bookmark=False, route=None, member=None):
        if label not in deployment.ROLES or (discovery and label != "login"):
            return False
        # Keep the transport bound to the whole enrolled roster. Only the
        # desktop hostname and its Origin can vary between assignments.
        if member is not None and (
            label != "desktop" or member not in self.cfg.profiles()
        ):
            return False
        endpoint = self.cfg if member is None else member
        path = "/workspace" if label == "desktop" else "/"
        extra = []
        if route is not None:
            if not bookmark or discovery or route not in EMPLOYEE_ROUTES:
                return False
            role, path = EMPLOYEE_ROUTES[route]
            if label != role:
                return False
            # No real identity, credentials or cookies. A forged user header
            # must never replace the required login redirect.
            extra = ["-H", "X-NetBird-User: invalid@example.invalid"]
            if route == "wake":
                extra.extend(
                    [
                        "-X",
                        "POST",
                        "-H",
                        "X-DOD-Request: 1",
                        "-H",
                        "Origin: " + endpoint.origin(label),
                    ]
                )
        host = endpoint.host(label)
        origin = endpoint.origin(label)
        if self.local:
            ip = "127.0.0.1"
        elif self.cfg.platform_ip:
            ip = self.cfg.platform_ip
        elif self.cfg.controller_transport == "lima":
            # The browser must reach the gateway on its own VPN interface.
            # Never publish the employee site on a loopback or shared LAN IP.
            ssh, dest = self.controller_ssh()
            ip = output([*ssh, dest, "tailscale ip -4"])
        else:
            ip = output(["/usr/local/bin/tailscale", "ip", "-4", self.cfg.controller])
        if (
            not self.local
            and not self.cfg.platform_ip
            and ipaddress.ip_address(ip) not in ipaddress.ip_network("100.64.0.0/10")
        ) or set(socket.gethostbyname_ex(host)[2]) != {ip}:
            return False
        # Check DNS first. Pin this request to the same endpoint even across DNS changes.
        reply = output(
            [
                "/usr/bin/curl",
                "-q",
                "--noproxy",
                "*",
                "--connect-timeout",
                "4",
                "--max-time",
                "7",
                "--resolve",
                f"{host}:{self.cfg.https_port}:{ip}",
                "-sS",
                *(
                    [
                        "-o",
                        "/dev/null",
                        "-w",
                        "%{http_code} %{redirect_url}",
                        *extra,
                        origin + path,
                    ]
                    if bookmark
                    else [
                        "--fail",
                        "--max-filesize",
                        "131072",
                        f"{origin}/oauth2/.well-known/openid-configuration",
                    ]
                    if discovery
                    else [
                        "-o",
                        "/dev/null",
                        "-w",
                        "%{http_code}",
                        f"{origin}/_pilot/tls",
                    ]
                ),
            ]
        )
        if bookmark:
            code, _, target = reply.partition(" ")
            url = urlsplit(target)
            query = parse_qs(url.query, keep_blank_values=True)
            return (
                code == "302"
                and url.scheme == "https"
                and url.netloc == self.cfg.authority("login")
                and url.path == "/oauth2/auth"
                and not url.fragment
                and query.get("client_id") == ["netbird-dashboard"]
                and query.get("redirect_uri")
                == [self.cfg.origin("login") + "/api/reverse-proxy/callback"]
                and query.get("code_challenge_method") == ["S256"]
                and len(query.get("state", [])) == 1
                and bool(query["state"][0])
                and len(query.get("code_challenge", [])) == 1
                and bool(re.fullmatch("[A-Za-z0-9_-]{43}", query["code_challenge"][0]))
            )
        if not discovery:
            return reply == "204"
        doc = json.loads(reply)
        issuer = f"{origin}/oauth2"
        return isinstance(doc, dict) and all(
            doc.get(k) == issuer + path
            for k, path in (
                ("issuer", ""),
                ("authorization_endpoint", "/auth"),
                ("jwks_uri", "/keys"),
                ("token_endpoint", "/token"),
            )
        )

    def health(self):
        plan = self.cfg.plan()
        info = {"callback_matches_assignment": plan["callback_matches_assignment"]}
        with concurrent.futures.ThreadPoolExecutor(6) as pool:

            def probe(label, **options):
                if label == "desktop" and self.cfg.additional_desktops:
                    return all(
                        self.probe(label, member=m, **options)
                        for m in self.cfg.profiles()
                    )
                return self.probe(label, **options)

            jobs = {
                "tls_" + label: pool.submit(probe, label) for label in deployment.ROLES
            }
            jobs["login_issuer"] = pool.submit(self.probe, "login", discovery=True)
            jobs["clinic_service"] = pool.submit(self.clinic_check)
            for role in ("workspace", "desktop"):
                jobs[role + "_signin"] = pool.submit(probe, role, bookmark=True)
            jobs["manager"] = pool.submit(self.manager, "check")
            for name, future in jobs.items():
                try:
                    if name == "manager":
                        info.update(json.loads(future.result()))
                    else:
                        info[name] = future.result()
                except (OSError, ValueError, subprocess.SubprocessError):
                    info[name] = False
        return info

    def supervise(self, clinic=False):
        self.cfg.clinicians()
        children = []
        monitor = BackgroundMonitor("Unable to verify private TLS", 3600)
        advisories = BackgroundMonitor("Unable to check advisory reports", 300)
        storage = BackgroundMonitor("Unable to check free space", 60)
        employees = BackgroundMonitor("Unable to verify employee assignments", 0)
        history = []
        startup = None
        if not clinic and self.cfg.assignment == "https":
            try:
                startup = Startup(self.cfg)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            try:
                previous = json.loads((BASE / "health.json").read_bytes())
                if (
                    isinstance(previous, dict)
                    and previous.get("profile") == self.cfg.fingerprint()
                ):
                    history = previous.get("proxy_history")
            except (OSError, ValueError):
                pass
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)

        def finish(*_):
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, finish)
        try:
            if clinic:
                links = [
                    self.clinic_link(),
                    [sys.executable, "-B", str(BASE / "clinic.py"), "serve"],
                ]
            else:
                self.ensure_controller()
                self.ensure()
                links = self.supervisor_links()
            for link in links:
                children.append(
                    subprocess.Popen(
                        link,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                )
            if not clinic and self.private_clinics():
                self.enable_relays()
            while all(child.poll() is None for child in children):
                if clinic:
                    time.sleep(1)
                    continue
                if self.cfg.assignment == "https":
                    self.sync_proxy()
                    # Observe assignments alongside normal checks. Do not wait
                    # for a slow manager or delay the next proxy refresh.
                    employees.start(pool, self.employees)
                checks = self.health()
                report = {"checked": int(time.time()), "checks": checks}
                if self.cfg.assignment == "https":
                    history = status_view.proxy_history(
                        history, report["checked"], report["checks"]
                    )
                    report["profile"] = self.cfg.fingerprint()
                    report["proxy_history"] = history
                    if startup is not None:
                        try:
                            startup.check(report["checks"])
                            report["startup"] = startup.record
                        except (
                            OSError,
                            KeyError,
                            TypeError,
                            ValueError,
                            plistlib.InvalidFileException,
                            subprocess.SubprocessError,
                        ):
                            pass
                    report["local_controller"] = self.local is not None
                    report["certificates"] = monitor.poll(pool, self.certificates)
                    report["advisories"] = advisories.poll(pool, self.advisories)
                    report["storage"] = storage.poll(pool, self.storage)
                    report["employees"] = employees.poll(pool, self.employees)
                    try:
                        status_view.publish(BASE, report)
                    except (OSError, ValueError, KeyError, TypeError):
                        report["status_page_failed"] = True
                tmp = BASE / "health.tmp"
                tmp.write_text(json.dumps(report) + "\n")
                tmp.replace(BASE / "health.json")
                for _ in range(20 if self.cfg.assignment == "https" else 30):
                    if any(child.poll() is not None for child in children):
                        return
                    time.sleep(1)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            for child in children:
                if child.poll() is None:
                    child.terminate()
            for child in children:
                child.wait(timeout=35 if clinic else 8)

    def install_clinic(self):
        self.cfg.clinicians()
        if not (BASE / "clinic/retained-clinic").is_file():
            raise ValueError("Prepare the synthetic clinic first")
        job = plistlib.loads(PLIST.read_bytes())
        python = agent_python()
        if job["ProgramArguments"][0] != python:
            raise ValueError("Reinstall the workspace supervisor with the same Python")
        binaries = [
            shutil.which(name) for name in ("mariadbd", "mariadb", "php", "php-cgi")
        ]
        if not all(
            p and Path(p).is_absolute() and Path(p).stat().st_dev == BASE.stat().st_dev
            for p in binaries
        ):
            raise ValueError("Add MariaDB and PHP to PATH first")
        for name in ("clinic.py", "check-clinic.php", "revoke-clinic.php"):
            copy = BASE / (name + ".next")
            copy.write_bytes(Path(__file__).with_name(name).read_bytes())
            copy.chmod(0o600)
            copy.replace(BASE / name)
        job["Label"] = LABEL + ".clinic"
        job["ProgramArguments"] = [
            python,
            "-B",
            str(SCRIPT),
            "serve-clinic",
        ]
        paths = [str(Path(p).parent) for p in binaries]
        paths.extend(job["EnvironmentVariables"]["PATH"].split(":"))
        job["EnvironmentVariables"]["PATH"] = ":".join(dict.fromkeys(paths))
        CLINIC_PLIST.write_bytes(plistlib.dumps(job))
        print("Installed the retained clinic LaunchAgent.")

    def install(self):
        self.cfg.clinicians()
        if not self.desk.is_dir() or not (self.desk / "manager_hosts").is_file():
            raise RuntimeError("The retained manager has not been provisioned")
        self.manager_ssh()
        python = agent_python()
        for name in (
            "deployment.py",
            "status.html",
            "status_view.py",
            "controller.yaml",
        ):
            copy = BASE / (name + ".next")
            copy.write_bytes(Path(__file__).with_name(name).read_bytes())
            copy.chmod(0o600)
            copy.replace(BASE / name)
        dest = BASE / "workspace.next"
        dest.write_bytes(Path(__file__).read_bytes())
        dest.chmod(0o700)
        dest.replace(SCRIPT)
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        job = {
            "Label": LABEL,
            "ProgramArguments": [python, "-B", str(SCRIPT), "supervise"],
            "RunAtLoad": True,
            "KeepAlive": True,
            "ThrottleInterval": 20,
            "WorkingDirectory": str(BASE),
            "EnvironmentVariables": {
                "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
            },
        }
        PLIST.write_bytes(plistlib.dumps(job))
        (BASE / "OpenEMR Workspace.webloc").write_bytes(
            plistlib.dumps({"URL": self.cfg.plan()["bookmark"]})
        )
        command = BASE / "OpenEMR Pilot.command"
        command.write_text(
            f'#!/bin/sh\nexec {shlex.quote(python)} -B "$(dirname "$0")/workspace.py" open\n'
        )
        command.chmod(0o700)
        print("Installed LaunchAgent and bookmark under Application Support.")


def output(args, timeout=15):
    return subprocess.check_output(
        args, text=True, timeout=timeout, stderr=subprocess.DEVNULL
    ).strip()


def main():
    os.umask(0o077)
    app = Workspace(deployment.load())
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    desktop = None
    if len(sys.argv) == 4 and sys.argv[1:3] == ["advisories", "--desktop"]:
        action, desktop = "advisories", sys.argv[3]
    if action == "install":
        app.install()
    elif action == "install-clinic":
        app.install_clinic()
    elif action == "serve-clinic":
        app.supervise(clinic=True)
    elif action == "supervise":
        app.supervise()
    elif action in ("start", "stop"):
        print(app.manager(action))
    elif action in ("employees", "rehearse-employees"):
        print(
            json.dumps(
                app.employees(rehearse=action == "rehearse-employees"), sort_keys=True
            )
        )
    elif action == "storage":
        report = status_view.storage({**app.storage(), "checked": int(time.time())})
        print(json.dumps(report, sort_keys=True))
        if report["low"]:
            sys.exit(10)
    elif action == "advisories":
        report = app.advisories(desktop)
        print(json.dumps(report, sort_keys=True))
        if report["overdue"] or not all(report["timers"].values()):
            sys.exit(1)
        if report["review"] or report["inventory_overdue"]:
            sys.exit(10)
    elif action == "certificates":
        report = app.certificates()
        print(json.dumps(report, sort_keys=True))
        if any(item["renew_within_30_days"] for item in report.values()):
            sys.exit(2)
    elif action == "routes":
        results = app.routes()
        print(json.dumps(results, sort_keys=True))
        if not all(results.values()):
            sys.exit(1)
    elif action == "check":
        report = app.health()
        print(json.dumps(report, sort_keys=True))
        if not status_view.healthy(report):
            sys.exit(1)
    elif action == "open":
        if not app.probe("workspace"):
            sys.exit(
                "The private workspace cannot be reached over trusted HTTPS. Check the VPN."
            )
        subprocess.run(["/usr/bin/open", app.cfg.plan()["bookmark"]], check=True)
    else:
        sys.exit(
            "Usage: workspace.py install|install-clinic|check|routes|certificates|advisories|employees|rehearse-employees|storage|start|stop|open|supervise|serve-clinic"
        )


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(
            f"Workspace unavailable ({type(error).__name__}). Run the health check or inspect the manager."
        )
