# Google Workspace sign-in for an assigned OpenEMR desktop

**Isolated demo only. Disabled by default.** Start from the [NetBird pilot](../netbird/README.md), [assigned VM](../proxmox/workspace.md) and [Google directory checks](../access/README.md). Use synthetic staff and records. Keep the existing OpenEMR installation, Google registrations and VPN policies unchanged until the test deployment is reviewed.

## What the employee sees

1. Open the workspace bookmark in the same browser profile that signed in to NetBird with Google. Choose **Open desktop**. The broker wakes the assigned VM and waits for its launcher.
2. OpenEMR asks Google to recognize that browser session. [Google's silent authorization](https://developers.google.com/identity/openid-connect/openid-connect#authenticationuriparameters) uses `prompt=none` and the assigned subject as a hint. Missing consent, the wrong account, an expired session or an isolated browser profile can prevent silent sign-in. Complete first-time Google consent separately in the approved OpenEMR web client. OpenEMR can still require its own MFA and shows scope consent. No OpenEMR password is entered into the guest.
3. After approval the browser returns to the desktop, which starts Chromium at the Customizer mount. The provider app requests one session and opens the dashboard. A denial ends at a sign-in status screen. End the desktop and start a fresh one. A second launch cannot resume a running SSO desktop. After a dropped connection, wait for the 30-second lease to end. Unsaved work can be lost.

## What is trusted

The broker requires the designated proxy socket, exact hostname and NetBird user. It re-reads the assignment and a recent Google Directory decision with the immutable ID. The private snapshot now includes this ID. Older mode-only snapshots still support ordinary access but cannot authorize handoff. Enrollment and enforcement of two-step verification do not establish when MFA last ran. An authenticated tunnel alone does not prove a browser sign-in.

The [OpenEMR 8.6 patch](openemr-8.6-workspace.patch) uses a Google web OAuth client and the Google PHP library. It checks the signed ID token, state, nonce, issuer, audience, verified primary email, hosted domain and subject. OpenEMR verifies a separately pinned staff ID, UUID, linked email, account status, login configuration, lockouts and groups. The resulting OAuth user goes through the existing MFA and consent code. Google credentials stay out of the VM. NetBird cookies remain with the viewer.

The broker is a confidential OAuth client. It retains the S256 verifier, checks state and binds the callback to a Secure HttpOnly browser cookie. The full provider code can exceed proxy limits. The selected client requests [fragment response mode](https://openid.net/specs/oauth-v2-multiple-response-types-1_0.html#ResponseModes). Only the short callback path reaches the proxy in the request line. The callback page immediately removes the fragment and posts its contents to the same origin. Treat that page, browser extensions and all services on the desk origin as trusted. Disable request-body, authorization-header, cookie and callback URL logging at each layer. Keep the OAuth redirect chain inside trusted HTTPS origins. Check intermediate response header limits with the full scope set.

The broker holds one pending transaction per assignment in one worker. It expires after five minutes, or 50 seconds after receiving the code. The Google and OpenEMR login steps have a three-minute limit. A new attempt replaces the pending attempt. After user approval the viewer binds the code to a fresh systemd invocation. Only the assigned guest IP can redeem it over the management tunnel. The broker consumes it before contacting OpenEMR. It checks the response from the configured HTTPS token endpoint for the expected staff UUID, audience, expiry and exact provider scopes. It strips ID tokens and rejects refresh tokens. OpenEMR remains the API token verifier.

The loopback listener accepts a claim from the dedicated app origin within 25 seconds of launch. It checks the live invocation, viewer lease and access before and after exchange. Local software can imitate browser headers. Use a dedicated disposable VM with no other users, untrusted software, shared profile or writable application directory. Restrict guest egress to reviewed services. A browser bearer token can remain valid for up to one hour after desktop termination. Ending the VM removes the disposable profile. **Immediate OpenEMR token revocation remains open.** Test revocation independently before clinical use.

## Prepare a disposable server

Use a fresh checkout of [OpenEMR v8_6_0](https://github.com/openemr/openemr/tree/v8_6_0) with its Composer dependencies. The earlier Flutter interactive Google patch targets a different revision. Apply only this patch. From `examples/openemr-kiosk`, with `OPENEMR` pointing to the disposable checkout, run

```sh
patch="$PWD/sso/openemr-8.6-workspace.patch"
git -C "$OPENEMR" apply --check "$patch"
git -C "$OPENEMR" apply "$patch"
php sso/check-openemr.php "$OPENEMR"
```

- Configure a trusted HTTPS installation URL for the default site, enable Google sign-in and set the OpenEMR Google web client ID. Register the exact Google callback `https://clinic.invalid/openemr/oauth2/default/workspace-return` with the real demo host substituted. Set `OPENEMR_DESKTOP_GOOGLE_SECRET` for PHP only, using the secret of that client. Keep it separate from NetBird and the broker.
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
bash "$project/scripts/build_with_oauth.sh" --project "$project" --platform web \
    --profile "$project/ci/profiles/desktop_on_demand_provider_web.json"
./stage-provider-web "$project/build/web" /tmp/dod-web --handoff \
    --package com.developmentalondemand.openemr.provider \
    --server https://clinic.invalid/openemr --client "$OAUTH_WEB_CLIENT_ID"
```

5. Copy the whole staged tree including the marker to a fresh root-owned `/srv/dod-web`. The temporary pilot requires a build for each distinct client ID. Set `DOD_HANDOFF=1`, `DOD_MEDIA=browser` and the printed `DOD_URL` in `/etc/dod-kiosk/config`. Restart `dod-launch.service`. Only the launcher should start the kiosk. Leave port 8766 on loopback. The marker selects a script policy that blocks the Google web plugin's external script in the VM. Verify video, Wasm and the JavaScript fallback before relying on this policy.

## Acceptance and rollback

Repeat [the local checks](../TESTING.md#assigned-desktop-sso) and test two different synthetic employees. Confirm fresh Google approval and silent return, independent OpenEMR MFA, cancelled consent, exact staff UUID in the server audit log and an authorized read-only provider API request. Reject wrong employee, stale Google cookie, removed mapping, stale directory snapshot, client rotation, missing scope, second browser and second redemption. Verify the end of the desktop, loss of VPN, API-token expiry and emergency revocation. Never retain browser traces with credentials.

To roll back, drain and stop the pilot desktop, revoke issued tokens and disable the dedicated client. Remove the broker drop-in, reload systemd and restart the broker. Remove the handoff flag, restore the prior guest release and URL together and restart the launcher. Remove the desktop-only PHP settings, restore the stock OpenEMR image and remove only the pilot callback from the Google client. Verify the original login and existing access policy.
