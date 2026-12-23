"""Run one employee's code exchange on the private NetBird controller."""

import base64
import hashlib
import re
from urllib.parse import urlsplit

if __package__:
    from netbird import enrollment_login as login
    from netbird import pilot, proxy_source
else:
    import enrollment_login as login
    import proxy_source

    import pilot

require = login.require
CLIENT = "netbird-cli"
KEYS = "/oauth2/keys"


def callback(uri):
    target = urlsplit(uri)
    require(
        target.port is not None
        and 1024 <= target.port <= 65535
        and uri == f"http://localhost:{target.port}/"
    )
    return target.port


def digest(value):
    return (
        base64.urlsafe_b64encode(hashlib.sha256(value.encode("ascii")).digest()[:16])
        .decode()
        .rstrip("=")
    )


def validate(tokens, keys, expected, code, nonce):
    # Both tokens stay on the controller. Only a verified, matching employee's
    # access token can reach the endpoint which adds new NetBird users.
    import jwt

    require(
        tokens["token_type"].lower() == "bearer"
        and "refresh_token" not in tokens
        and type(tokens["expires_in"]) is int
        and 0 < tokens["expires_in"] <= 86400
    )
    access = tokens["access_token"]
    identity = tokens["id_token"]
    require(access != identity)
    for token in (identity, access):
        require(isinstance(token, str) and 32 <= len(token) <= 16384)
        header = jwt.get_unverified_header(token)
        require(header["alg"] == "RS256" and header["kid"] and not header.get("crit"))
        (key,) = [k for k in keys if k["kid"] == header["kid"]]
        require(key["alg"] == "RS256" and key["use"] == "sig" and key["kty"] == "RSA")
        claims = jwt.decode(
            token,
            jwt.PyJWK.from_dict(key, algorithm="RS256").key,
            algorithms=["RS256"],
            issuer=expected["issuer"],
            audience=CLIENT,
            options={"require": ["iss", "aud", "sub", "iat", "exp", "nonce"]},
        )
        uid = proxy_source.google_subject(claims["sub"], expected["connector"])
        require(
            claims["iss"] == expected["issuer"]
            and claims["aud"] in (CLIENT, [CLIENT])
            and claims.get("azp", CLIENT) == CLIENT
            and claims["nonce"] == nonce
            and claims["email_verified"] is True
            and hashlib.sha256(claims["email"].encode()).hexdigest()
            == expected["email"]
            and uid
            and hashlib.sha256(uid.encode()).hexdigest() == expected["subject"]
        )
        if token == identity:
            require(
                claims["at_hash"] == digest(access) and claims["c_hash"] == digest(code)
            )
    return access


def exchange(request, expected, data):
    require(
        set(data) == {"code", "verifier", "nonce"}
        and re.fullmatch("[A-Za-z0-9_-]{16,512}", data["code"])
        and re.fullmatch("[A-Za-z0-9_-]{86}", data["verifier"])
        and re.fullmatch("[A-Za-z0-9_-]{43}", data["nonce"])
    )
    status, location, body = request(
        login.TOKEN,
        "POST",
        {
            "client_id": CLIENT,
            "grant_type": "authorization_code",
            "redirect_uri": expected["redirect"],
            "code": data["code"],
            "code_verifier": data["verifier"],
        },
    )
    require(status == 200 and not location)
    keys = fetch(request, KEYS)["keys"]
    token = validate(login.parse(body), keys, expected, data["code"], data["nonce"])
    # The approval gate can return a denial on the very request that adds
    # a pending user. The independent store reader confirms the final state.
    status, location, _ = request(login.SELF, session=token)
    require(not location and status in (200, 401, 403))


def fetch(request, path):
    status, location, raw = request(path)
    require(status == 200 and not location)
    return login.parse(raw)


def check_available(users, address):
    """Only the controller API returns readable addresses. SQLite stores ciphertext."""
    require(isinstance(users, list) and users and re.fullmatch("[a-f0-9]{64}", address))
    require(sum(u["email"] == pilot.OWNER for u in users) == 1)
    for user in users:
        email = user["email"]
        require(
            isinstance(email, str)
            and re.fullmatch(r"[^\s@]+@[^\s@]+", email)
            and hashlib.sha256(email.casefold().encode()).hexdigest() != address
        )


def run(payload):
    import jwt

    site = pilot.profile()
    require(
        hasattr(jwt, "PyJWK")
        and site.fingerprint() == payload["site"]
        and site.assignment == "https"
        and site.zone != "example.invalid"
        and pilot.configured_origin() == site.origin("login")
        and re.fullmatch("google-[a-z0-9]{1,80}", payload["connector"])
    )
    request = login.secure_channel(pilot.ROOT, payload["pin"])
    auth = pilot.check_private(pilot.PRIVATE / "config.yaml")["server"]["auth"]
    (redirect,) = auth["cliRedirectURIs"]
    callback(redirect)
    issuer = auth["issuer"]
    config = fetch(request, login.DISCOVERY)
    require(
        config["issuer"] == issuer
        and config["authorization_endpoint"] == issuer + "/auth"
        and config["token_endpoint"] == issuer + "/token"
        and config["jwks_uri"] == issuer + "/keys"
        and "S256" in config["code_challenge_methods_supported"]
        and "RS256" in config["id_token_signing_alg_values_supported"]
    )
    web = pilot.google_request(pilot.check_private(pilot.PRIVATE / "google-web.json"))
    # Read only on the pinned operator channel. Close the review session
    # before exchanging the employee's code or touching the self endpoint.
    with login.session(site, payload["pin"], review_only=True):
        pilot.settings()
        check_available(pilot.api("/api/users"), payload["address"])
    expected = {
        "issuer": issuer,
        "redirect": redirect,
        "google": web["client_id"],
        "connector": payload["connector"],
        "email": payload["email"],
        "subject": payload["subject"],
    }
    if "exchange" not in payload:
        require(fetch(request, KEYS)["keys"])
        return expected
    require(payload["expected"] == expected)
    exchange(request, expected, payload["exchange"])
    return {"attempted": True}
