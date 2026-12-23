"""Private, reversible configuration for one additional Mac workspace guest."""

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

if __package__:
    from . import mac_gateway
else:
    import mac_gateway

require = mac_gateway.require
read = mac_gateway.private_file


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write(path, data):
    with path.open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def sync(folder):
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def files(folder, names):
    return {
        name: read(folder / name) if os.path.lexists(folder / name) else None
        for name in names
    }


def install(root, original, desired):
    """Refuse unrelated edits before the first write and recheck each destination."""
    require(original.keys() == desired.keys() and original)
    current = files(root, original)
    require(
        all(raw in (original[name], desired[name]) for name, raw in current.items())
    )
    for name, data in desired.items():
        path = root / name
        require(path.parent.resolve() == path.parent)
        if current[name] == data:
            continue
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            source = Path(tmp) / "next"
            if data is not None:
                write(source, data)
            require(files(root, [name])[name] == current[name])
            if data is None:
                path.unlink()
            else:
                source.replace(path)
            sync(path.parent)
    require(files(root, desired) == desired)


def environment(site, image):
    """Retain the exact Docker gateway and the controller's isolated network."""
    import ipaddress

    import deployment

    def network(name, fmt):
        return subprocess.check_output(
            ["docker", "network", "inspect", name, "--format", fmt],
            timeout=8,
            text=True,
        ).strip()

    address = ipaddress.IPv4Address(
        network("bridge", "{{range .IPAM.Config}}{{.Gateway}}{{end}}")
    )
    subnet = ipaddress.IPv4Network(
        network("dod-netbird-pilot_default", "{{(index .IPAM.Config 0).Subnet}}")
    )
    space = ipaddress.IPv4Network("172.16.0.0/12")
    require(address in space and subnet.subnet_of(space) and address not in subnet)
    origins = [site.origin(role) for role in deployment.ROLES]
    origins.extend(m.origin("desktop") for m in site.profiles()[1:])
    return (
        f"DOD_CADDY_IMAGE={image}\nDOD_PRIVATE_IP=127.0.0.3\nDOD_UID=1000\nDOD_GID=1000\n"
        f"DOD_CONTROLLER_IP={address}\nDOD_CONTROLLER_NET={subnet}\n"
        f"DOD_SITES={', '.join(origins)}\nDOD_LOGIN_HOST={site.host('login')}\n"
        f"DOD_CLINIC_HOST={site.host('clinic')}\nDOD_CLINIC_AUTHORITY={site.authority('clinic')}\n"
        f"DOD_CONTROLLER_PORT={site.controller_port}\n"
    ).encode()


def backup(folder, originals, review):
    """The snapshot directory is never mounted into a container."""
    require(not os.path.lexists(folder))
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        dest = Path(tmp) / "rollback"
        dest.mkdir(mode=0o700)
        for name, raw in originals.items():
            path = dest / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if raw is not None:
                write(path, raw)
        write(dest / "review.json", review)
        require(files(dest, originals) == originals)
        for p in sorted(dest.rglob("*"), reverse=True):
            if p.is_dir():
                sync(p)
        sync(dest)
        dest.rename(folder)
        sync(folder.parent)


def drill(original, proposed, *, inspect_copy=None):
    """Apply and reverse actual bytes outside the live mounts."""
    import shutil

    require(
        len(Path("/proc/swaps").read_text().splitlines()) == 1
        and subprocess.check_output(
            ["findmnt", "-n", "-o", "FSTYPE", "-T", "/dev/shm"], timeout=5
        ).strip()
        == b"tmpfs"
    )
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        root = Path(tmp) / "copy"
        backup(root, original, b"{}")
        if inspect_copy is not None:
            inspect_copy(root, False)
        install(root, original, proposed)
        if inspect_copy is not None:
            inspect_copy(root, True)
        install(root, proposed, original)
        if inspect_copy is not None:
            inspect_copy(root, False)
        require(files(root, original) == original)
        shutil.rmtree(root)


def clinical_change(before, after, render):
    """Only the addition of a clinic client needs a new private listener file."""
    require(
        before.assignment == "https"
        and not before.application
        and not before.clinic_access
        and len(before.clinicians()) == 1
        and after.profiles()[:-1] == before.profiles()
    )
    member = after.profiles()[-1]
    if member.application:
        require(
            after.clinicians() == before.clinicians() and not member.provider_client
        )
        return None
    require(
        member.clinic_access == "credentialing"
        and len(after.clinicians()) == 2
        and callable(render)
    )
    listeners = render(after)
    require(
        not render(before)
        and listeners
        and listeners.count("bind unix//run/ingress/") == 2
    )
    return listeners.encode()


def changes(before, after, image, source, *, preview, render=None):
    import retained_proxy

    import pilot

    home = Path.home()
    edge = home / "dod-private-edge"
    private = edge / "private"
    parent = home / ".dod-workspace-rosters"
    staged = parent / after.fingerprint()
    require(
        Path.cwd() == pilot.ROOT == home / "dod-netbird-pilot" and os.getuid() == 1000
    )
    listeners = clinical_change(before, after, render)
    allowed = {"clinic.caddy"} if listeners else set()
    for path in (
        parent,
        staged,
        edge,
        private,
        private / "clinical",
        private / "site",
        private / "routes",
        retained_proxy.ROOT,
        retained_proxy.ROOT / "tls",
    ):
        preview.directory(path)
    require(
        {p.name for p in (private / "clinical").iterdir()} <= allowed
        and read(private / "controller.crt") == read(pilot.PRIVATE / "tls.crt")
        and read(edge / "local.yaml").decode()
        == mac_gateway.edge_compose(read(edge / "edge-compose.yaml").decode())
    )
    caddy = read(edge / "Caddyfile").decode()
    old = preview.browser_inputs(private, before)
    pairs = preview.browser_inputs(private, after)
    require(
        len(pairs) == len(old) + 2
        and all(pairs[name] == data for name, data in old.items())
    )
    require(set(old) <= {p.name for p in (private / "site").iterdir()} <= set(pairs))
    require(all(read(private / "site" / name) == raw for name, raw in old.items()))
    require(
        {p.name for p in (private / "routes").iterdir()}
        == {"employees.caddy", "proxy.crt"}
    )
    require(
        {p.name for p in (retained_proxy.ROOT / "tls").iterdir()}
        == {"tls.crt", "tls.key"}
    )
    token = retained_proxy.TOKEN.relative_to(home)
    record = pilot.check_private(source / token)
    require(
        set(record) == {"id", "profile", "name", "port", "token"}
        and record["profile"] == before.fingerprint()
        and record["name"] == before.peer_prefix + "-proxy"
    )

    def material(site):
        proposed = site == after
        profile = (json.dumps(site.settings(), indent=2) + "\n").encode()
        data = {}
        for name in sorted(pairs.keys() - old.keys()):
            data[private / "site" / name] = pairs[name] if proposed else None
        for directory, names in (
            (retained_proxy.ROOT / "tls", ("tls.crt", "tls.key")),
            (private / "routes", ("employees.caddy", "proxy.crt")),
        ):
            for name in names:
                data[directory / name] = read(
                    staged / name
                    if proposed
                    else source / directory.relative_to(home) / name
                )
        if listeners:
            data[private / "clinical/clinic.caddy"] = listeners if proposed else None
        data[edge / "Caddyfile.local"] = mac_gateway.caddy(caddy, site).encode()
        data[private / "edge.env"] = environment(site, image)
        data[retained_proxy.TOKEN] = json.dumps(
            {**record, "profile": site.fingerprint()}
        ).encode()
        data[edge / "deployment.json"] = profile
        data[pilot.ROOT / "deployment.json"] = profile
        return {str(path.relative_to(home)): raw for path, raw in data.items()}

    return material(before), material(after)


def manifest(request, original, proposed):
    def hashes(values):
        return {
            name: digest(data) if data is not None else None
            for name, data in values.items()
        }

    return json.dumps(
        {
            "review": request["review"],
            "revision": request["revision"],
            "plan": request["plan"],
            "proxy": request["proxy"],
            "before": hashes(original),
            "after": hashes(proposed),
        },
        sort_keys=True,
    ).encode()
