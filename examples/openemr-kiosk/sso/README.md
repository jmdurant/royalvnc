# Google Workspace sign-in for an assigned OpenEMR desktop

**Isolated demo only. Disabled by default.** Start from the [NetBird pilot](../netbird/README.md), [assigned VM](../proxmox/workspace.md) and [Google directory checks](../access/README.md). Use synthetic staff and records. Keep the existing OpenEMR installation, Google registrations and VPN policies unchanged until the test deployment is reviewed.

The [live clinic test](../TESTING.md#live-google-sign-in-to-flutter-over-netbird) verified Google MFA, silent sign-in, native consent and Flutter access over a temporary NetBird route. The employee workflow below still needs a deployment test with the Directory policy and launcher active.

## What the employee sees

1. Open the workspace bookmark in the same browser profile that signed in to NetBird with Google. Choose **Open desktop**. The broker wakes the assigned VM and waits for its launcher.
2. OpenEMR asks Google to recognize that browser session. [Google's silent authorization](https://developers.google.com/identity/openid-connect/openid-connect#authenticationuriparameters) uses `prompt=none` and the assigned subject as a hint. Missing consent, the wrong account, an expired session or an isolated browser profile can prevent silent sign-in. The [staff SSO module](oe-module-workspace-sso/README.md#confirm-an-account-when-google-needs-interaction) can offer one confirmation to finish first-time Google consent or sign-in. A rejected or mismatched account stops the attempt. By default, OpenEMR asks for an authenticator code. A desktop configured to [accept recent Google MFA](oe-module-workspace-sso/README.md#google-mfa-policy) can go straight to the native scope consent screen when Google confirms recent MFA. No OpenEMR password is entered into the guest.
3. After approval the browser returns to the desktop, which starts Chromium at the Customizer mount. The provider app requests one session and opens the dashboard. A denial ends at a sign-in status screen. End the desktop and start a fresh one. A second launch cannot resume a running SSO desktop. After a dropped connection, wait for the 30-second lease to end. Unsaved work can be lost.

## What is trusted

The broker requires the designated proxy socket, exact hostname and NetBird user. It re-reads the assignment and a recent Google Directory decision with the immutable ID. The private snapshot now includes this ID. Older mode-only snapshots still support ordinary access but cannot authorize handoff. Enrollment and enforcement of two-step verification do not establish when MFA last ran. An authenticated tunnel alone does not prove a browser sign-in.

The [staff SSO module](oe-module-workspace-sso/README.md) uses a Google web OAuth client and the Google PHP library. It checks the signed ID token, state, nonce, issuer, audience, verified primary email, hosted domain and subject. OpenEMR verifies a separately pinned staff ID, UUID, linked email, account status, login configuration, lockouts and groups. The module checks the configured MFA policy. OpenEMR verifies local authenticator codes whenever required and handles consent and code issuance in both paths. Google credentials stay out of the VM. NetBird cookies remain with the viewer.

The broker is a confidential OAuth client. It retains the S256 verifier, checks state and binds the callback to a Secure HttpOnly browser cookie. The full provider code can exceed proxy limits. The selected client requests [fragment response mode](https://openid.net/specs/oauth-v2-multiple-response-types-1_0.html#ResponseModes). Only the short callback path reaches the proxy in the request line. The callback page immediately removes the fragment and posts its contents to the same origin. Treat that page, browser extensions and all services on the desk origin as trusted. Disable request-body, authorization-header, cookie and callback URL logging at each layer. Keep the OAuth redirect chain inside trusted HTTPS origins. Check intermediate response header limits with the full scope set.

The broker holds one pending transaction per assignment in one worker. It expires after five minutes, or 50 seconds after receiving the code. The Google and OpenEMR login steps have a three-minute limit. A new attempt replaces the pending attempt. After user approval the viewer binds the code to a fresh systemd invocation. Only the assigned guest IP can redeem it over the management tunnel. The broker consumes it before contacting OpenEMR. It checks the response from the configured HTTPS token endpoint for the expected staff UUID, audience, expiry and exact provider scopes. It strips ID tokens and rejects refresh tokens. OpenEMR remains the API token verifier.

The loopback listener accepts a claim from the dedicated app origin within 45 seconds of launch, subject to the original 50-second broker deadline. It checks the live invocation, viewer lease and access before and after exchange. Local software can imitate browser headers. Use a dedicated disposable VM with no other users, untrusted software, shared profile or writable application directory. Restrict guest egress to reviewed services. A browser bearer token can remain valid for up to one hour after desktop termination. Ending the VM removes the disposable profile. **Immediate OpenEMR token revocation remains open.** Test revocation independently before clinical use.

## Prepare a disposable server

Use a fresh checkout of [OpenEMR v8_6_0](https://github.com/openemr/openemr/tree/v8_6_0) with its Composer dependencies. **Choose one server integration.** Both handle the same URLs. Keep the earlier Flutter interactive Google patch for its own revision.

### Module pilot

Follow the [module instructions](oe-module-workspace-sso/README.md) and enable only the intended desk in the pilot. This path leaves core files unchanged. Run the [local module lab](../TESTING.md#stock-openemr-module-lab) before connecting a real browser.

**Google-only pilot.** Add the following fields to the assigned desk's client entry in [shared registration](#shared-registration) when using the module. This policy needs no OpenEMR authenticator enrollment. The existing OpenEMR account and ordinary login settings stay unchanged. An absent, invalid or expired Google MFA result blocks the desktop login. Restart from a fresh Google sign-in with MFA. The [MFA policy](oe-module-workspace-sso/README.md#google-mfa-policy) explains the window and consent checks.

```json
{
  "google_mfa": "google_only",
  "google_mfa_max_age_seconds": 300
}
```

**Local authenticator policies only.** Omit both fields to always challenge with TOTP. To allow a local fallback when Google MFA expires, set `google_mfa` to `accept_recent` and omit the age override. Enrollment changes ordinary OpenEMR login for that account. Use a dedicated synthetic staff account if others rely on the shared demo login.

On the Alienware local demo, the operator can open the private login from a terminal on that workstation's desktop.

```sh
google-chrome --user-data-dir="$HOME/.cache/practice-stack-admin-browser" \
  --host-resolver-rules="MAP openemr.localhost 127.0.0.2" https://openemr.localhost
```

Sign in as the chosen staff user. In the profile menu select **MFA Management → Add New… → TOTP Key**. Confirm the password and complete enrollment with the user's authenticator. Keep the QR code, secret and codes private. Check ordinary login before trying the workspace.

### Fallback patch

Use the [original patch](openemr-8.6-workspace.patch) on a separate checkout if comparing the two integrations. This variant hooks into the native provider login and MFA flow. From `examples/openemr-kiosk`, with `OPENEMR` pointing to the disposable checkout, run

```sh
patch="$PWD/sso/openemr-8.6-workspace.patch"
git -C "$OPENEMR" apply --check "$patch"
git -C "$OPENEMR" apply "$patch"
php sso/check-openemr.php "$OPENEMR"
```

### Shared registration

- Configure a trusted HTTPS installation URL for the default site and verify OpenEMR's Google sign-in setting and ordinary web client ID. For the module, register a dedicated web client in that same Google project. Set `OPENEMR_DESKTOP_GOOGLE_CLIENT_ID` and `OPENEMR_DESKTOP_GOOGLE_SECRET` for PHP only. Use the exact issuer path with `/workspace-return` appended, for example `https://clinic.invalid/openemr/oauth2/default/workspace-return` with a valid demo hostname substituted. Keep the Google secret separate from NetBird, Flutter and the broker.
- Omitting the desktop client ID preserves the earlier module behavior of using the ordinary OpenEMR client. A blank override, identical client ID or mismatched project is refused. The older core patch still uses the ordinary client. Leave it off for the [live Google lab](../TESTING.md#live-google-code-exchange).
- Use a separate approved OpenEMR private client per assigned desk. Register `application_type=private`, grant type `authorization_code` only, and a single redirect `https://desk.example.invalid/workspace/callback`. Approve only the selected Flutter release's `assets/config/oauth-client-profiles.json` provider scopes, omitting `offline_access`. Confirm each resource is supported by this server. Do not edit client tables or reuse a patient, native, or backend service registration.
- Set `OPENEMR_DESKTOP_CLIENTS` privately for PHP. A synthetic entry follows. The key is the OpenEMR client ID. Record the actual Google subject, verified primary email and hosted domain from the approved account. Pin the existing staff row independently. Addresses in two domains require administrator review even within one Workspace organization. Never infer a match from domain or username.

```json
{
  "demo-provider": {
    "callback": "https://desk.example.invalid/workspace/callback",
    "google_id": "123456789",
    "email": "demo@example.invalid",
    "hd": "example.invalid",
    "staff_id": 12,
    "staff_email": "demo@alias.invalid",
    "uuid": "b04bef14-0627-42dc-826b-f2bb60e6403c"
  }
}
```

## Broker and guest

1. Follow the directory-mode installation on both peers. Use the Google policy. Install the updated broker, directory reader and launcher on idle peers. Keep one Gunicorn broker worker. Keep `/guest-access` and `/guest-handoff` on the direct management link. Preserve `/workspace` prefix stripping, browser SSO, cookies, origin and response headers including `X-DOD-Signin`. The employee browser must be able to reach the OpenEMR authorization pages. Test DNS, trusted certificates and the browser session on the actual phone.
2. Put the same provider manifest in `/etc/dod-workspace/oauth-client-profiles.json`. Privately provision root-owned mode 0600 `/etc/dod-workspace/handoff.json` with the exact installation URL without a trailing slash. Replace the example fingerprint with the assigned guest's [64-character asset fingerprint](../access/README.md) and substitute the reviewed values. The OpenEMR client secret belongs only on the manager.

```json
{
  "server": "https://clinic.invalid/openemr",
  "bindings": {
    "0000000000000000000000000000000000000000000000000000000000000000": {
      "google_id": "123456789",
      "uuid": "b04bef14-0627-42dc-826b-f2bb60e6403c",
      "client_id": "demo-provider",
      "secret": "replace-privately"
    }
  }
}
```

3. On the manager install the [systemd drop-in](manager.conf) as `/etc/systemd/system/dod-workspace.service.d/handoff.conf`. Run `sudo systemctl daemon-reload`, `sudo systemctl start dod-access.service` and `sudo systemctl restart dod-workspace.service`. Check service health without printing credentials.
4. Build the [saved provider profile](../README.md#stage-a-provider-build-from-build-customizer) from the Flutter branch `codex/kiosk-wasm` containing `lib/services/desktop_login.dart`. The deployment settings must lock the intended HTTPS server and enable PKCE, Google and the provider role with Firebase off. For the pilot, pass the assigned broker registration's **ID only**. From the kiosk directory run

```sh
export OAUTH_WEB_CLIENT_ID=demo-provider
bash "$project/scripts/build_with_oauth.sh" --project "$project" --platform web --strict-tls \
    --profile "$project/ci/profiles/desktop_on_demand_provider_web.json"
./stage-provider-web "$project/build/web" /tmp/dod-web --handoff \
    --package com.developmentalondemand.openemr.provider \
    --server https://clinic.invalid/openemr --client "$OAUTH_WEB_CLIENT_ID"
```

5. Copy the whole staged tree including the marker to a fresh root-owned `/srv/dod-web`. The temporary pilot requires a build for each distinct client ID. Set `DOD_HANDOFF=1`, `DOD_MEDIA=browser` and the printed `DOD_URL` in `/etc/dod-kiosk/config`. Restart `dod-launch.service`. Only the launcher should start the kiosk. Leave port 8766 on loopback. The marker selects a script policy that blocks the Google web plugin's external script in the VM. Verify video, Wasm and the JavaScript fallback before relying on this policy.

### Check the deployment before admitting a viewer

Deploy the broker and launcher together while the desktop is idle. On a handoff-enabled broker, the Directory subject must match the OpenEMR binding for the exact assignment at entry, wake, readiness and renewal. The broker checks again after waiting for another wake request and after contacting the provider. A mode-only approval cannot start an SSO desktop.

The launcher reads the selected mount's staged `assets/assets/config.json` and `.dod-handoff` marker at startup. It sends the public server URL and client ID to the broker over the direct guest access link. A matching broker must confirm the registration with `X-DOD-Signin: 1` on its 204 response. Different registration, mixed SSO modes or an older broker without that confirmation prevent the guest from starting a session. Restart the launcher after replacing the release. This check does not establish that the clinic has enabled its OAuth registration or that it accepts the guest API origin.

## Acceptance and rollback

Repeat [the local checks](../TESTING.md#assigned-desktop-sso) and test two different synthetic employees. Confirm fresh Google approval and silent return, the selected desk's MFA policy, cancelled consent, exact staff UUID in the server audit log and an authorized read-only provider API request. Reject wrong employee, stale Google cookie, removed mapping, stale directory snapshot, client rotation, missing scope, second browser and second redemption. Verify the end of the desktop, loss of VPN, API-token expiry and emergency revocation. Never retain browser traces with credentials.

To roll back, drain and stop the pilot desktop, revoke issued tokens and disable the dedicated client. Remove the broker drop-in, reload systemd and restart the broker. Remove the handoff flag, restore the prior guest release and URL together and restart the launcher. Disable the module or restore the stock image if testing the patch. Remove the desktop-only PHP settings, reload PHP workers and remove only the pilot callback from the Google client. Verify the original login and existing access policy.
