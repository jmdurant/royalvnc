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
