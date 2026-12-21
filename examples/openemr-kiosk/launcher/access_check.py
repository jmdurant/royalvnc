"""Ask the assigned management peer directly. No browser credential is trusted here."""

import http.client
import ipaddress
import re
import ssl
from pathlib import Path


class AccessCheck:
    def __init__(self, manager, key, ca):
        address = ipaddress.IPv4Address(manager)
        if address not in ipaddress.IPv4Network("100.64.0.0/10"):
            raise ValueError("Expected the management peer's VPN address")
        if not re.fullmatch("[a-f0-9]{64}", key):
            raise ValueError("Invalid desktop assignment")
        self.manager = str(address)
        self.key = key
        self.context = ssl.create_default_context(cafile=str(ca))

    def claim(self, session, server, client_id):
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
        connection = http.client.HTTPSConnection(
            self.manager, 8445, context=self.context, timeout=2
        )
        try:
            connection.request(
                "POST", "/guest-access", body=b"", headers={"X-DOD-Asset": self.key}
            )
            return connection.getresponse().status == 204
        except (OSError, http.client.HTTPException):
            return False
        finally:
            connection.close()


def configured(credentials):
    folder = Path(credentials)
    return AccessCheck(
        (folder / "manager").read_text().strip(),
        (folder / "asset").read_text().strip(),
        folder / "manager-ca.pem",
    )
