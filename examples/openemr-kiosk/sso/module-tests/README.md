# Repeat the Flutter provider handoff

## Two clinicians on a disposable clinic

The pair starts with one assignment, [stages a second provider](../../pilot/EMPLOYEES.md#stage-additions-from-the-operator-screen), confirms the first roster is unchanged and switches the disposable clinic to the staged version. It exercises suspension and removal while both providers have sessions. To drive these actions in headless Chrome, export `DOD_PAIR_ADMIN_CHROME=1`, set `CHROME_BIN` to the Chrome executable and make `puppeteer-core` available to Node before running the pair. The driver first denies a missing two-step enrollment and a missing enforcement policy. Then it stages the eligible account, checks both synthetic addresses, cancellation, a mismatched email, confirmation and refresh. Without that flag the operator methods run directly. The roster, Google responses, commissioning records and manager transport are local fixtures. No assignment is written on the retained manager.

The pair exercise also runs the [assignment review](../../pilot/EMPLOYEES.md#review-assignments-on-the-mac) against real OpenEMR ACL records in the disposable database. It covers two authorized clinicians, an administrator, mixed group membership, an inactive account and mismatches between a proposal and a roster. Google responses for these synthetic accounts are fixtures. No new Workspace account, phone or MFA exemption is needed. Keep these users out of the retained clinic.

The [retained kit](../../PILOT-PLAN.md#keep-the-harness-between-runs) supplies a pinned OpenEMR archive and the provider modules. Set `KIT` to that directory and `DOD_SEARCH_CANDIDATE` to the absolute path of the [verified search build](../../pilot/SETUP.md#switch-a-commissioned-pilot-to-search-only). Use the same PHP, MariaDB and Composer prerequisites as the single-user lab.

```sh
export DOD_SEARCH_CANDIDATE
sso/module-tests/replay-pilot --current "$KIT"
sso/module-tests/replay-pilot --search-only "$KIT"
sso/module-tests/replay-pilot --pair "$KIT"
```

The pair test creates its own socket-only database. Two synthetic clinicians receive distinct staff UUIDs, OAuth registrations, callbacks, Proxmox assignment records and broker sessions. The installer remains separate. A single initial authorization initializes stock OAuth keys before parallel requests. Initializing the stock authentication helper once also avoids two concurrent first writes of login defaults. Keep these commissioning steps separate from employee timing.

Both browsers and the broker use **one shared sign-in socket**. The clinic selects a registered client and exact callback, consumes a one-use manager receipt, then uses the browser cookie for the remaining consent steps. The broker sends its actual HTTP token exchange through the same listener. Duplicate clinic cookies, completed cookies and mixed client/callback pairs must fail.

Each desktop has its own private API socket. The listener determines the desktop before checking its bearer. Both searches must fail on the shared socket and with the other employee's bearer. Concurrent requests on the correct sockets must return an empty Bundle with distinct timing receipts and audit identities. Each configured API socket has one worker that handles requests and checks for revocation while idle. A per-desktop lock protects grant changes, API work and cleanup from overlapping on the same account. Browser requests and token exchanges still use the shared listener. The commissioned single desktop uses one combined listener.

The protected WSGI broker must resolve the shared bookmark, verify the callback form and refuse guest requests with another VM's source address or asset. The manager repeats the assignment check against two files. Expect two overlapping grants and two distinct API audit identities. Three cases exercise the first employee's access.

1. End a guest lease and wait for cleanup without sending another request. A new session must require new consent. The previous bearer must fail.
2. Pause the first search after PHP returns its result. Withdraw the first Directory approval and check that the broker denies access. The second employee must complete a new search **while the first is still paused**. Release the first response and require a denial, no new success receipt and both tokens revoked. Republish approval and verify that the original token still fails.
3. Write a local suspension while the Directory snapshot and guest lease remain valid. Retry immediately with the issued token. Check for denial before accepting any search data and again after renewing the Directory snapshot.

Each time the second clinician must still be able to search. Disabling that OpenEMR account must clear both token types even while its lease is valid. Reactivation must leave the old bearer unusable. The lab then disables the module and discards the database. The release and harness stay in place.

The test uses stock PHP CGI and OpenEMR, the workspace module, two instances of the pilot clinic adapter, and one broker handoff object. Google HTTP responses are fixtures. The browser drill checks real launcher leases. Other modes supply guest state. The basic pair runs locally over Unix sockets.

The operator test uses the same [manager file transaction](../../pilot/activation.py) as the retained installer. It checks an absent Directory user and a mismatched route owner before releasing both synthetic grants. Its disposable manager layout runs on the Mac. The separate Linux drill below exercises systemd credentials and the installed broker.

For all paired modes, use Python 3.13 with the broker and manager dependencies. On the pilot Mac the system Python can be 3.9. Use the cached environment below or its equivalent, keeping PHP, Composer and MariaDB on the path.

```sh
export PATH="/opt/homebrew/opt/mariadb@11.4/bin:$PATH"
run_clinic_pair() {
    uv run --offline --no-project --python 3.13 --with cryptography --with boto3 \
        --with google-auth --with requests sso/module-tests/replay-pilot "$@" "$KIT"
}
run_clinic_pair --pair
```

### Test a clinician and a credentialing administrator

Use the function above. Set `DOD_PROVIDER_REPO` to an absolute path to the app repository containing the provider module installation sources at the saved revision. The checks use an installation made from the pinned archive in a fresh private directory each time. The workspace SSO module reads actual OpenEMR staff records. Google and Directory replies are synthetic. No employee Google account is involved.

```sh
export DOD_PROVIDER_REPO="$APP_REPO"
run_clinic_pair --credentialing
run_clinic_pair --retained-credentialing
run_clinic_pair --credentialing-edge
```

The first exercise overlaps a clinician search and the administrator capability check, reads three empty queue views and removes the administrator role. Require both token record types revoked, old bearer denied and another successful clinician search. The second exercises disabled registration, activation, rollback, service restarts and removal after staff deactivation. Set `DOD_PAIR_ADMIN_CHROME=1` with Chrome and Puppeteer configured to exercise the actual operator page. The last command adds the [isolated Caddy controller](#test-the-private-proxy-with-two-clinicians).

For both Dart targets use the [paired Flutter instructions](#exercise-both-flutter-desktops-against-the-empty-clinic). Keep the original clinician builds. The first app revision with the native read-only landing page is `c91d97beed8c8c21a83004eaae60b048e6bba4c9` in app-flutter-openemr. Check that the reviewed commit is available locally. For a new revision start from the previous verified clinician profile, select the Flutter SDK and choose a new absolute location for both the search candidate and the paired archives. Never overwrite the installed build.

```sh
umask 077
uv run --offline --no-project --python 3.13 python -B pilot/build-provider \
    "$APP_REPO" "$NEXT_SEARCH" --profile "$DOD_SEARCH_CANDIDATE/deployment.json" \
    --search-only --revision "$APP_REVISION"
cmp "$NEXT_SEARCH/oauth-client-profiles.json" "$DOD_SEARCH_CANDIDATE/oauth-client-profiles.json"
cmp "$NEXT_SEARCH/desktop_on_demand_provider_web.json" "$DOD_SEARCH_CANDIDATE/desktop_on_demand_provider_web.json"
export DOD_SEARCH_CANDIDATE="$NEXT_SEARCH"
```

Build the matching clinician pair before caching the administrator archive. Select the identical Flutter SDK on PATH and set `DOD_CREDENTIALING_RELEASES` to a **new** absolute path. Run the builder once. The extracted source and scope manifest are separate from the application's checkout. Use the same `DOD_PAIR_NSS`, `DOD_PAIR_RELEASES`, `A` and `B` as for the clinician pair.

```sh
export DOD_CREDENTIALING_RELEASES
uv run --offline --no-project --python 3.13 python -B tests/clinic_provider.py \
    --credentialing "$APP_REPO" "$DOD_CREDENTIALING_RELEASES"
(
    set -eu
    clinic_guests start "$A" "$B"
    trap 'clinic_guests stop "$A" "$B"' EXIT
    clinic_guests check "$A" "$B"
    export DOD_PAIR_VMS="$A,$B"
    uv run --offline --no-project --python 3.13 --with cryptography --with boto3 \
        --with google-auth --with requests python -B sso/module-tests/pair_flutter.py --cache-credentialing
    run_clinic_pair --credentialing-browsers
    export DOD_PAIR_VMS="$B,$A"
    run_clinic_pair --credentialing-browsers
)
```

Use only the isolated clinic clones and the test issuer. Expect both orders to show the correct staff identities. The administrator should land directly in the native read-only queue. The test observes one administrator capability check and three initial reads before the first click. It selects and refreshes each tab, checks its empty state and requires a matching audit record for each read. It rejects any patient, spreadsheet or FHIR write receipt for that client. Require a clinician search after administrator logout and separate profile cleanup. Flutter compares its compiled permissions with the grant on every handoff. A cached patient search release cannot double as a credentialing release even where the test client name is reused. See the [role policy](../../pilot/EMPLOYEES.md#assign-a-read-only-credentialing-desktop).

### Rehearse the retained clinic with two registrations

Use the same private kit, search candidate and function above. Run this independently of the guest and edge drills.

```sh
run_clinic_pair --retained-pair
```

This creates a new empty temporary database in the retained Mac layout. Only the second employee is seeded. The [operator registration code](../../pilot/registration.py) prepares the second disabled client. The test rejects an invalid two-client batch and checks from another connection that no client in that batch survived. It retries preparation, replaces a local secret to confirm refusal, checks a failed manager confirmation and repeats both activation and rollback through `activate-roster clients`. The private DB closes between switches.

Set `DOD_PAIR_ADMIN_CHROME=1`, `CHROME_BIN` and `NODE_PATH` as for the paired administrator test to drive the full local operator screen. Confirm missing enrollment and missing enforcement both stop before any registration files exist. The network replies, proposal and audit must omit the generated secret. This test supplies the remote inventory and manager confirmation locally.

The [service test](retained-pair.py) uses the installed OpenEMR module and the stock PHP path with two synthetic clinicians. It checks the Google authorization URL, PKCE and one-use account confirmation for each, rejects a crossed registration and revokes the disposable clients' grants. It starts the clinic twice and checks the shared socket rejects API requests, each clinical socket returns its own fingerprint, browser requests fail on those sockets and shutdown leaves no database or clinic listener behind. A named application between the two clinical profiles has no clinic path. The same disposable database exercises a [reviewed removal](../../pilot/EMPLOYEES.md#apply-a-secondary-employee-removal). The test deactivates the second synthetic staff account, refuses an enabled client at release, requires manager confirmation, repeats retirement and checks recovery with the Mac agents offline. This exercise substitutes the manager transport and external identity checks.

Google client settings are inert and the manager identity replies are synthetic. This exercise stops before real Google authentication. No real two-step account, DNS update, production data or enrolled guest is required. Never copy the test registration generator to a retained clinic.

### Measure concurrent sign-in and searches

Use Python 3.13 for the replay. For example, run six rounds with two synthetic clinicians on local sockets.

```sh
DOD_PAIR_ROUNDS=6 sso/module-tests/replay-pilot --pair "$KIT"
```

Use the same variable with `--pair-edge` or export it before the [paired VM exercise](#search-from-two-isolated-proxmox-guests). The default is one round. Choose one through eight. Keep the reader's approval lifetime unchanged. If the fixture expires during a slow run, keep the failure and retry with fewer rounds.

- The harness releases both employees together for each stage. Timings cover the slower completion in milliseconds. **Begin** includes the simulated Google return through the OpenEMR consent page. **Consent** submits the form. **Callback** completes the broker handoff and binds the lease. **Redeem** exchanges each code exactly once. Exclude human interaction, boot time, Flutter rendering and the separate rejection checks between stages.
- **Paired searches** end when both employees have received valid empty responses and the harness has seen both completion receipts. Each clinician must have the expected number of matching audit rows. The VM interval also includes SSH, guest-agent execution and result collection.
- **Guest HTTPS search** measures each guest's connection, verified TLS request and response validation on its own monotonic clock. Compare runs on the same path. Record the sample count, median and range. Never save credentials or raw request or response bodies.

### Test the private proxy with two clinicians

All three paired modes load a two-desktop deployment and use the [same connection plan](../../pilot/clinic_routes.py). The manager checks the site fingerprint and looks up the employee's desktop independently. Each clinic sends the desktop fingerprint with the request. The lab replaces the manager SSH call with a local call, supplies the manager hostname and simulates lease events. The controller and VM forwards in the network tests use real SSH.

The lab passes the clinic links in reverse order. Keep that reversal when adding clients. A VM must reach its own API socket even when the order differs between the clinic, controller and manager. All modes compare the private listeners' health replies against the two different desktop fingerprints. The combined Mac supervisor listener reports the full site fingerprint. In the VM test, each guest independently requests `/_pilot/clinic` over verified HTTPS before receiving a bearer. Stop on any mismatch.

On the pilot Mac, choose the controller for this run. By default the installed controller must be reachable with its pinned SSH key and the private HTTPS edge running. The exercise uses the image ID from that process in a temporary container. It never reloads the deployed edge. No live Google account or desktop VM is required for `--pair-edge`.

For the [one-Mac lab](../../pilot/LOCAL-CONTROLLER.md#use-the-retained-lab), set `CONTROL` to the separate Lima instance, pin it, and use `export DOD_PAIR_CONTROLLER="$CONTROL"` before running `--pair-edge`, `--pair-vms` or `--pair-browsers`. The lab operator verifies the VM and pinned host key and runs the locally cached standard Caddy image from `netbird/compose.yaml` without pulling. Use `unset DOD_PAIR_CONTROLLER` to return to the installed controller. For a [candidate operator VM](../../pilot/LOCAL-CONTROLLER.md#repeat-the-checks), set `DOD_PAIR_CONTROLLER` to that VM instead. Its UID 1000 operator uses Docker directly. The [platform Caddy test](../../pilot/CADDY.md) runs separately.

```sh
sso/module-tests/replay-pilot --pair-edge "$KIT"
```

The [route renderer](../../pilot/clinic_routes.py) binds separate [Caddy Unix listeners](https://caddyserver.com/docs/caddyfile/directives/bind) for the browser, broker and each assignment. Each desktop has one fixed API upstream. The [edge drill](pair_edge.py) uses separate SSH forwards and verifies TLS on every connection against a fresh, disposable certificate. No system trust changes, published ports, deployed keys or DNS token are involved. The container has no network adapter. Only its temporary links to the empty test database carry requests. Expect both employees to search despite incorrect incoming routing headers, denials on crossed tokens, a successful second employee search after the first is suspended and a final cleanup message.

The single-guest installer still uses one combined socket. Keep these routes separate from the deployed edge. Do not give a desktop access to another guest's socket, the broker socket or the entire links directory.

### Search from two isolated Proxmox guests

The `--pair`, `--pair-edge` and `--pair-vms` modes run the [employee lifecycle check](../../pilot/EMPLOYEES.md#verify-two-employees). The VM list and staff list are deliberately in opposite orders. After suspending the first employee, the lab replaces only the disposable configuration and verifies the first desktop remains denied with an old broker map while the other can still search.

Use the same Mac environment as the private proxy test. Work from `examples/openemr-kiosk` with the retained manager running, its unassigned template stopped, at least 3,050,000 KiB available on the manager and space for the temporary Mac clinic. The manager needs `systemd-socket-proxyd`, `iproute2`, the QEMU guest agent on the template and the pinned SSH setup. Prepare the [empty system group](../../pilot/EMPLOYEES.md#connect-a-second-clinical-desktop) on the manager before starting either guest. Keep the [offline browser pair](../../tests/OFFLINE-PAIR.md) separate. Never attach those guests or an enrolled desktop to this test.

Set up the shell function below. It runs the [management helper](../../tests/clinic_guests.py) on the manager selected by the local deployment profile. If a different test subnet is needed, export `DOD_PAIR_PREFIX` as a /30 inside TEST-NET-1 before creating the pair and use the same value throughout.

```sh
MANAGER=$(python3 -B -c 'from pilot.deployment import load; print(load().manager)')
TEMPLATE=$(python3 -B -c 'from pilot.deployment import load; print(load().template)')
clinic_guests() {
    cat pilot/guest_network.py tests/clinic_guests.py | \
        limactl shell --workdir=/tmp "$MANAGER" -- sudo -n python3 -IBu - \
        --prefix "${DOD_PAIR_PREFIX:-192.0.2.0/30}" "$@"
}
```

Only for a new pair, run `clinic_guests create "$TEMPLATE"` once. Record the two printed VM numbers privately as `A` and `B`. If interrupted, inspect those IDs before creating anything else. For repeat runs, use the stopped `dod-clinic-<id>` clones. Keep their base template.

```sh
(
    set -eu
    clinic_guests start "$A" "$B"
    trap 'clinic_guests stop "$A" "$B"' EXIT
    clinic_guests check "$A" "$B"
    DOD_PAIR_VMS="$A,$B" run_clinic_pair --pair-vms
)
```

After shutdown, repeat the block with `DOD_PAIR_VMS="$B,$A"` on the replay line. Both machines must again verify their assigned clinic profiles, complete searches under the correct audit users and reject each other's tokens. Swap only these disposable guests. Never exchange enrolled employee assignments for this drill.

Startup waits for the guest agent and cloud-init. The [guest probes](pair_vms.py) check each machine's UUID, network and enrollment state. Each guest has its own private bridge and Linux network namespace with no default route. Both can use the same address because neither link is shared. Each namespace runs `systemd-socket-proxyd` as `nobody` with the supplementary `dod-clinic-link` group. Its only destination is the assigned HTTPS API listener through a temporary SSH socket under `/run`. Expect directory mode `2710` and socket mode `0620`. It cannot select an upstream by changing request headers. The probe runs unprivileged, checks the disposable certificate and receives only the synthetic test bearer on guest-agent standard input. It checks the empty response inside the guest. Expect distinct audit users, crossed-token rejection and successful searches by the second clinician after the first loses access.

Confirm both relays, temporary proxy and clinic close, and both VMs stop. After an interruption check for active relays first and rerun `clinic_guests stop "$A" "$B"`. It refuses active relays, unexpected bridge peers and forced shutdown. No guest disk is deleted. The `--pair-vms` test uses synthetic Google responses and simulated lease changes. Use the browser drill below for real launcher leases. Live Directory suspension and deployed NetBird routes need separate testing.

To replay the saved provider baseline on the pilot Mac without a live login, use the [private kit and verification command](../../PILOT-PLAN.md#keep-the-harness-between-runs). Preserve the template directories in the optional modules, including hidden placeholders. Keep the kit separate from every run's temporary clinic and credentials.

Use a disposable, single-user Lima guest and an empty clinic. The result applies to the [lab topology and source revisions](../../TESTING.md#live-google-sign-in-to-flutter-over-netbird). The two-peer test has no Directory reader, permanent assignment, viewer or lease. For the full employee path use the [assigned VM variant](#assigned-vm-and-live-broker). Never route it to a real OpenEMR database or install the lab adapter as a service.

### Exercise both Flutter desktops against the empty clinic

Use the prerequisites and `clinic_guests` and `run_clinic_pair` functions above. This drill needs no new Google accounts or sample passwords. It supplies synthetic Directory and Google responses, two linked OpenEMR clinicians and a private test issuer. Neither clinician gets a live assignment. Keep enrollment and enforcement mandatory for both employees in the live trial.

**Build once per provider revision.** Set `APP_REPO` to a local Flutter repository containing the commit in `$DOD_SEARCH_CANDIDATE/revision`. Use the same Flutter SDK as the verified search-only release. Choose a new private directory outside both source trees for `DOD_PAIR_RELEASES`. Keep this variable absolute because the replay changes directories.

```sh
export DOD_PAIR_RELEASES
uv run --offline --no-project --python 3.13 python3 -B tests/clinic_provider.py \
    "$APP_REPO" "$DOD_PAIR_RELEASES"
```

[The builder](../../tests/clinic_provider.py) uses the saved Customizer profile, search scopes and the two registrations from [the disposable fixture](seed-pair.php). The compiler embeds both the server and client ID. Editing the asset JSON after compilation can leave the running app pointed at the original clinic. The test archives target only `https://clinic.invalid/openemr`. Never deploy them to employees. The normal deployment check must reject them.

**Prepare certificate tooling.** On the manager, use a new root-owned private directory to download the matching Debian `libnss3-tools` archive. For example, from the Mac run the following once per Debian package version. Save the manager path locally for replays. The harness checks it against the current APT SHA-256 and extracts only `certutil` for the disposable profiles.

```sh
DOD_PAIR_NSS=$(limactl shell --workdir=/tmp "$MANAGER" -- sudo -n sh -ec '
    dir=$(mktemp -d /root/dod-flutter-tools.XXXXXXXX)
    cd "$dir"
    apt-get download libnss3-tools >&2
    set -- "$dir"/libnss3-tools_*.deb
    test "$#" = 1 && test -f "$1"
    printf "%s\n" "$1"
')
export DOD_PAIR_NSS
```

**Run on the two dedicated clinic clones.** Use only the two IDs recorded above. The first cache transfer takes longer than a replay. Both guests keep both hashed web archives under a root-owned directory for the reverse run. Skip the cache command when the same archives are already there. No login data belongs in the cache.

```sh
(
    set -eu
    clinic_guests start "$A" "$B"
    trap 'clinic_guests stop "$A" "$B"' EXIT
    clinic_guests check "$A" "$B"
    export DOD_PAIR_VMS="$A,$B"
    uv run --offline --no-project --python 3.13 --with cryptography --with boto3 \
        --with google-auth --with requests python3 -B sso/module-tests/pair_flutter.py --cache
    run_clinic_pair --pair-browsers
    export DOD_PAIR_VMS="$B,$A"
    run_clinic_pair --pair-browsers
)
```

The [browser drill](pair_flutter.py) checks the clone configuration, guest UUID, private bridge, network interfaces and enrollment before use. The guest agent delivers test commands and the one-use broker response over stdin. The harness adds the temporary clinic certificate only to the two disposable browser profiles. The controller runs an isolated Caddy instance. The only HTTPS upstream available on either private bridge is that VM's clinic API socket. The clinic checks the actual launcher lease and controller before and after issuing a grant and on each search.

The two launches and token exchanges overlap. The clinic accepts both on the shared sign-in socket. It limits concurrent requests to the number of clinical registrations and serializes state changes for each client. Expect two different controller grants and matching Flutter staff identities. The harness uses X11 input at the kiosk's 1280 × 720 resolution to select **Patient List** and type `labtest`. Require an independent successful search receipt and the correct staff audit row for each client. After ending one desktop, the other must search again. Both original tokens must fail against OpenEMR after their respective logouts. A visible empty list alone is insufficient. The input helper checks the dashboard and search field twice before interacting. It samples only the expected navigation area in the disposable 1280 × 720 kiosk. It reports wait times without exporting screenshots. Recheck the fixture if the Flutter layout or colors change. A missing receipt fails the test without repeating the query.

This exercises the launcher, browser, module and stock OpenEMR with synthetic external identities. The drill supplies the NetBird identity header and Directory lookup. It runs the manager decision code locally and uses the guest agent for lease checks and grant delivery. It does not measure Google sign-in, interaction through the remote viewer or physical device behavior. Keep the separate `--pair-vms` negative tests and two-person MFA trial.

Stop on a failed check. After an interrupted run, confirm that the test forwards have closed and stop only the two designated lab clones with `clinic_guests stop "$A" "$B"`. A fresh boot removes the volatile profiles, claim process and configuration overrides. Keep the verified releases and the two clones for reuse.

### Rehearse a roster change on Linux

Install matching [manager tools](../../pilot/EMPLOYEES.md#install-or-update) first. Use the `clinic_guests` function and two stopped lab machines from [the VM exercise](#search-from-two-isolated-proxmox-guests). Keep the manager idle and warm-ups paused.

```sh
clinic_guests activation "$A" "$B"
clinic_guests activation "$B" "$A"
clinic_guests clinic-activation "$A" "$B"
clinic_guests clinic-activation "$B" "$A"
```

The `activation` mode reads both real clone identities and creates a temporary application assignment for the synthetic clinician. Each invocation starts eight short-lived services with private network namespaces, test directories mounted over the broker paths, synthetic credentials loaded by systemd, and no live Directory credential. Each process creates the installed WSGI application, checks its assignment receipt and makes an in-process bookmark request. Expect the initial single-app redirect, denial during the change, restoration of the original bytes after an injected failure, the original redirect after verification and two choices after a new review. The helper checks the retained broker's invocation ID at the end. It never starts a VM or opens a listener.

The `clinic-activation` mode uses two clinical registrations and two separate synthetic identities. It runs seventeen transient services. Eleven exercise onboarding and recovery. Six more exercise removal of the second employee, exact rollback, refusal to reopen the original roster, retry under the same hold and rejection of the retired identity at the launcher and both desktops. It refuses a changed credential digest and missing two-step enrollment, checks the maintenance hold throughout and verifies each employee reaches only their own desktop after release. All Google decisions and client secrets in this Linux exercise are synthetic. The OpenEMR database switches run in the separate Mac test.

## Build and stage the app

For the retained deployment use [the HTTPS provider build](../../pilot/SETUP.md#build-a-separate-https-provider-release). The commands below describe the historical loopback fixture. Keep its release separate.

Use the [module lab prerequisites and reviewed module list](../../TESTING.md#repeat-the-module-lab). In a clean, isolated Flutter source tree, use the saved Build Customizer profile `ci/profiles/desktop_on_demand_provider_web.json`. Select strict TLS, set the deployment's `openemr_settings.site_addr_oath` to `https://localhost:18449` and supply `OAUTH_WEB_CLIENT_ID=workspace-test`. Leave the client secret empty. Use the generated web build command and check the output path. The test expects the provider mount `/staff/`, Firebase off and Google enabled.

On the Mac, from `examples/openemr-kiosk`, with `release` pointing to that specific web release, run

```bash
umask 077
private=$(mktemp -d)
./stage-provider-web "$release" "$private/web" --handoff \
  --package com.developmentalondemand.openemr.provider \
  --server https://localhost:18449 --client workspace-test
export DOD_LAB_GUEST=$(limactl shell dod-kiosk-check -- mktemp -d /tmp/dod-assigned.XXXXXXXX)
limactl copy -r "$private/web" "dod-kiosk-check:$DOD_LAB_GUEST/web"
```

Use Debian 13 with Chromium, Python 3.13, certutil, xvfb-run, Xauth, scrot, xdotool, socat, iproute2, setpriv, iptables, WireGuard and network namespaces. The harness uses Lima's SSH config, enters the isolated guest namespace with sudo, then drops privileges before running the desktop. The browser profile and certificate trust are temporary. The fixed 1280 × 860 X display and English provider layout determine the test click positions. Check both PNG files when the layout changes.

## Prepare the private network

1. Run the [NetBird assignment check](../../netbird/README.md#check-a-second-tester) on the isolated pilot. For the current pilot, set all three identity variables and use `check-assignment`. Confirm the recovery owner, separate Desk 01 and Desk 02 users and the blocked control account. Start with no peers, enrollment keys, services, proxy clusters, active proxy tokens or routed networks. Preserve the controller's existing policies and the empty-pilot safeguard in `check_peers.py`.
2. Create two private Linux network namespaces named `dod-g` and `dod-b`. Bring both loopbacks up. Connect only these two namespaces with a veth pair, using `192.0.2.1/30` and `192.0.2.2/30` respectively. Supply no default route. Use private per-peer config and state under volatile storage. Keep the guest's system NetBird directories unchanged.
3. Forward the pilot controller's loopback 18445 to the same Mac loopback port over authenticated SSH. Verify its issuer and certificate. With the Mac variable above, keep this second SSH connection running for the test. Use a new private directory for each run.

```bash
ssh -F "$HOME/.lima/dod-kiosk-check/ssh.config" -o ControlPath=none \
  -o ExitOnForwardFailure=yes -N \
  -R "$DOD_LAB_GUEST/control.sock:127.0.0.1:18445" \
  -R "$DOD_LAB_GUEST/clinic.sock:127.0.0.1:18449" \
  -R "$DOD_LAB_GUEST/broker.sock:127.0.0.1:18451" lima-dod-kiosk-check
```

4. In both namespaces forward `127.0.0.1:18445` to `control.sock` with socat. In `dod-g` also forward `127.0.0.1:18449` to `clinic.sock`. All relays pass the original TLS stream. Run them as the staging file owner with a bounded lifetime. Verify the controller with its pinned lab certificate inside each namespace.
5. Enroll two uniquely named ephemeral peers with separate, one-use setup keys, one in **DOD guests** and one in **DOD broker**. Transfer the keys over a private pipe to root-only files. Use the verified [NetBird 0.85.2 release](https://github.com/netbirdio/netbird/releases/tag/v0.85.2). Set `SSL_CERT_FILE` to the verified controller certificate. Use foreground mode with independent config and state, no DNS or route management and no inbound SSH or VNC service. Check that each peer has just its assigned group and All. Read their VPN addresses back from management and verify against `wt0`.
6. Confirm the guest can reach a test echo listener on the broker's VPN address on TCP 8445, cannot reach its listening 8444, and can still reach 8445. Confirm a WireGuard handshake. Stop both echo listeners. In `dod-b`, forward TCP 8445 on the broker VPN address only to `broker.sock`, restricting the source to the guest VPN address with a /32. Export the broker VPN IPv4 as `DOD_LAB_BROKER` on the Mac. Do not publish the clinic or broker ports.

## Exercise the login

Run the [full provider lab command](../../TESTING.md#repeat-the-module-lab), inserting `--flutter-guest` immediately before the archive. This uses a locally signed identity. Check the wrong-origin refusal, duplicate submission, replay denial, administrative 403, patient search 200 and exact audit count. The mobile sign-in and Directory permissions remain outside the test.

For a real Google check, also set the two [live Google variables](../../TESTING.md#live-google-code-exchange) and use `--live-google --flutter-guest` in that order. Check the printed certificate fingerprint independently. Open the private start URL in a fresh browser profile, complete MFA and review the native OpenEMR grant. This is the full provider permission set, including write scopes on an empty database. The guest API listener only accepts the exact capability check and test search. Wait for the result. Confirm the terminal reports one audited search, then compare the WireGuard counters and inspect `home.png` and `empty-clinic.png` in the guest staging directory. Retain only sanitized evidence from the empty clinic.

Stop the test processes and relays, close the SSH forwards and remove only this run's two peers and setup keys. Repeat the assignment check and verify zero peers and keys. Remove the namespaces, staging directories, downloaded binary and volatile credentials. Stop the VM if it was started solely for the test. The clinic removes its database and temporary keys on exit. Close the dedicated Guest window to end its Google session.

## Assigned VM and live broker

Use this variant for the **employee bookmark** test. It needs the [assigned clone and protected routes](../../TESTING.md#assigned-vm-cold-boot-and-bookmark) and an [approved Directory reader](../../access/README.md#temporary-reader-for-the-assigned-vm-test). Skip the two-peer guest driver above. The browser, broker, guest launcher and app perform their own requests.

1. Set the two live Google variables and pass `--assigned ARCHIVE MANIFEST MODULES...` to `run-lab`. The clinic only listens on Mac loopback. It installs the stock module loader, creates an empty clinic and registers the exact loopback redirect from the [deployment profile](../../pilot/SETUP.md#configure-a-site). Use `python3 -B pilot/deployment.py loopback` to inspect it. No transport fixture is installed. This mode lasts up to an hour.
2. Map `workspace.dod.localhost:18443` and `desk.dod.localhost:18443` to the private NetBird proxy via a loopback TCP forward on the test client. Preserve Host including the port. Keep the NetBird issuer on `https://localhost:18445`. Forward the isolated clinic's TLS endpoint at `https://localhost:18449` privately to the management peer and the one assigned guest. Verify the fingerprints, trust only the clinic leaf in the manager's test process and the guest's disposable Chromium profile, and keep the broker and guest VMs off the public network.
3. Privately write the approved numeric Directory ID to `provider-id` in the printed lab directory. Use the same ID with the lab's `fixture.json` clinician UUID and secret in the [broker binding](../README.md#broker-and-guest). Use `workspace-test` and the same scope manifest as the Flutter build. Never copy the fixture or Directory token to the guest. This variant expects the signed hosted domain to match the provider's primary email domain. It will refuse an alias or different domain.
4. Verify denial with the reader off and approval with it on. Stop the clone. Sign in at the workspace bookmark in a fresh Guest browser with Google MFA, choose **Open desktop** and review the native provider consent. Confirm the assigned VM started under the limited Proxmox identity. If Google reports that interaction is required, the [OpenEMR module](../oe-module-workspace-sso/README.md#confirm-an-account-when-google-needs-interaction) offers one account confirmation. The adapter relays its form and the same-origin POST to `workspace-confirm`. A denied consent never triggers this retry. The module must verify a fresh signed Google ID token against the pinned subject and email. The broker must redeem the actual guest-bound code.
5. In the provider app search once for `labtest`. Require the empty result, administrative denial and the clinician audit message. Stop the reader and confirm the lease ends. Close the Guest window. After success, create an empty `finish` file inside the lab directory to stop the clinic. Otherwise interrupt the lab or wait for timeout. Tear down the test resources and verify the pilot inventory.

## Reuse the Desk 02 lab

The [retained setup](../../pilot/SETUP.md) supersedes the manual forwards and temporary reader below for daily use. Its wake token is scoped to VM 2102 without a scheduled expiry. The separate read-only Directory grant renews on the manager. Do not overlay a temporary grant or replace the retained services to repeat an offline regression.

Start with the existing private manager on the pilot Mac. Check `limactl list` and, when running, `limactl shell --workdir=/tmp dod-desk02 -- sudo -n qm list`. Keep template 9200 stopped and retain VM 2102. The machine is enrolled and contains private keys. Do not copy it to another tester.

**Choose the smallest check.** Run `sso/module-tests/replay-pilot --check` to verify the private kit. Use `--current` to run today's module with those inputs and a test Google transport, or `--module` for the original baseline. Neither requires a Directory grant. The live procedure below is only needed for a new assigned clinic session.

The current Google-only replay runs the retained [clinic adapter](../../pilot/clinic.py) between the broker and the disposable OpenEMR instance. It uses the original S256 challenge from the broker, the module's Google confirmation and the returned verifier during code redemption. The provider replay also checks the synthetic search and denial of the administrative read. Google responses, network transport and Directory approval are fixtures in this run. The retained database, user browser and VM are untouched. Use the [employee acceptance procedure](../../pilot/SETUP.md#employee-route-acceptance) for the actual HTTPS path.

### Historical disposable manager only

1. For an isolated reproduction with the online-only reader, reconnect the private SSH forwards for the pilot controller on 18445 and clinic on 18449, including the manager-to-guest loopback forwards. Check the host has no unintended Lima listeners. Verify plain mode, private API listeners and enrolled peer addresses. The original disposable wake token lasted one day. Confirm `wt0` and the broker and guest certificates again.
2. Set `DOD_LAB_EMAIL` to the approved primary tester address and `DOD_LAB_GOOGLE_WEB` to the absolute private clinic client path. With the module prerequisites on PATH, run `sso/module-tests/replay-pilot --assigned`. This uses the current module and reads the installed deployment profile. It creates a separate empty database, links only the synthetic clinician and selects `https://desk02.dod.localhost:18443/workspace/callback`. Keep the printed lab path private. A new clinic always has a new TLS leaf and client secret.
3. On the manager, install the verified leaf as `/run/dod-clinic.crt`, set `SSL_CERT_FILE` for the broker only, and install that leaf in the guest's disposable Chromium profile. Use the [temporary reader](../../access/README.md#temporary-reader-for-the-assigned-vm-test) service overrides. Install the matching profile, `pilot/deployment.py` and `access/pilot_bind.py` on the isolated manager. The root SSH alias `desk02` must pin the guest key. Use a root-owned mode 0700 directory `/run/dod-pilot` with a mode 0600 `handoff.json` containing only `{"server":"https://localhost:18449","bindings":{}}`. Point the broker handoff credential at this path. Verify denial with the reader off.
4. On the Mac set `LAB` to the printed clinic path and `DESK` to the private mode 0700 Desk 02 directory. Its `manager_hosts` must contain the independently verified SSH key with the alias `dod-desk02`. Run `python3 -B sso/module-tests/bind-assigned --check "$LAB" "$DESK"` to compare the guest, manager and clinic without contacting Google. A live grant or existing binding stops a second setup.
5. Only with approval for the [read-only Directory scope](https://developers.google.com/workspace/admin/directory/reference/rest/v1/users/get), place the separate single-callback client in `$DESK/directory.json` with mode 0600. Repeat the last command with `--authorize` and open the printed loopback URL. The script pins the approved ID and uses SSH stdin to provision the manager. Restart `dod-workspace`, then start `dod-access.timer` and `dod-access.service` for this boot. Check the timer and direct guest result. The single-assignment reader cannot test two simultaneous assignments.
6. For a browser run, route only the approved desk group through the private NetBird proxy. Check which source address reaches each backend before trusting it. If the assignment changes, recompute the guest and manager fingerprint and redo the binding. Verify refusal for the other user before opening a session. Stop the reader, confirm guest denial, remove the temporary grant and client, and retain the lab hardware and harness for the next run. Never snapshot an authenticated desktop.
