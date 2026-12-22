"""Test both private Caddy paths on the operator VM from Mac Unix sockets."""

import contextlib
import json
import os
import re
import select
import sys
from pathlib import Path

import lab_gateway as edge
import lab_proxy as trial

import pilot

require = trial.require


@contextlib.contextmanager
def browser(root, cfg, record, original, label):
    edge.prepare(root, cfg, record, filename="workspace.Caddyfile")
    (root / "controller.crt").write_bytes(original)
    spec = json.loads(trial.tls.compose("config", "--format", "json"))
    image = spec["services"]["edge"]["image"]
    require(re.fullmatch(r"caddy@sha256:[a-f0-9]{64}", image))
    endpoints = (edge.INNER, edge.OUTER)
    with contextlib.ExitStack() as stack:
        for address in endpoints:
            stack.enter_context(edge.listener(root, cfg, label, image, address))

        def ready(phase, pin):
            require(phase == "original" and pin == original)
            certs = [
                (root / address / "server.crt").read_text() for address in endpoints
            ]
            with os.fdopen(3, "w") as channel:
                print("READY " + json.dumps(certs), file=channel, flush=True)
            require(
                select.select([sys.stdin], [], [], 75)[0]
                and sys.stdin.readline(12) == "checked\n"
            )

        yield ready


def main():
    cfg = pilot.profile()
    project = os.environ["COMPOSE_PROJECT_NAME"]
    require(
        os.getuid() == 1000
        and cfg.zone == "example.invalid"
        and cfg.controller_transport == "lima"
        and cfg.ssh_user == os.environ["USER"]
        and not cfg.platform_ip
        and not cfg.additional_desktops
        and Path.cwd() == pilot.ROOT
        and pilot.ROOT.parent == Path.home()
        and pilot.ROOT.name.startswith(".dod-operator.")
        and re.fullmatch("dod-preview-[a-f0-9]{20}", project)
        and pilot.configured_origin() == pilot.local_origin()
    )
    spec = json.loads(trial.tls.compose("config", "--format", "json"))
    require(
        spec["name"] == project
        and spec["networks"]["default"]["name"] == project + "_default"
    )
    trial.peers.NETWORK = project + "_default"
    trial.registered(browser, rotate=False)


if __name__ == "__main__":
    main()
