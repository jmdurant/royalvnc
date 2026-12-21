"""Exercise the isolated observer through its real stdin/stdout protocol."""

import json
import os
import subprocess
import time
from pathlib import Path

lab = Path(os.environ["LAB"])
if (
    not __debug__
    or not (lab / "isolated-lab").is_file()
    or lab != Path.cwd()
    or not (lab / "mysql.sock").is_socket()
):
    raise RuntimeError("Run via run-lab")
observer = Path(
    "openemr/interface/modules/custom_modules/oe-module-workspace-sso/bin/observe.php"
)
source = observer.read_text()
original = "$claims = (new Client(['client_id' => $audience]))"
assert source.count(original) == 1
observer.write_text(
    source.replace(
        original,
        """$google = new Client(['client_id' => $audience]);
        $google->setHttpClient(require dirname(__DIR__, 6) . '/transport.php');
        $claims = $google""",
    )
)
client_id = "123456789-observe.apps.googleusercontent.com"
email = "pilot@example.invalid"


def observe(**changes):
    with subprocess.Popen(
        [
            "php",
            "-d",
            f"pdo_mysql.default_socket={lab}/mysql.sock",
            "-d",
            f"mysqli.default_socket={lab}/mysql.sock",
            "-d",
            f"session.save_path={lab}",
            str(observer),
            client_id,
            email,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, "OPENEMR_WORKSPACE_SSO": "observe"},
        text=True,
        stderr=subprocess.DEVNULL,
    ) as proc:
        params = json.loads(proc.stdout.readline())
        assert (
            params["response_mode"] == "form_post"
            and params["response_type"] == "id_token"
        )
        assert params["scope"] == "openid email" and params["login_hint"] == email
        assert set(json.loads(params["claims"])["id_token"]) == {"amr", "auth_time"}
        now = int(time.time())
        claims = {
            "email": email,
            "email_verified": True,
            "aud": client_id,
            "iss": "https://accounts.google.com",
            "iat": now,
            "exp": now + 180,
            "hd": "example.invalid",
            "sub": "1234",
            "nonce": params["nonce"],
            "amr": ["pwd", "mfa"],
            "auth_time": now - 20,
            **changes,
        }
        signed = subprocess.check_output(
            [
                "php",
                "-r",
                r"""require 'openemr/vendor/autoload.php';
            echo Firebase\JWT\JWT::encode(json_decode(stream_get_contents(STDIN), true),
                file_get_contents('issuer.pem'), 'RS256', 'lab');""",
            ],
            input=json.dumps(claims),
            text=True,
        )
        out, _ = proc.communicate(
            json.dumps({"state": params["state"], "id_token": signed}) + "\n",
            timeout=15,
        )
        assert signed not in out and email not in out
        if proc.returncode:
            assert out == ""
            return None
        return json.loads(out)


assert observe() == {
    "verified": True,
    "amr_present": True,
    "auth_time_present": True,
    "observation": "observed recent MFA",
}
assert observe(auth_time=int(time.time()) - 301)["observation"] == "stale evidence"
assert observe(amr=["pwd"])["observation"] == "no MFA confirmation"
assert observe(email="other@example.invalid") is None
assert observe(nonce="bad") is None
assert observe(aud="other") is None
print("PASS isolated observer signature, timing, wrong user, nonce and audience")
