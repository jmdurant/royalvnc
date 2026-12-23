"""Always-on NetBird target. Only a preassigned VM can be started."""

import http.client
import ipaddress
import logging
import os
import re
from html import escape
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs

from access import policy
from ec2.desktop import EC2
from maintenance.identity import asset
from proxmox.desktop import ApplicationDesktop, Proxmox

from .assignment import VPN, changing, directory, hostname
from .catalog import chooser
from .handoff import Handoff


# Never reveal which account or address the broker expected. Keep the same
# response for an unknown identity, stale proxy source or wrong hostname.
ACCESS_HELP = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Check your account · OpenEMR workspace</title>
<style>
body { margin:0; padding:1rem; min-height:100dvh; box-sizing:border-box; display:grid;
       place-items:center; background:#eef4f7; color:#123549; font:16px/1.55 system-ui }
main { background:white; border:1px solid #cedee6; width:min(100%,29rem);
       box-sizing:border-box; padding:clamp(1.4rem,6vw,2.25rem); border-radius:1rem }
strong { color:#056558 }
h1 { font-size:1.55rem; line-height:1.2 }
p { color:#435f70 }
p:last-child { font-size:.9rem; margin-bottom:0; padding-top:1rem; border-top:1px solid #dbe6eb }
</style>
<main>
  <strong>OpenEMR workspace</strong>
  <h1>Check your Google account</h1>
  <p>We couldn’t open an assigned desktop with this sign-in.</p>
  <p>Open your workspace bookmark in a new private or incognito window.
     Choose the Google account your organization assigned to this desktop.</p>
  <p>Already using that account? Contact your administrator to check your access.</p>
</main>
</html>""".encode()


class Workspace:
    def __init__(
        self,
        entry,
        proxy,
        desks,
        providers,
        holds=None,
        assignments=None,
        *,
        protected=False,
        handoff=None,
        embedded=False,
    ):
        if handoff and not protected:
            raise ValueError("Desktop sign-in requires a live directory")
        self.handoff = handoff
        self.embedded = embedded
        if embedded and (not protected or not handoff):
            raise ValueError("Embedded proxy requires a protected desktop")
        self.entry = hostname(entry, "workspace")
        if ipaddress.IPv4Address(proxy) not in VPN:
            raise ValueError("Expected the entry proxy's tunnel address")
        self.proxy = proxy
        self.desks = desks
        self.providers = providers
        self.holds = holds
        self.assignments = assignments
        self.protected = protected
        self.guests = {asset(d): d for d in desks.values()}
        self.targets = {(d.email, d.host): d for d in desks.values()}
        if len(self.targets)!=len(desks) or any(k != d.grant for k,d in desks.items()):
            raise ValueError("Ambiguous assignment")
        if any(isinstance(d, ApplicationDesktop) for d in desks.values()):
            if not embedded or any(
                asset(d) in handoff.bindings for d in desks.values()
                if isinstance(d, ApplicationDesktop)
            ):
                raise ValueError("Application desktops require isolated managed access")
        proxies = {self.proxy, *(d.proxy for d in desks.values())}
        if protected and (
            assignments is None or any(d.peer in proxies for d in desks.values())
        ):
            raise ValueError(
                "Require live assignments and separate guest and proxy addresses"
            )
        self.locks = {grant: Lock() for grant in desks}
        self.page = (
            Path(__file__).resolve().parents[1] / "launcher/launch.html"
        ).read_bytes()

    def credentialing(self, desk):
        return self.handoff and self.handoff.bindings.get(asset(desk), {}).get("clinic_access") == "credentialing"

    def refusal(self, desk, *, preparing=False):
        if changing(self.holds):
            return "503 Service Unavailable"
        if self.assignments is not None:
            try:
                current = directory(self.assignments, self.entry).get(desk.grant)
            except (OSError, ValueError, TypeError):
                return "503 Service Unavailable"
            if current != desk:
                return "403 Forbidden"
        key = asset(desk)
        # A direct guest renewal or code exchange must lose access too when
        # the controller no longer confirms this desktop's assigned user.
        if self.embedded and not policy.proxy_source(key):
            return "403 Forbidden"
        if isinstance(desk, ApplicationDesktop):
            if not desk.matches(policy.subject(key)):
                return "403 Forbidden"
        elif self.handoff:
            # The clinical account must match even before boot and on renewal.
            if not self.handoff.matches(key, policy.subject(key)):
                return "403 Forbidden"
        elif self.protected and not policy.allowed(key):
            return "403 Forbidden"
        # A drain still permits existing calls.
        if preparing and self.holds is not None and (self.holds / key).exists():
            return "409 Conflict"
        return None

    def __call__(self, env, start_response):
        entry = env.get("HTTP_HOST") == self.entry
        desk = None
        def reply(status, body=b"", extra=(), mime="text/html"):
            start_response(
                status,
                [
                    ("Content-Type", mime + "; charset=utf-8"),
                    ("Content-Length", str(len(body))),
                    ("Cache-Control", "no-store"),
                    ("Referrer-Policy", "no-referrer"),
                    ("X-Content-Type-Options", "nosniff"),
                    ("Permissions-Policy", "camera=(), microphone=()" if entry or isinstance(desk, ApplicationDesktop)
                     else "camera=(self), microphone=(self)"),
                    (
                        "Content-Security-Policy",
                        (
                            "default-src 'none'; frame-ancestors 'none'; "
                            "base-uri 'none'; connect-src 'self'; frame-src 'self'; "
                            "script-src 'unsafe-inline'; style-src 'unsafe-inline'"
                        ),
                    ),
                    *extra,
                ],
            )
            return [body]

        path = env["PATH_INFO"]
        if path in ("/guest-access", "/guest-handoff"):
            # Direct requests on the management tunnel only. No identity headers
            # or user-selected account, and no ability to wake a VM.
            desk = self.guests.get(env.get("HTTP_X_DOD_ASSET"))
            if (
                not self.protected
                or not desk
                or env["REQUEST_METHOD"] != "POST"
                or env.get("REMOTE_ADDR") != desk.peer
                or "HTTP_X_NETBIRD_USER" in env
                or "HTTP_ORIGIN" in env
            ):
                return reply("403 Forbidden")
        else:
            email = env.get("HTTP_X_NETBIRD_USER")
            if entry:
                if env["REQUEST_METHOD"] != "GET" or path != "/":
                    return reply("403 Forbidden")
                choices = []
                for candidate in self.desks.values():
                    if candidate.email != email:
                        continue
                    source = policy.proxy_source(asset(candidate)) if self.embedded else self.proxy
                    if (source and source == env.get("REMOTE_ADDR")
                            and source not in {d.peer for d in self.desks.values()}
                            and not self.refusal(candidate, preparing=True)):
                        choices.append(candidate)
                if not choices:
                    return reply("403 Forbidden", ACCESS_HELP)
                if len(choices) == 1:
                    return reply("302 Found", extra=[("Location", f"https://{choices[0].host}/workspace")])
                review = {d.host for d in choices if self.credentialing(d)}
                return reply("200 OK", chooser(choices, credentialing=review))
            desk = self.targets.get((email,env.get("HTTP_HOST")))
            expected = desk.proxy if desk else None
            if desk and self.embedded:
                expected = policy.proxy_source(asset(desk))
            if (
                not expected
                or expected in {d.peer for d in self.desks.values()}
                or env.get("REMOTE_ADDR") != expected
            ):
                if env["REQUEST_METHOD"] == "GET" and path == "/":
                    return reply("403 Forbidden", ACCESS_HELP)
                return reply("403 Forbidden")
        if denied := self.refusal(desk):
            return reply(denied)
        application = isinstance(desk, ApplicationDesktop)
        if path == "/guest-access":
            if application:
                if (env.get("HTTP_X_DOD_APPLICATION") != "1"
                        or "HTTP_X_DOD_SERVER" in env or "HTTP_X_DOD_CLIENT" in env):
                    return reply("403 Forbidden")
                extra = [("X-DOD-Application", "1")]
                if "HTTP_X_DOD_PROXY_CHECK" in env:
                    if env["HTTP_X_DOD_PROXY_CHECK"] != policy.proxy_source(asset(desk)):
                        return reply("403 Forbidden")
                    extra.append(("X-DOD-Proxy-Checked", "1"))
                return reply("204 No Content",extra=extra)
            if "HTTP_X_DOD_APPLICATION" in env:
                return reply("403 Forbidden")
            if "HTTP_X_DOD_PROXY_CHECK" in env:
                source = policy.proxy_source(asset(desk)) if self.embedded else None
                if (not source or source in {d.peer for d in self.desks.values()}
                        or env["HTTP_X_DOD_PROXY_CHECK"] != source
                        or not self.handoff.matches_provider(asset(desk), env)):
                    return reply("403 Forbidden")
                return reply("204 No Content", extra=[("X-DOD-Proxy-Checked", "1")])
            if self.handoff:
                if not self.handoff.matches_provider(asset(desk), env):
                    return reply("403 Forbidden")
                return reply("204 No Content", extra=[("X-DOD-Signin", "1")])
            if "HTTP_X_DOD_SERVER" in env or "HTTP_X_DOD_CLIENT" in env:
                return reply("403 Forbidden")
            return reply("204 No Content")
        if path in ("/signin", "/callback", "/complete", "/approved", "/bind", "/guest-handoff"):
            if not self.handoff or application:
                return reply("403 Forbidden")
            if path != "/guest-handoff":
                if entry or (path == "/callback" and env["REQUEST_METHOD"] != "GET"):
                    return reply("403 Forbidden")
                if path != "/callback" and (
                    env["REQUEST_METHOD"] != "POST" or env.get("HTTP_X_DOD_REQUEST") != "1"
                    or env.get("HTTP_ORIGIN") != "https://" + desk.host
                ):
                    return reply("403 Forbidden")
            try:
                if path == "/complete":
                    size = int(env.get("CONTENT_LENGTH", 0))
                    if (not 0 < size <= 24576 or env.get("QUERY_STRING")
                            or env.get("CONTENT_TYPE") != "application/x-www-form-urlencoded"):
                        return reply("403 Forbidden")
                    env["dod.response"] = parse_qs(
                        env["wsgi.input"].read(size).decode("ascii"),
                        strict_parsing=True, keep_blank_values=True, max_num_fields=3,
                    )
                key = asset(desk)
                if self.holds is not None and (self.holds / key).exists():
                    return reply("409 Conflict")
                uid = policy.subject(key)
                status, body, extra = self.handoff.handle(desk, uid, env)
                if (not uid or policy.subject(key) != uid
                        or changing(self.holds)
                        or (self.embedded and not policy.proxy_source(key))
                        or directory(self.assignments, self.entry).get(desk.grant) != desk
                        or (self.holds is not None and (self.holds / key).exists())):
                    return reply("403 Forbidden")
                mime = {"/guest-handoff": "application/json", "/callback": "text/html"}
                return reply(status, body, extra, mime.get(path, "text/plain"))
            except (ValueError, TypeError, KeyError, AttributeError, OSError, http.client.HTTPException):
                if path == "/callback":
                    return reply("403 Forbidden", b"Workspace sign-in was not completed. Reopen your workspace.")
                return reply("403 Forbidden")
        if env["REQUEST_METHOD"] == "GET" and path == "/":
            if application:
                name=escape(desk.application).encode()
                if b"dataset.application" not in self.page:
                    return reply("503 Service Unavailable")
                page = re.sub(rb"OpenEMR (?:workspace|lab)", lambda _: name, self.page)
                return reply("200 OK", page.replace(
                    b'<html lang="en">', b'<html lang="en" data-application="' + name + b'">'
                ))
            if self.credentialing(desk):
                # This is still an authenticated OpenEMR handoff.
                if b"dataset.clinicAccess" not in self.page:
                    return reply("503 Service Unavailable")
                page = re.sub(rb"OpenEMR (?:workspace|lab)", b"Credentialing", self.page)
                return reply("200 OK", page.replace(
                    b'<html lang="en">', b'<html lang="en" data-clinic-access="credentialing">'
                ))
            return reply("200 OK", self.page)
        if (
            entry
            or env["REQUEST_METHOD"] != "POST"
            or env.get("HTTP_X_DOD_REQUEST") != "1"
            or env.get("HTTP_ORIGIN") != "https://" + desk.host
        ):
            return reply("403 Forbidden")
        if path == "/access":
            return reply("204 No Content")
        if path not in ("/wake", "/ready"):
            return reply("404 Not Found")
        try:
            # A queued request can outlive the decision that admitted it.
            with self.locks[desk.grant]:
                if denied := self.refusal(desk, preparing=True):
                    return reply(denied)
                provider = self.providers[desk.provider]
                if (path == "/wake" and desk.provider == "proxmox"
                        and provider.api.host == "localhost"):
                    from proxmox.prewarm import employee_start

                    status, ready = employee_start(
                        provider, self.desks, desk,
                        lambda: self.refusal(desk, preparing=True),
                    )
                    if status:
                        headers = [("Retry-After", "15")] if status.startswith("429 ") else ()
                        return reply(status, extra=headers)
                else:
                    ready = provider.ready(desk, path == "/wake")
                if denied := self.refusal(desk, preparing=True):
                    return reply(denied)
            if ready:
                return reply("204 No Content")
            return reply("202 Accepted", extra=[("Retry-After", "3")])
        except (
            RuntimeError,
            ValueError,
            TypeError,
            KeyError,
            OSError,
            http.client.HTTPException,
        ) as error:
            logging.getLogger(__name__).error(
                "Could not prepare assigned %s desktop (%s)",
                desk.provider,
                type(error).__name__,
            )
            return reply("503 Service Unavailable")


def create():
    entry = os.environ["DOD_ENTRY_HOST"]
    desks = directory(Path(os.environ["DOD_ASSIGNMENTS"]), entry)
    providers = {}
    kinds = {desk.provider for desk in desks.values()}
    if "proxmox" in kinds:
        providers["proxmox"] = Proxmox.configured()
    if "ec2" in kinds:
        providers["ec2"] = EC2.configured(desks.values())
    mode = os.environ.get("DOD_ACCESS", "lab")
    if mode not in ("lab", "directory"):
        raise ValueError("Unknown desktop access policy")
    app = Workspace(
        entry,
        os.environ["DOD_ENTRY_PROXY"],
        desks,
        providers,
        Path(os.environ["DOD_ASSIGNMENTS"]).parent / "maintenance",
        Path(os.environ["DOD_ASSIGNMENTS"]),
        protected=mode == "directory",
        embedded=os.environ.get("DOD_EMBEDDED_PROXY") == "1",
        handoff=Handoff.configured(os.environ["CREDENTIALS_DIRECTORY"])
        if os.environ.get("DOD_HANDOFF") == "1" else None,
    )
    # The private receipt disappears when systemd stops this invocation.
    if os.environ.get("RUNTIME_DIRECTORY") and os.environ.get("INVOCATION_ID"):
        receipt = Path(os.environ["RUNTIME_DIRECTORY"]) / "loaded"
        tmp = receipt.with_suffix(".tmp")
        tmp.write_text(
            "\n".join(
                [os.environ["INVOCATION_ID"], *sorted(map(asset, desks.values()))]
            )
        )
        tmp.replace(receipt)
    return app
