"""HTTP boundary for the guest-local provider login. Only the launcher can issue grants."""

import json
import subprocess


def handle(env, start_response, url, issue):
    origin = "http://127.0.0.1:8765"

    def reply(status, data=b""):
        start_response(
            status,
            [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(data))),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Access-Control-Allow-Origin", origin),
                ("Access-Control-Allow-Methods", "POST"),
                ("Access-Control-Allow-Headers", "X-DOD-Request, Content-Type"),
            ],
        )
        return [data]

    if (
        not url
        or env.get("REMOTE_ADDR") != "127.0.0.1"
        or env.get("HTTP_HOST") != "127.0.0.1:8766"
        or env.get("HTTP_ORIGIN") != origin
        or not url.startswith(origin + "/")
        or env["PATH_INFO"] != url[len(origin) :] + "session"
        or env.get("QUERY_STRING")
        or "HTTP_X_NETBIRD_USER" in env
    ):
        return reply("403 Forbidden")
    if env["REQUEST_METHOD"] == "OPTIONS":
        return reply("204 No Content")
    if (
        env["REQUEST_METHOD"] != "POST"
        or env.get("HTTP_X_DOD_REQUEST") != "1"
        or env.get("CONTENT_TYPE") != "application/json"
    ):
        return reply("403 Forbidden")
    try:
        size = int(env.get("CONTENT_LENGTH", 0))
        if not 0 < size <= 2048:
            return reply("403 Forbidden")
        args = json.loads(env["wsgi.input"].read(size))
        if (
            not isinstance(args, dict)
            or args.keys() != {"client_id", "server"}
            or not all(
                isinstance(v, str) and v.isascii() and v.isprintable()
                for v in args.values()
            )
        ):
            return reply("403 Forbidden")
        return issue(args, reply)
    except (OSError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError):
        pass
    return reply("403 Forbidden")
