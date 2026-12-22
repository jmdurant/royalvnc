"""Ask the assigned management peer directly. No browser credential is trusted here."""

import http.client
import ipaddress
import json
import re
import ssl
from pathlib import Path


def provider_identity(url, root=Path("/srv/dod-web")):
    """Read only the public registration from the staged Customizer release."""
    base = "http://127.0.0.1:8765"
    mount = url.removeprefix(base)
    if not url.startswith(base) or not re.fullmatch(r"/(?:[A-Za-z0-9_-][A-Za-z0-9._-]*/)*", mount):
        raise ValueError("Expected a local provider mount")
    folder = root / mount[1:]
    config = json.loads((folder / "assets/assets/config.json").read_bytes())
    server, client = config["OPENEMR_URL"], config["OAUTH_CLIENT_ID"]
    if (
        (folder / ".dod-handoff").read_text() != "provider-v1\n"
        or config.get("WEB_BASE_PATH") != mount
        or config.get("IS_PATIENT_APP") is not False
        or config.get("ALLOW_URL_MODIFICATION") is not False
        or config.get("ALLOW_GOOGLE_SIGNIN") is not True
        or config.get("ENABLE_FIREBASE") is not False
        or config.get("OAUTH_CLIENT_SECRET") != ""
        or not all(isinstance(v, str) and re.fullmatch(r"[!-~]{1,1024}", v) for v in (server, client))
        or not server.startswith("https://")
    ):
        raise ValueError("Invalid desktop sign-in configuration")
    return server, client


class AccessCheck:
    def __init__(self, manager, key, ca, provider=None, *, application=False):
        address = ipaddress.IPv4Address(manager)
        if address not in ipaddress.IPv4Network("100.64.0.0/10"):
            raise ValueError("Expected the management peer's VPN address")
        if not re.fullmatch("[a-f0-9]{64}", key):
            raise ValueError("Invalid desktop assignment")
        self.manager = str(address)
        self.key = key
        self.provider = provider
        if application and provider:
            raise ValueError("Application desktop cannot use the clinic")
        self.application = application
        self.context = ssl.create_default_context(cafile=str(ca))

    def claim(self, session, server, client_id):
        if self.application or (self.provider and self.provider != (server, client_id)):
            return 403, b""
        connection = http.client.HTTPSConnection(
            self.manager, 8445, context=self.context, timeout=7
        )
        try:
            connection.request("POST", "/guest-handoff", body=b"", headers={
                "X-DOD-Asset": self.key, "X-DOD-Session": session,
                "X-DOD-Server": server, "X-DOD-Client": client_id,
            })
            response = connection.getresponse()
            if response.status == 200 and response.getheader("Content-Type") == "application/json; charset=utf-8":
                data = response.read(131073)
                if 0 < len(data) <= 131072:
                    return 200, data
            return (425 if response.status == 425 else 403), b""
        except (OSError, http.client.HTTPException):
            return 403, b""
        finally:
            connection.close()

    def __call__(self):
        return self.check()

    def check(self, source=None):
        headers = {"X-DOD-Asset": self.key}
        if self.application:
            headers["X-DOD-Application"] = "1"
        if source is not None:
            if not self.provider and not self.application:
                return False
            try:
                address = ipaddress.IPv4Address(source)
            except (ValueError, TypeError):
                return False
            if address not in ipaddress.IPv4Network("100.64.0.0/10") or str(address) != source:
                return False
            headers["X-DOD-Proxy-Check"] = source
        if self.provider:
            headers["X-DOD-Server"], headers["X-DOD-Client"] = self.provider
        connection = http.client.HTTPSConnection(
            self.manager, 8445, context=self.context, timeout=2
        )
        try:
            connection.request("POST", "/guest-access", body=b"", headers=headers)
            response = connection.getresponse()
            if response.status != 204:
                return False
            if self.application and response.getheader("X-DOD-Application") != "1":
                return False
            if source is not None:
                return response.getheader("X-DOD-Proxy-Checked") == "1"
            # An older broker might ignore these headers. Require confirmation.
            return not self.provider or response.getheader("X-DOD-Signin") == "1"
        except (OSError, http.client.HTTPException):
            return False
        finally:
            connection.close()


def configured(credentials, *, provider_url=None, application=False):
    folder = Path(credentials)
    return AccessCheck(
        (folder / "manager").read_text().strip(),
        (folder / "asset").read_text().strip(),
        folder / "manager-ca.pem",
        provider_identity(provider_url) if provider_url is not None else None,
        application=application,
    )
