"""Resource checks for employee starts and preassigned Proxmox warm-up."""

import fcntl
import hashlib
import http.client
import json
import os
import re
import stat
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

from access import policy
from broker.assignment import changing, directory
from maintenance.identity import asset
from proxmox.desktop import Proxmox, clone_uuid

CONFIG = Path("/etc/dod-workspace")
RECEIPT = Path("/run/dod-workspace/loaded")
MAX_DESKS = 8
MIB = 1024**2


def require(ok):
    if not ok:
        raise ValueError("Cannot verify the scheduled assignment")


def binding(desk, subject):
    require(isinstance(subject, str) and re.fullmatch("[0-9]{1,40}", subject))
    return hashlib.sha256(f"{asset(desk)}:{subject}".encode("ascii")).hexdigest()


def select(desks, rows):
    """Pin every target to the reviewed employee, guest and route together."""
    indexed = {asset(d): d for d in desks.values() if d.provider == "proxmox"}
    require(1 <= len(rows) <= MAX_DESKS)
    result = {}
    for row in rows:
        require(re.fullmatch("[0-9a-f]{64} [0-9a-f]{64}", row))
        key, expected = row.split()
        require(key in indexed and indexed[key] not in result)
        result[indexed[key]] = expected
    return result


def rows(desks, assignments, handoff):
    """Render pinned selections. Actual wake always rechecks live eligibility."""
    lines = []
    for desk in assignments:
        key = asset(desk)
        subject = handoff["bindings"][key]["google_id"]
        lines.append(f"{key} {binding(desk, subject)}")
    select(desks, lines)
    return "\n".join(lines) + "\n"


def review(desks, assignments, handoff):
    """Run during provisioning. Store fingerprints only, never OAuth secrets."""
    assignments = tuple(assignments)
    for desk in assignments:
        key = asset(desk)
        require(policy.subject(key) == handoff["bindings"][key]["google_id"])
    return rows(desks, assignments, handoff)


def broker_receipt(desks):
    unit = "dod-workspace.service"
    invocation = subprocess.check_output(
        ["systemctl", "show", "-p", "InvocationID", "--value", unit],
        text=True,
        timeout=5,
    ).strip()
    require(re.fullmatch("[0-9a-f]{32}", invocation))
    require(
        RECEIPT.read_text().splitlines()
        == [invocation, *sorted(map(asset, desks.values()))]
    )
    subprocess.run(["systemctl", "is-active", "--quiet", unit], check=True, timeout=5)
    return invocation


def eligible(desk, expected, embedded):
    key = asset(desk)
    # Fail closed even on an inaccessible hold directory or a dangling marker.
    holds = CONFIG / "maintenance"
    if changing(holds) or any(p.name == key for p in holds.iterdir()):
        return False
    if embedded and not policy.proxy_source(key):
        return False
    subject = policy.subject(key)
    return bool(subject) and binding(desk, subject) == expected


def limits():
    """Optional local operator policy. A broken policy cannot grant capacity."""
    path = CONFIG / "prewarm-limits.json"
    defaults = {"max_running": MAX_DESKS, "reserve_mib": 1024, "overhead_mib": 128}
    try:
        info = path.lstat()
    except FileNotFoundError:
        return defaults
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == 0
        and info.st_nlink == 1
        and not info.st_mode & 0o022
        and 0 < info.st_size <= 4096
    )

    def unique(pairs):
        require(len(dict(pairs)) == len(pairs))
        return dict(pairs)

    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    require(
        isinstance(data, dict)
        and data.keys() == defaults.keys()
        and all(type(v) is int and 0 < v <= 2**31 for v in data.values())
        and data["max_running"] <= MAX_DESKS
    )
    return data


def resources():
    raw = Path("/proc/meminfo").read_text()
    (available,) = re.findall(r"^MemAvailable:[ \t]+([0-9]+) kB$", raw, re.MULTILINE)
    cpus = len(os.sched_getaffinity(0))
    require(cpus > 0)
    return int(available) // 1024, cpus


def capacity(states, priority, policy_limits, available, cpus):
    """Budget a local node, including running assignments outside the wake list."""
    running = set()
    costs = {}
    free = available - policy_limits["reserve_mib"]
    for desk, state in states.items():
        memory, used, cores = (state[k] for k in ("maxmem", "mem", "cpus"))
        require(
            state["status"] in ("stopped", "running")
            and type(cores) is int
            and cores > 0
            and type(memory) is int
            and memory > 0
            and type(used) is int
            and used >= 0
        )
        size = (memory + MIB - 1) // MIB + policy_limits["overhead_mib"]
        costs[desk] = size, cores
        if state["status"] == "running":
            running.add(desk)
            cpus -= cores
            # The host already accounts for resident pages. Keep room for
            # any unallocated part of each guest, especially during boot.
            free -= size - min(used, memory) // MIB

    starts, deferred = set(), set()
    for desk in priority:
        if desk in running:
            continue
        size, cores = costs[desk]
        if (
            len(running) + len(starts) >= policy_limits["max_running"]
            or free < size
            or cpus < cores
        ):
            deferred.add(desk)
            continue
        starts.add(desk)
        free -= size
        cpus -= cores
    return (
        starts,
        deferred,
        {
            "available_mib": available,
            "reserve_mib": policy_limits["reserve_mib"],
            "max_running": policy_limits["max_running"],
            "startable": len(starts),
            "deferred": len(deferred),
        },
    )


@contextmanager
def start_lock():
    """Serialize capacity and submission across broker threads and warm-up jobs."""
    fd = os.open(RECEIPT.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def local_plan(provider, desks, priority, starting=(), *, employee=False):
    require(provider.api.host == "localhost")
    states = {}
    for desk in desks.values():
        if desk.provider != "proxmox":
            continue
        require(desk.node == os.uname().nodename)
        state = provider.api.request("GET", desk.path + "/status/current")
        # A successful start submission can precede the first running sample.
        # Keep its full budget until this batch exits, even if boot failed.
        if desk in starting and state["status"] == "stopped":
            state = {**state, "status": "running", "mem": 0}
        states[desk] = state
    rule = limits()
    if employee:
        # The operator's scheduled pool size is not an employee session cap.
        rule = {**rule, "max_running": len(states)}
    return capacity(states, priority, rule, *resources())


def employee_start(provider, desks, desk, refusal):
    """Return an HTTP refusal or the result of an authorized local wake."""
    # Observe existing desktops without waiting behind an unrelated start.
    state = provider.api.request("GET", desk.path + "/status/current")
    if state["status"] == "running" or desk.vmid in provider.starts:
        return None, provider.ready(desk, False)
    require(state["status"] == "stopped")
    with start_lock() as acquired:
        if not acquired:
            return "429 Too Many Requests", False
        # One broker worker owns the PVE task map. Include requests whose
        # browser disconnected before its first readiness poll.
        # Never poll or clear a different employee's task under this lock.
        # Even an unknown task outcome reserves that guest's full allocation.
        tasks = set(provider.starts.copy())
        pending = {
            d for d in desks.values() if d.provider == "proxmox" and d.vmid in tasks
        }
        starts, delayed, _ = local_plan(provider, desks, [desk], pending, employee=True)
        if denied := refusal():
            return denied, False
        if desk in delayed:
            return "429 Too Many Requests", False
        ready = provider.ready(desk, desk in starts)
        if task := provider.starts.get(desk.vmid):
            # A warm-up worker cannot see the broker's in-memory task map.
            # Keep the common lock through PVE's start job, not guest boot.
            try:
                wait_for_start(provider, desk, task)
            except TimeoutError:
                # Continue observing the same job through /ready. Never
                # submit a second start when its result is still unknown.
                return None, False
            del provider.starts[desk.vmid]
        return None, ready


def wait_for_start(provider, desk, task):
    deadline = time.monotonic() + 20
    while not provider.completed(desk, task):
        if time.monotonic() >= deadline:
            raise TimeoutError("PVE start still pending")
        time.sleep(0.25)
    state = provider.api.request("GET", desk.path + "/status/current")
    require(state["status"] == "running")


def warm(provider, desks, rows, *, embedded, apply, timeout=150):
    """Check the complete plan first. Start once per clone, observe thereafter."""
    targets = select(desks, rows)
    invocation = broker_receipt(desks)

    def verify():
        require((CONFIG / "prewarm.list").read_text().splitlines() == rows)
        require(directory(CONFIG / "assignments", None) == desks)
        require(broker_receipt(desks) == invocation)

    for desk in targets:
        require(clone_uuid(provider.api, desk.node, desk.vmid) == desk.uuid)
    result = _dispatch(
        provider,
        desks,
        targets,
        verify,
        embedded=embedded,
        apply=apply,
        timeout=timeout,
        coordinate=True,
    )
    result["tunnel_ready"] = result.pop("ready")
    return result


def _dispatch(
    provider, desks, targets, verify, *, embedded, apply, timeout, coordinate=False
):
    """Budget and observe a pinned batch. Only warm() binds the live broker."""
    verify()
    approved = [
        desk for desk, expected in targets.items() if eligible(desk, expected, embedded)
    ]
    # Only the node itself can use /proc and CPU affinity to size a pool.
    # A remote broker keeps its existing reviewed-list behavior.
    local = provider.api.host == "localhost"
    if local:
        starts, deferred, budget = local_plan(provider, desks, approved)
    else:
        # Never silently bypass an explicitly configured local policy.
        require(not any(p.name == "prewarm-limits.json" for p in CONFIG.iterdir()))
        starts, deferred, budget = set(approved), set(), {}
    pending = set(approved) - deferred
    attempted = set()
    ready = set()
    blocked = len(targets) - len(approved)
    planned = 0
    started = time.monotonic()
    while pending:
        verify()
        for desk, expected in targets.items():
            if desk not in pending:
                continue
            # If a desktop was already up, never restart it after a shutdown.
            wake = desk in starts and desk not in attempted
            submit = coordinate and local and apply and wake
            with start_lock() if submit else nullcontext(True) as acquired:
                require(acquired)
                if wake:
                    if apply and local:
                        # The initial plan reserves the whole batch. Never expand
                        # it, even if the node frees memory between starts.
                        fresh, delayed, _ = local_plan(
                            provider, desks, [desk], attempted
                        )
                        if desk in delayed:
                            pending.remove(desk)
                            deferred.add(desk)
                            continue
                        wake = desk in fresh
                    verify()
                if not eligible(desk, expected, embedded):
                    pending.remove(desk)
                    blocked += 1
                    continue
                if not apply:
                    planned += 1
                    pending.remove(desk)
                    continue
                # A scheduled start must never become a restart loop.
                attempted.add(desk)
                connected = provider.ready(desk, wake)
                if submit and (task := provider.starts.get(desk.vmid)):
                    wait_for_start(provider, desk, task)
                    del provider.starts[desk.vmid]
            if connected:
                pending.remove(desk)
                if eligible(desk, expected, embedded):
                    ready.add(desk)
                else:
                    blocked += 1
        if not pending or time.monotonic() - started >= timeout:
            break
        time.sleep(1)

    verify()
    # One guest can stop or lose its tunnel while another finishes booting.
    # Observe again without waking, then recheck all decisions together.
    disconnected = set()
    if len(attempted) > 1 and ready:
        for desk in targets:
            if desk in ready and (
                not eligible(desk, targets[desk], embedded)
                or not provider.ready(desk, False)
            ):
                disconnected.add(desk)
        verify()
    allowed = {desk for desk in ready if eligible(desk, targets[desk], embedded)}
    return {
        "selected": len(targets),
        "planned": planned,
        **{k: v for k, v in budget.items() if k not in ("startable", "deferred")},
        "deferred": len(deferred),
        "ready": len(allowed - disconnected),
        "blocked": blocked + len(ready - allowed),
        "pending": len(pending) + len(disconnected & allowed),
        "seconds": round(time.monotonic() - started, 2),
    }


def main():
    require(sys.argv[1:] in (["plan"], ["run"]))
    require(os.environ.get("DOD_ACCESS") == "directory")
    require(os.environ.get("DOD_HANDOFF") == "1")
    embedded = os.environ["DOD_EMBEDDED_PROXY"]
    require(embedded in ("0", "1"))
    desks = directory(CONFIG / "assignments", os.environ["DOD_ENTRY_HOST"])
    if (CONFIG / "deployment.json").exists():
        from pilot import deployment

        cfg = deployment.load(deployment.MANAGER, owner=0)
        require(embedded == "1" and cfg.assignment == "https")
        cfg.require_assignments(desks)
        require(cfg.assigned("workspace") == os.environ["DOD_ENTRY_HOST"])
        require(os.environ["DOD_PVE_HOST"] == "localhost")
    rows = (CONFIG / "prewarm.list").read_text().splitlines()
    result = warm(
        Proxmox.configured(),
        desks,
        rows,
        embedded=embedded == "1",
        apply=sys.argv[1] == "run",
    )
    print(json.dumps(result, sort_keys=True))
    return 1 if result["pending"] or result["blocked"] or result["deferred"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as error:
        # Never interpolate errors that could contain assignments or credentials.
        sys.exit(
            f"Warm-up unavailable ({type(error).__name__}). Check the broker, policy and VM identity."
        )
