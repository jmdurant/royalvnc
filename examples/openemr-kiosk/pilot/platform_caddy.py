#!/usr/bin/env python3
"""Print importable site blocks for an existing private platform Caddy."""

import argparse
import re
from pathlib import Path

if __package__:
    from . import deployment
else:
    import deployment


def render(site, gateway, *, google_connector=None):
    """Terminate at platform Caddy, then verify TLS again at the workspace edge."""
    listener = deployment.private_address(site.platform_ip)
    return _sites(site, gateway, f"bind {listener}", google_connector)


def rehearsal(site, gateway, *, google_connector=None):
    """The gateway's browser-facing files stay on the gateway, mounted read-only."""
    if site.platform_ip:
        raise ValueError("Rehearse only against a direct workspace")
    return _sites(
        site, gateway, "bind unix//probe/browser.sock", google_connector, test=True
    )


def _sites(site, gateway, binding, google_connector, *, test=False):
    gateway = deployment.gateway_address(gateway, site.platform_ip)
    if site.assignment != "https" or site.application:
        raise ValueError("Choose an HTTPS site with a clinical desktop")
    if google_connector is not None and not re.fullmatch(
        r"google-[a-z0-9]{1,80}", google_connector
    ):
        raise ValueError("Check the NetBird Google connector ID")
    # Exact static authorities matter for OAuth callbacks, cookies, Origin
    # validation and the NetBird proxy. Never reuse a caller-provided Host.
    blocks = []
    for index, host in enumerate(site.plan()["dns"]):
        authority = host if site.https_port == 443 else f"{host}:{site.https_port}"
        guard = ""
        if host == site.host("clinic"):
            guard = """
    @browser {
        method GET
        path /oauth2/default/workspace-authorize /oauth2/default/workspace-return /oauth2/default/scope-authorize-confirm
    }
    @form {
        method POST
        path /oauth2/default/workspace-confirm /oauth2/default/device/code
    }
    route {
        handle @browser {
            import upstream
        }
        handle @form {
            import upstream
        }
        handle @health {
            import upstream
        }
        respond 403
    }"""
        elif host == site.host("login"):
            guard = r"""
    @login {
        method GET HEAD
        path_regexp login ^/oauth2/(auth(/google-[a-z0-9]+)?|callback|approval|keys|\.well-known/openid-configuration|theme/[A-Za-z0-9._-]+)$|^/api/reverse-proxy/callback$
    }
    @approval {
        method POST
        path /oauth2/approval
    }
    route {
        handle @login {
            import upstream
        }
        handle @approval {
            import upstream
        }
        handle @health {
            import upstream
        }
        respond 403
    }"""
            if google_connector is not None:
                # Only the employee proxy's PKCE entry point skips the choice.
                # Let the controller validate the entire original query.
                shortcut = f"""
    @employee_login {{
        method GET
        path /oauth2/auth
        query client_id=netbird-dashboard response_type=code code_challenge_method=S256 code_challenge=* state=*
        query redirect_uri={site.origin("login")}/api/reverse-proxy/callback
    }}
    route {{
        rewrite @employee_login /oauth2/auth/{google_connector}"""
                guard = guard.replace("\n    route {", shortcut)
        upstream = f"""reverse_proxy https://{gateway}:{site.https_port} {{
            header_up Host {authority}
            header_up -Authorization
            header_up -X-NetBird-*
            header_up -X-DOD-Asset
            header_up -X-DOD-Proxy-Check
            header_up -X-DOD-Clinic
            header_up -X-DOD-Authority
            header_up -Forwarded
            transport http {{
                tls_server_name {host}
            }}
        }}"""
        snippet = "dod_proxy_" + host.replace(".", "_")
        if guard:
            guard = (
                """
    @health {
        method GET HEAD
        path /_pilot/tls
    }"""
                + guard
            )
            body = guard.replace("import upstream", "import " + snippet)
        else:
            body = "\n    import " + snippet
        listen = binding
        if test:
            listen += f"\n    tls /pins/{index}.crt /pins/{index}.key"
        blocks.append(f"""({snippet}) {{
    {upstream}
}}

https://{authority} {{
    {listen}{body}
}}
""")
    return "\n".join(blocks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--gateway", required=True, help="workspace edge VPN address")
    parser.add_argument(
        "--google-connector", help="NetBird Google connector ID for employee sign-in"
    )
    args = parser.parse_args()
    print(
        render(
            deployment.load(args.profile),
            args.gateway,
            google_connector=args.google_connector,
        ),
        end="",
    )


if __name__ == "__main__":
    main()
