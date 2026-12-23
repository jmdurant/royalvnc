"""Transfer a checked manager client and enroll a new guest using the QEMU agent."""

import gzip
import hashlib
import json
import re
import stat
import subprocess
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from pilot.guest_network import check

CLIENT = Path("/usr/local/bin/netbird")
# No information from stdin may be copied into a command argument or error.
GUARD = r"""
set -euo pipefail
trap 'printf "FAIL step %d\n" "$LINENO" >&2' ERR
umask 077
[[ $(hostname) == "$1" && $(cat /sys/class/dmi/id/product_uuid) == "$2" ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
[[ ! -e /etc/dod-kiosk/asset && ! -e /etc/dod-revoked && ! -e /etc/netbird/config.json ]]
[[ ! -L /root/nb && ! -L /root/nb/guests.json ]]
"""


def guest(member, identity, script, *args, data=b"", reconnect=False):
    if reconnect:
        guard = (
            GUARD
            + r"""
[[ -d /root/nb && $(stat -c %u:%a /root/nb) == 0:700 ]]
[[ -f /root/nb/guests.json && $(stat -c %u:%a:%h /root/nb/guests.json) == 0:600:1 ]]
[[ ! -L /root/nb/ca.crt && -f /root/nb/ca.crt && $(stat -c %u:%a:%h /root/nb/ca.crt) == 0:600:1 ]]
"""
        )
    else:
        guard = GUARD + "[[ ! -e /root/nb/guests.json ]]\n"
    guard += r"""
! systemctl is-active --quiet dod-kiosk || exit 1
! systemctl is-active --quiet dod-launch || exit 1
"""

    return execute(member, identity, guard + script, *args, data=data)


def execute(member, identity, script, *args, data=b""):
    """Run a guarded QGA operation without exposing private input in arguments."""
    check(len(data) <= 1024**2, "Guest payload too large")
    result = subprocess.run(
        [
            "qm",
            "guest",
            "exec",
            str(member.vmid),
            "--pass-stdin",
            "1",
            "--timeout",
            "65",
            "--",
            "/bin/bash",
            "-ec",
            script,
            "enroll",
            member.guest,
            identity,
            *args,
        ],
        input=data,
        capture_output=True,
        timeout=80,
        check=True,
    )
    message = json.loads(result.stdout)
    diagnostic = re.search(
        r"(?:Install failed at |Check failed at |FAIL step |Credentialing check at )(\d+)",
        message.get("err-data", ""),
    )
    check(
        message.get("exited") == 1
        and message.get("exitcode") == 0
        and not message.get("out-truncated")
        and not message.get("err-truncated"),
        "Guest enrollment step failed at line "
        + (diagnostic[1] if diagnostic else "unknown")
        + " (exit "
        + str(message.get("exitcode"))
        + ")",
    )
    return message.get("out-data", "").strip()


def client():
    info = CLIENT.lstat()
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == 0
        and not info.st_mode & 0o022
        and info.st_nlink == 1
        and 0 < info.st_size <= 96 * 2**20,
        "Invalid manager NetBird client",
    )
    return CLIENT.read_bytes()


def prepare(member, identity, cert, binary, *, retain):
    verify = hashlib.sha256(binary).hexdigest()
    first = guest(
        member,
        identity,
        r"""
[[ $(findmnt -no FSTYPE -T /run) == tmpfs && ! -e /sys/class/net/wt0 ]]
[[ ! -e /run/dod-enroll && ! -L /run/dod-enroll ]]
if [[ $5 == retain ]]; then
  [[ ! -e /root/nb && ! -L /root/nb ]]
fi
mkdir -m700 /run/dod-enroll
cd /run/dod-enroll
cat >ca.crt
timeout 8 openssl s_client -connect "127.0.0.1:$3" -servername localhost -verify_hostname localhost -CAfile ca.crt -verify_return_error -brief </dev/null 2>&1 | grep 'Verification: OK' >/dev/null
if [[ -e /usr/local/bin/netbird || -L /usr/local/bin/netbird ]]; then
  [[ ! -L /usr/local/bin/netbird && $(stat -c %u:%a /usr/local/bin/netbird) == 0:755 ]]
  echo "$4  /usr/local/bin/netbird" | sha256sum --check --status
  echo installed
else
  echo copy
fi
""",
        str(member.controller_port),
        verify,
        "retain" if retain else "lab",
        data=cert,
    )
    check(first in ("installed", "copy"), "Unrecognized guest client")
    if first == "copy":
        body = gzip.compress(binary, compresslevel=1, mtime=0)
        # qm limits the input of one guest exec to 1 MiB.
        for offset in range(0, len(body), 1024**2):
            guest(
                member,
                identity,
                "cat >>/run/dod-enroll/client.gz",
                data=body[offset : offset + 1024**2],
            )
        guest(
            member,
            identity,
            r"""
cd /run/dod-enroll
gzip -dc client.gz >netbird
echo "$3  netbird" | sha256sum --check --status
# /run is a noexec tmpfs. Only configuration and keys belong there.
[[ ! -e /usr/local/bin/netbird && ! -L /usr/local/bin/netbird ]]
install -m755 netbird /usr/local/bin/netbird
echo "$3  /usr/local/bin/netbird" | sha256sum --check --status
rm client.gz netbird
""",
            verify,
        )
    guest(
        member,
        identity,
        '[[ $(/usr/local/bin/netbird version) == "$3" ]]',
        subprocess.check_output([str(CLIENT), "version"], text=True).strip(),
    )
    return first


START = r"""
cd /run/dod-enroll
base=$PWD
client=/usr/local/bin/netbird
if [[ $5 == reconnect ]]; then
    base=/root/nb
elif [[ $5 == retain ]]; then
    mkdir -m700 /root/nb
    install -m600 ca.crt /root/nb/ca.crt
    base=/root/nb
fi
args=()
if [[ $5 != resume && $5 != reconnect ]]; then
    trap 'rm -f "$PWD/once"' EXIT
    cat >once
    [[ $(stat -c %a once) == 600 ]]
    args=(--setup-key-file="$PWD/once")
else
    [[ ! -e once && -s "$base/guests.json" ]]
fi
systemd-run --quiet --collect --unit=dod-enroll-peer --property=UMask=0077 \
    --property=StandardOutput=null --property=StandardError=null \
    --setenv="SSL_CERT_FILE=$base/ca.crt" --setenv="NB_STATE_DIR=$base/state-guests" \
    "$client" up -F -c "$base/guests.json" --log-level=warn --log-file=console \
    --management-url="https://localhost:$3" --disable-dns --disable-server-routes \
    --disable-client-routes --disable-ipv6 --allow-server-ssh=false --allow-server-vnc=false \
    --allow-remote-jobs=false --hostname="$4" "${args[@]}"
for i in {1..45}; do
    systemctl is-active --quiet dod-enroll-peer || exit 2
    if [[ -s "$base/guests.json" && -e /sys/class/net/wt0 ]]; then
        [[ $(stat -c %u:%a "$base/guests.json") == 0:600 ]]
        ip -4 -o addr show dev wt0 | awk '{split($4,octets,"/");print octets[1]}'
        exit 0
    fi
    sleep 1
done
exit 3
"""


def start(member, identity, key, *, retain=False):
    resume = key is None
    check(
        (resume and not retain)
        or (isinstance(key, str) and re.fullmatch(r"[a-zA-Z0-9-]{24,100}", key)),
        "Invalid one-time key",
    )
    mode = "resume" if resume else ("retain" if retain else "lab")
    address = guest(
        member,
        identity,
        START,
        str(member.controller_port),
        member.peer_prefix + "-guests",
        mode,
        data=b"" if resume else key.encode(),
    )
    check(
        IPv4Address(address) in IPv4Network("100.64.0.0/10"), "Unexpected guest address"
    )
    return address


def reconnect(member, identity, certificate, client):
    """Reconnect the retained guest. Never write, issue or import a setup key."""
    check(re.fullmatch("[a-f0-9]{64}", client), "Check client pin")
    guest(
        member,
        identity,
        r"""
[[ $(findmnt -no FSTYPE -T /run) == tmpfs && ! -e /sys/class/net/wt0 ]]
[[ ! -e /run/dod-enroll && ! -L /run/dod-enroll ]]
[[ -f /usr/local/bin/netbird && ! -L /usr/local/bin/netbird && $(stat -c %u:%a /usr/local/bin/netbird) == 0:755 ]]
echo "$3  /usr/local/bin/netbird" | sha256sum --check --status
cmp -s /root/nb/ca.crt -
mkdir -m700 /run/dod-enroll
""",
        client,
        data=certificate,
        reconnect=True,
    )
    address = guest(
        member,
        identity,
        START,
        str(member.controller_port),
        member.peer_prefix + "-guests",
        "reconnect",
        reconnect=True,
    )
    check(
        IPv4Address(address) in IPv4Network("100.64.0.0/10"), "Unexpected guest address"
    )
    return address


def stop(member, identity):
    guest(
        member,
        identity,
        r"""
[[ ! -e /run/dod-enroll/once && ! -e /root/nb/guests.json ]]
systemctl stop dod-enroll-peer
for i in {1..20}; do
    if [[ ! -e /sys/class/net/wt0 ]] && ! systemctl is-active --quiet dod-enroll-peer; then exit 0; fi
    sleep 0.5
done
exit 1
""",
    )
