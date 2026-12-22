#!/usr/bin/env python3
"""Print importable site blocks for an existing private platform Caddy."""

import argparse
from pathlib import Path

if __package__:
    from . import deployment
else:
    import deployment


def render(site, gateway):
    """Terminate at platform Caddy, then verify TLS again at the workspace edge."""
    listener = deployment.private_address(site.platform_ip)
    gateway = deployment.gateway_address(gateway, site.platform_ip)
    if site.assignment != "https" or site.application:
        raise ValueError("Choose two separate private addresses and an HTTPS site")
    # Exact static authorities matter for OAuth callbacks, cookies, Origin
    # validation and the NetBird proxy. Never reuse a caller-provided Host.
    blocks = []
    for host in site.plan()["dns"]:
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
        blocks.append(f"""({snippet}) {{
    {upstream}
}}

https://{authority} {{
    bind {listener}{body}
}}
""")
    return "\n".join(blocks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--gateway", required=True, help="workspace edge VPN address")
    args = parser.parse_args()
    print(render(deployment.load(args.profile), args.gateway), end="")


if __name__ == "__main__":
    main()
