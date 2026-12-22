# Run the workspace directly or behind platform Caddy

The same OpenEMR workspace can use its own private HTTPS gateway or sit behind an existing platform Caddy. Keep the workspace gateway in both cases. It connects the NetBird proxy, private controller and per-desktop clinic sockets. The optional platform layer handles browser traffic only. For our existing public stack, [run the private listener beside practice-stack](#run-beside-practice-stack).

To compare both paths from the Mac before changing any employee settings, [run the signed-out gateway check](LOCAL-CONTROLLER.md#check-both-browser-paths-from-the-mac) on an empty candidate.

| Profile choice | Employee browser path | Current evidence |
| --- | --- | --- |
| Existing Mac transfer, no `platform_ip` | Mac loopback → pinned SSH → workspace Caddy | [Safari MFA, search and logout](../TESTING.md#december-22-employee-workspace-on-one-mac) on the Mac only |
| Split site, omit `platform_ip` | Private network → workspace Caddy | Original Mac and Alienware deployment, now parked |
| Set `platform_ip` | Private network → platform Caddy → workspace Caddy | [Mac lab](LOCAL-CONTROLLER.md) and a [signed-out rehearsal](../TESTING.md#december-22-platform-sign-in-through-the-live-gateway) against live NetBird with trusted TLS |

For a new site, `controller_transport` selects how the Mac supervisor connects to Linux. It defaults to `tailscale`. Use `lima` for a dedicated local controller. The [retained transfer](CONTROLLER-MOVE.md) keeps the enrolled profile unchanged and uses a separate local binding. It supports only direct access on the Mac. Plan a separate private listener and DNS for remote clients before choosing the platform path. This guide covers private listeners reachable **before** NetBird sign-in. Public ingress is outside the tested design.

## Generate the platform import

Run from `examples/openemr-kiosk`. Keep the [one-Mac lab](LOCAL-CONTROLLER.md) separate. Use a new site or a drained migration with an independently restorable [deployment and credential backup](SETUP.md#preserve-the-inputs-first). Complete the [site profile](SETUP.md#configure-a-site) before issuing credentials.

- `CANDIDATE` is the absolute path to the owner-controlled candidate deployment JSON. Start with a copy. Set `assignment` to `https` and `platform_ip` to the dedicated private IPv4 address bound **on the platform**. Use an address on an employee-restricted network. An RFC 1918 address alone provides no access control.
- `GATEWAY_IP` is the separate Tailscale IPv4 address reported by `tailscale ip -4` **on the Linux workspace gateway**. The gateway and controller run on the same Linux host in this design. Do not use the profile's `gateway` field, which belongs to the Proxmox guest bridge.
- `https_port` is the same on both hops. Use 443 or a dedicated high port. The hostname, port, desktop list and callbacks come from the profile. No employee identifier or password goes into the import.
- `PRIVATE_STAGE` is an empty, owner-only directory outside Git. Keep generated files private. The renderer emits complete site blocks, with no global options or secret material.

```sh
set -eu
umask 077
: "${CANDIDATE:?}" "${GATEWAY_IP:?}" "${PRIVATE_STAGE:?}"
python3 -B pilot/deployment.py plan "$CANDIDATE"
python3 -B pilot/platform_caddy.py "$CANDIDATE" --gateway "$GATEWAY_IP" \
    > "$PRIVATE_STAGE/workspace.caddy"
```

Review every name against the plan, including additional desktops. Each block [binds one address](https://caddyserver.com/docs/caddyfile/directives/bind) and [proxies to a fixed HTTPS IP](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) with the correct TLS server name and exact browser authority. Using the browser hostname as the network destination would loop back through platform DNS. A port change requires rechecking the Google, OpenEMR and provider registrations.

## Rehearse employee sign-in before switching DNS

Run [check-platform-login](check-platform-login) from the Mac checkout against a commissioned **direct** pilot. It needs the pinned SSH operator, the installed edge image, working DNS, the controller's existing Google client metadata and one unambiguous Caddy certificate per hostname. No admin token, database write, new OAuth client, browser exception or DNS change is needed.

```sh
python3 -B pilot/check-platform-login
# Optional single signed-out request to Google's validated authorization endpoint
python3 -B pilot/check-platform-login --google
```

The check stages source over the pinned SSH connection. On the Linux gateway it runs two short-lived, unprivileged containers in succession, each using a private Unix socket and the original HTTPS authorities. The gateway's existing certificate and key files are mounted individually, read-only. They stay on the gateway. The containers get no DNS API credential or Google client secret. Their only writable storage is temporary. The live Caddy, controller and desktop remain in place.

Both passes verify the browser and upstream TLS connections, the issuer, signed-out workspace and desktop redirects, and denial of local password and private token routes. The first follows the one Google button from the [NetBird sign-in page](https://docs.netbird.io/selfhosted/identity-providers/managed/google-workspace). The second lets the platform select it automatically. Each must yield the same configured Google client ID, callback and OpenID scopes. Only `--google` contacts Google, once, on the second pass. It stops at the first signed-out sign-in redirect. A successful result still needs a browser login, MFA, both callbacks, an OpenEMR search and logout on the intended network.

### Skip the employee login method chooser

Use this option when the only permitted employee login is Google. On the tested controller the other button offers local email sign-in, which the employee gateway denies. The default import keeps the original page. To opt in when moving the **same** direct installation, run the following before switching the active profile. Use the same private variables as in [Generate the platform import](#generate-the-platform-import).

```sh
set -eu
umask 077
CONNECTOR=$(python3 -B pilot/check-platform-login --connector-id)
python3 -B pilot/platform_caddy.py "$CANDIDATE" --gateway "$GATEWAY_IP" \
    --google-connector "$CONNECTOR" > "$PRIVATE_STAGE/workspace-google.caddy"
```

For a **new** controller, first bring up the ordinary import. After checking its Google connector, use that controller's actual `google-…` connector name for `--google-connector`. It appears in the Google button's `/oauth2/auth/` path. Never copy a previous site's identifier, the full authorization URL, Google client ID or a secret. Import only one version of the file. Validate the combined configuration before deploying. Remove the option and restore the reviewed ordinary import to restore the chooser.

The [Caddy rewrite](https://caddyserver.com/docs/caddyfile/directives/rewrite) changes the path only on the exact login site for a matching NetBird employee code request with S256 and the configured reverse-proxy callback. It preserves the proxy's query, including its state and code challenge. Matching selects the login method. The controller still validates the request, Google authenticates the account, and the broker and clinic still enforce approval, MFA and consent. This option affects the platform listener alone. It leaves the controller's local recovery login available to its operator.

## Install on a private platform

1. Reserve a dedicated listener and allow the approved employee network to reach it. Restrict access to the inner gateway to the platform and required controller and operations paths. Keep the platform source outside the controller Docker subnet. Check reachability from the Mac and from the controller, which performs browser issuer checks. Never forward directly to VNC, Proxmox, localhost, the NetBird admin API or a clinic socket.
2. Commission the workspace controller with the same candidate profile using the [empty controller instructions](../netbird/README.md#bring-up-an-empty-lab). Run `pilot.py configure` before creating the containers. Platform mode generates `compose.platform.yaml` alongside `.env`. The management process shares the controller edge container's network and hosts file. Only its login name resolves directly to the inner gateway. This keeps token and user information requests off the browser listener. Keep that override with Compose. A stale or conflicting mapping stops setup.
3. In the controller directory run `docker compose config --quiet` and, once running, `python3 -B pilot.py check-platform`. Require a shared hosts file and exactly one login mapping to the current gateway IP. The issuer check repeats this. If it fails, reconcile the deployed files and containers while drained. Do not enable token requests on the platform to fix login.
4. Follow [controller and trusted HTTPS setup](SETUP.md#bring-up-the-controller-and-trusted-https) on the gateway. Provide the reviewed `DOD_CADDY_IMAGE` and private `DOD_DNS_FILE`. The DNS check now expects **all** browser A records to point to `platform_ip`, DNS-only. It can create missing records only when explicitly requested. Conflicts require a planned DNS change. The workspace listener stays bound to the gateway VPN address and its own loopback.
5. Give both Caddy instances valid certificates for the exact names. The [workspace Caddyfile](Caddyfile) uses DNS-01. The platform can retain its existing trusted certificate automation. The platform service must also trust the issuer of the workspace gateway certificate. For Cloudflare DNS-01, check for [the provider module](https://github.com/caddy-dns/cloudflare) on each issuing server. Use separate least-privilege credentials and private certificate storage. Stagger initial issuance and check both renewal jobs. Never disable certificate verification on either hop.
6. Place the generated file beside the platform Caddyfile and [import it at top level](https://caddyserver.com/docs/caddyfile/directives/import). Review the [global options](https://caddyserver.com/docs/caddyfile/options) with the platform operator. The example below shows a dedicated process with a Cloudflare issuer. An existing platform has its own global block. Merge only compatible settings, keep unrelated sites intact and avoid wildcard listeners on the same port. Use a separate address and process when the current listeners or logging policy cannot be isolated.

```caddyfile
{
	admin off
	persist_config off
	auto_https disable_redirects
	servers {
		protocols h1 h2
		strict_sni_host
	}
	cert_issuer acme {
		dns cloudflare {env.CLOUDFLARE_API_TOKEN}
	}
	log default {
		exclude http.log.error
		level WARN
	}
}

import workspace.caddy
```

The workspace Compose command checks the DNS credential format before both validation and startup. Install the matching `install-edge` and `edge-compose.yaml` together. Apply equivalent secret checks in the platform's existing credential manager.

Keep both Caddy admin interfaces inaccessible to employees. Exclude authorization codes, query strings, cookies, session headers and request bodies from platform logs, traces and caches. Keep the existing application audit trail. Preserve HTTP methods, query parameters, cookie and Origin handling, response headers and WebSocket upgrades. Avoid an extra platform login or identity injection. Employee authorization stays with NetBird, Directory, the broker and the OpenEMR module.

Validate the **combined** file with the platform service binary, account, paths and secret environment before using its normal deployment procedure. Keep validation output private. During testing the Cloudflare module included a malformed dummy token in a startup error. Redact diagnostics before sharing and rotate any exposed credential. A successful validation does not issue a certificate or test the route.

```sh
caddy validate --config "$PLATFORM_CADDYFILE" --adapter caddyfile
```

Finish [browser issuer setup](SETUP.md#switch-the-browser-issuer) and [private proxy setup](SETUP.md#install-the-private-netbird-reverse-proxy). The inner gateway can report TLS ready while the workspace returns 503. Enable employee routes only after the matching proxy, assignment and source checks pass. Preserve `DOD_EMPLOYEE_ROUTES=enabled` on subsequent installs for a commissioned site.

## Run beside practice-stack

For a platform hosting both public sites and private employee desktops, run **one dedicated private Caddy process on the platform**. Keep the current public process and its release workflow separate. A public site reload then leaves the workspace viewer connections alone. The inner workspace Caddy still runs on the NetBird gateway. This option requires no edit to practice-stack.

At [practice-stack revision 84508c1](https://github.com/jmdurant/practice-stack/tree/84508c14bfe4a9dbd9087787d87b2b0e8e4656a3/stack), the [Compose service](https://github.com/jmdurant/practice-stack/blob/84508c14bfe4a9dbd9087787d87b2b0e8e4656a3/stack/docker-compose.yml) mounts a snippets directory. Its [main Caddyfile](https://github.com/jmdurant/practice-stack/blob/84508c14bfe4a9dbd9087787d87b2b0e8e4656a3/stack/caddy/Caddyfile) has no import for that directory. Simply copying the generated sites there has no effect. Its default Docker port publication also covers all host addresses on 443. The private address in `bind` must exist in the Caddy process's network namespace. A bridged public container normally cannot bind that host address. Keep the workspace out of the [external API pilot](https://github.com/jmdurant/practice-stack/blob/84508c14bfe4a9dbd9087787d87b2b0e8e4656a3/stack/caddy/external-api-pilot.Caddyfile) too. Review these points again at release time.

### Test a platform release image offline

Before commissioning or upgrading, run this check on the target Linux Docker host from a copy of `examples/openemr-kiosk`. Use a non-root Docker operator, Python 3.11 or newer, OpenSSL and Docker Compose. Use the exact reviewed local image ID for `DOD_PLATFORM_IMAGE`. Set `PYTHON_HELPER` to the cached Python helper's full `python@sha256:…` reference. The [browser issuer setup](SETUP.md#switch-the-browser-issuer) lists the helper used on the employee gateway. Neither image is pulled.

```sh
set -eu
umask 077
: "${DOD_PLATFORM_IMAGE:?}" "${PYTHON_HELPER:?}"
(
    stage=$(mktemp -d "$HOME/.dod-platform-check.XXXXXXXX")
    trap 'rm -rf -- "$stage"' EXIT
    cp tests/check_platform_caddy.py pilot/platform-compose.yaml pilot/platform.Caddyfile \
        pilot/deployment.py pilot/deployment.example.json pilot/platform_caddy.py "$stage/"
    cd "$stage"
    python3 -B check_platform_caddy.py --platform-image "$DOD_PLATFORM_IMAGE" "$PYTHON_HELPER"
)
```

This test runs only synthetic sites with a temporary one-day certificate. It first inspects the production service definition. For the actual start, it disables networking and restart, binds loopback inside the isolated namespace and publishes no ports. Expect private TLS, no admin listener, two in-place reloads with unchanged container ID and no restarts, then removal of the temporary project. The one-day test certificate can produce an expiry warning. No production certificate, account, DNS token or deployed configuration is used. The [test record](../TESTING.md#december-22-dedicated-platform-listener) identifies the two verified builds.

### Prepare the Linux platform host

- Prefer a separate private Linux VM when the public platform already occupies 443. Alternatively reserve a free high `https_port` on both hops **before** registering callbacks. Check actual port bindings, Docker publishing rules and firewall policy. Keep the existing public bindings intact. Run the profile planner to catch a port already allocated to another workspace service. An employee needs private network access to `platform_ip` before signing into NetBird.
- [platform-compose.yaml](platform-compose.yaml) uses Linux host networking so Caddy can bind the exact private IP. The [platform Caddyfile](platform.Caddyfile) disables the admin listener, redirect listener, config persistence and HTTP/3. Only the private TCP listener is required. Restrict access to the approved employee network and operations paths. Protect the configuration directory against changes by other users.
- Use a non-root service account with rootful Docker access on the platform. Select the reviewed platform Caddy image by its full local image ID from that host's release record. Verify platform architecture and the Cloudflare module. The [practice-stack build](https://github.com/jmdurant/practice-stack/blob/84508c14bfe4a9dbd9087787d87b2b0e8e4656a3/stack/caddy/Dockerfile) includes that module. The separate service replaces its normal multi-site entrypoint and reads only the workspace DNS file. It needs no voice key, platform secret directory, shared Docker network, database or shared certificate storage.
- Transfer the two tracked files and the single approved [generated import](#generate-the-platform-import) to a private staging directory on the platform host. Set `SOURCE` to that directory. Name the selected import `workspace.caddy`. Set `PLATFORM_ROOT` to a new absolute directory outside the checkout and `DOD_PLATFORM_DNS_FILE` to a separate, owner-only, absolute Cloudflare DNS token file. Set `DOD_PLATFORM_IMAGE` to the recorded ID. Keep the token out of shell history and environment variables. Use a DNS credential restricted to the required zone.

Run the following with Bash as the service account for a fresh installation. Confirm the IP, port, names and upstream in the import before continuing. Run one project per dedicated host or assign separate project names if operating multiple sites.

```sh
set -euo pipefail
umask 077
: "${SOURCE:?}" "${PLATFORM_ROOT:?}" "${DOD_PLATFORM_DNS_FILE:?}" "${DOD_PLATFORM_IMAGE:?}"
[[ $PLATFORM_ROOT = /* && $DOD_PLATFORM_DNS_FILE = /* && $(id -u) != 0 ]]
[[ -f $DOD_PLATFORM_DNS_FILE && -O $DOD_PLATFORM_DNS_FILE && ! -L $DOD_PLATFORM_DNS_FILE ]]
[[ $(stat -c %a "$DOD_PLATFORM_DNS_FILE") = 600 ]]
[[ $DOD_PLATFORM_IMAGE =~ ^sha256:[a-f0-9]{64}$ ]]
[[ $(docker image inspect --format '{{.Id}}' "$DOD_PLATFORM_IMAGE") = "$DOD_PLATFORM_IMAGE" ]]
docker run --rm --pull=never --network=none --read-only --cap-drop=ALL --cap-add=NET_BIND_SERVICE \
    --user "$(id -u):$(id -g)" --entrypoint caddy "$DOD_PLATFORM_IMAGE" \
    list-modules | grep -x 'dns.providers.cloudflare'
mkdir -m700 "$PLATFORM_ROOT"
mkdir -m700 "$PLATFORM_ROOT/sites" "$PLATFORM_ROOT/private" "$PLATFORM_ROOT/private/data"
install -m600 "$SOURCE/platform-compose.yaml" "$PLATFORM_ROOT/"
install -m600 "$SOURCE/platform.Caddyfile" "$SOURCE/workspace.caddy" "$PLATFORM_ROOT/sites/"
```

For commissioning and subsequent validation, set the same root, image and credential **path** in the deployment environment. Run this block first in each new Bash session. Review the prospective service before starting it. Caddy may request real certificates at startup.

```sh
set -euo pipefail
cd "${PLATFORM_ROOT:?}"
export DOD_PLATFORM_IMAGE="${DOD_PLATFORM_IMAGE:?}" DOD_PLATFORM_DNS_FILE="${DOD_PLATFORM_DNS_FILE:?}"
export DOD_PLATFORM_UID="$(id -u)" DOD_PLATFORM_GID="$(id -g)"
platform=(docker compose -p dod-platform-caddy -f platform-compose.yaml)
"${platform[@]}" config --quiet
"${platform[@]}" run --rm -T --no-deps -e DOD_VALIDATE_ONLY=yes workspace </dev/null
```

Once [the inner gateway and controller](#install-on-a-private-platform) are ready and listener access rules are in place, start the isolated project. Then [verify both IPs](#verify-and-roll-back) before switching employee DNS. Test from a permitted client and a network that must be denied.

```sh
"${platform[@]}" up -d --no-build --pull never
"${platform[@]}" ps
```

### Change only the private import

Follow the [reload precautions](#plan-a-platform-reload). Keep the prior reviewed import outside `sites/`. Stage a replacement in the mounted directory and atomically rename it to `workspace.caddy`. Repeat the validation block. Restore the previous file if validation fails. For this specific file-backed service, after validation use the command below. Compose can print “Killed” when delivering this signal. Confirm the same container stayed running with zero additional restarts and recheck the affected routes. A successful signal alone is insufficient.

```sh
"${platform[@]}" kill -s SIGUSR1 workspace
```

For an import-only rollback, reinstall the saved file, validate and signal the workspace service again. Changes to the image, secret file, data path or environment require a drained recreation with `up -d --force-recreate --no-build --pull never`. For a failed first installation before cutover, use `"${platform[@]}" stop workspace` and keep the root and certificate data. Leave the public platform and its DNS records alone. For changes to assignments, issuer or site configuration use the full rollback procedure below.

## Verify and roll back

Before switching DNS, run this from the kiosk checkout on an authorized operator machine that can reach the private listeners. Use the owner-controlled HTTPS profile and gateway address from [the rendering step](#generate-the-platform-import). The check connects directly to the selected IPs and preserves the configured HTTPS port, TLS server name and HTTP authority. It uses the normal trust store, sends no credentials, follows no redirects and writes no DNS records.

```sh
python3 -B pilot/check-platform-login --candidate "$CANDIDATE" --gateway "$GATEWAY_IP"
```

Expect a pass for the workspace gateway and a second pass for the platform when `platform_ip` is set. The command checks every hostname, the issuer and its authorization, key and token URLs, blocked private routes and the signed-out workspace and desktop redirects. It skips the wake POST. A direct profile checks only the gateway. This command can run without access to the controller's SSH account.

**Stop if discovery fails.** The TLS health endpoint and a valid login redirect can both succeed when the gateway trusts an old controller certificate. The login host then returns HTTP 502 on discovery. Check the [mounted trust copies](SETUP.md#check-the-controller-trust-copies) and the controller itself. Recheck both addresses before changing DNS. The [Mac lab](LOCAL-CONTROLLER.md#test-both-caddy-paths-through-a-trust-change) reproduces this failure without using employee hostnames.

- Require private-only reachability and deny ordinary clients direct access to the inner gateway when platform policy requires it. Check the public network cannot reach either listener. A browser request to the platform login token or user information endpoint or clinic API must return 403. Do not send real credentials to denial probes.
- After switching, repeat with normal DNS. Run `python3 -B pilot/workspace.py check`, `routes`, `employees` and [employee route acceptance](SETUP.md#employee-route-acceptance). Verify one assigned Google login with enforced MFA, one unassigned denial, the viewer connection, a synthetic search, revocation and logout. Test reconnect after a platform reload.
- To revert, drain new sign-ins and end active sessions. Restore the previous matching controller, secrets, profile, proxy, manager, guest, Mac configuration and listener access rules. Restore the saved DNS records and platform import, validate and reload through normal platform operations. Recheck both routes and sign-in before reopening. Never run two copies of the same controller identity. A profile change affects assignment fingerprints. Removing just the JSON field or repointing DNS cannot restore the previous site.

## Plan a platform reload

**Save work and close clinical desktops before changing shared Caddy configuration.** A reload can interrupt a viewer even when the only change is which sign-in page employees see. This also matters when another site on the same Caddy process is updated. If other platform applications deploy frequently, use a dedicated Caddy process for the workspace with separate bindings and configuration.

1. Pause new launches, let users finish calls and save their work, then check that the broker and affected desktops are idle. Save the previous combined file and imports. Keep the private routes and TLS settings in the deployment review.
2. Validate the combined candidate, replace the import and use the platform's [normal reload mechanism](https://caddyserver.com/docs/command-line#signals). The offline harness uses a signal with a file-backed process. An API-managed platform should use its own deployment procedure.
3. Repeat the [two-address and employee checks](#verify-and-roll-back) before reopening. For an import-only change, restore the saved import, validate and reload if any check fails. A site migration also needs the full rollback above.
4. For an unexpected interruption, the launcher removes an unresponsive viewer when its lease runs out. Choose **Try reconnecting**. If a clinical desktop is still occupied, wait for it to close. Expect a new [OpenEMR approval check](../launcher/README.md#session-behavior). Verify that the old session and media permissions have cleared. Reaching the WebSocket endpoint alone does not establish access to a previous desktop.

The renderer keeps [Caddy's default WebSocket close behavior](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy#streaming). Delaying the close keeps streams on old settings longer and still interrupts them when the delay ends. A reload is never a substitute for broker revocation.

## Rebuild and test on Apple Silicon

For a [candidate with its own SSH operator](LOCAL-CONTROLLER.md#repeat-the-checks), use `edge-operator` with the candidate profile. The commands below target the original retained lab. Both run the same binary, image and route checks.

Use the [separate retained controller](LOCAL-CONTROLLER.md#use-the-retained-lab). Set `CONTROL` to its Lima name. For a fresh build, export `BUILDROOT` as an unused absolute directory on a volume with more than 16 GiB free. The build uses about 2 GiB of that space on the test Mac. Keep it outside Git. Skip the build command when rechecking an existing verified binary. If the image is already available, [replay it directly](#repeat-with-the-saved-image).

```sh
export BUILDROOT
pilot/build-mac-edge
python3 -B pilot/local-controller "$CONTROL" pin
python3 -B pilot/local-controller "$CONTROL" supervise-check
python3 -B pilot/local-controller "$CONTROL" edge --binary "$BUILDROOT/caddy"
```

The [builder](build-mac-edge) uses a private Go toolchain and [Caddy's custom build pattern](https://caddyserver.com/docs/build). It checks the archive, module files, versions, target architecture and executable hash. The lab constructs a Linux Arm64 image from the pinned base without pulling, validates the Cloudflare plugin, checks the real inner config and runs the [two-proxy test](../tests/check_platform_caddy.py). The Docker tag and immutable local image ID are printed only after success. The image stays on that Docker host. Build or review a matching image separately for x86 hosts. No public registry upload is involved.

The test uses disposable certificates, offline containers and synthetic endpoints. It does not serve employee traffic, edit DNS, enroll Google users or exercise an ACME renewal. See the [test record](../TESTING.md#december-22-platform-caddy-and-one-mac-flutter) for results and remaining acceptance work.

### Repeat with the saved image

Keep the full `DOD_CADDY_IMAGE` value from the successful **lab** build in the operator's build record. Set `LAB_EDGE_IMAGE` to that immutable `sha256:…` ID for the same Lima VM. Never use a tag, shortened ID or an ID from another site.

```sh
: "${CONTROL:?}" "${LAB_EDGE_IMAGE:?}"
python3 -B pilot/local-controller "$CONTROL" supervise-check
python3 -B pilot/local-controller "$CONTROL" edge --image "$LAB_EDGE_IMAGE"
```

This uses the pinned lab SSH connection, cached base and helper images and the current checkout. The test checks the retained tag, image configuration, base layers, executable checksum, architecture and Cloudflare module. It needs neither a build directory nor a DNS credential. A missing image or checksum mismatch stops the run. Use the reviewed build procedure above to replace it.

Require both 443 and 19444 to pass the signed-out paths, two TLS connections, private route denials, viewer data in both directions, sign-in shortcut, reload and rollback. A real Caddy process reloads with the alternate import and again with the original. The test requires a WebSocket Close frame followed by a working new connection and the correct sign-in route each time. See the [recorded reload results](../TESTING.md#december-22-platform-reload-and-rollback) and [separate Compose checks](../TESTING.md#december-22-dedicated-platform-listener).
