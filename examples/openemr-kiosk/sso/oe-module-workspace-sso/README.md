# Workspace SSO for OpenEMR 8.6

This staff-only pilot connects the [assigned desktop broker](../README.md) to stock OpenEMR `v8_6_0`. It follows the [OpenEMR custom module skeleton](https://github.com/openemr/oe-module-custom-skeleton) for packaging and the [patient MFA module](https://github.com/jmdurant/app-flutter-openemr/blob/809dffef/oe-module-patient-mfa/src/Bootstrap.php#L53-L59) for the timing of the OAuth listener. It uses OpenEMR's installed libraries. Patient MFA is independent.

## What a staff member does

1. Open the assigned desktop in the browser profile used for NetBird and Google. With an existing Google session and prior consent, Google can recognize the assigned account silently. If Google needs interaction, the module offers **Continue with Google** once. Use the same account. Denying consent ends the attempt.
2. On a Google-only desk, recent Google MFA leads to OpenEMR permission review. If Google cannot confirm recent MFA, sign in to Google again with MFA and restart from the assigned desktop. Other policies can ask for an OpenEMR authenticator code. Review and approve the OpenEMR permissions.
3. The broker can now exchange the code once for the assigned Flutter guest. Google credentials stay in the viewer and on the authorization server. The guest gets a short-lived OpenEMR access token. It has no refresh token.

The module replaces the OpenEMR password step for the desk. A VPN connection alone grants no OpenEMR access. Local lockouts still apply. Google approval never resets a local MFA failure counter.

## Confirm an account when Google needs interaction

Keep the authorization and callback paths under the same trusted HTTPS origin and installation prefix. Route GET `/oauth2/default/workspace-authorize`, GET `/oauth2/default/workspace-return` and POST `/oauth2/default/workspace-confirm` to the enabled module. Preserve the native OpenEMR session cookie and normal consent endpoints. The Google client registers only the return path for each approved origin. The confirmation form posts to the clinic. Its 303 response sends the browser to Google. Allow that destination in the form action policy.

The first Google request still uses `prompt=none`. Only a matching state and one of `consent_required`, `login_required`, `interaction_required` or `account_selection_required` can produce the confirmation form. The module accepts a single CSRF-protected POST, rotates the session, generates a new Google state, nonce and S256 verifier and preserves the original three-minute deadline and broker challenge. Google chooses the required interaction. A cancelled, mismatched, expired or repeated response ends the attempt. Confirmation does not satisfy MFA or approve OpenEMR permissions.

Run `sso/module-tests/replay-pilot --current` from the kiosk directory with the [saved inputs](../../PILOT-PLAN.md#keep-the-harness-between-runs). Verify the confirmation and Google-only broker results. For the live retest use a fresh Google session and then an already authorized session. Confirm the correct account, native consent and exactly one broker redemption. Check cancellation and a mismatched account separately.

## Staff directory for assignment review

The [operator launcher](../../pilot/EMPLOYEES.md#review-assignments-on-the-mac) runs `bin/staff-directory.php` locally over the retained clinic's database socket. This CLI helper uses the enabled module and OpenEMR services. It adds no HTTP endpoint or core patch. Treat its output as private staff data.

`StaffDirectory::linked()` returns the staff UUID, linked Google address, direct ACL group titles and provider authorization flag. It skips inactive, incomplete, non-staff and ambiguous links, counting inactive duplicates when checking uniqueness. It stops above 500 linked records so an incomplete list cannot be mistaken for the full directory. The operator separately checks Google eligibility. Group membership alone never signs a user in or grants access.

## Google MFA policy

Set `google_mfa` inside an individual client entry in [OPENEMR_DESKTOP_CLIENTS](../README.md#shared-registration). Reload the PHP workers after a change. In-progress attempts with a different binding are refused. The setting has no effect on standard OpenEMR sign-in or on the separate fallback patch.

| Value | Google request | OpenEMR prompt |
| --- | --- | --- |
| `off` or omitted | Ordinary identity claims | Always ask for TOTP |
| `observe` | Also request `amr` and `auth_time` | Record the decision and always ask for TOTP |
| `accept_recent` | Same as observe | Skip TOTP only for a verified, recent Google MFA event |
| `google_only` | Same as observe | Require verified recent Google MFA. Refuse access when it is unavailable. Never offer local TOTP. |

**Enrollment.** Only `google_only` allows a staff user with zero OpenEMR authenticators. Other modes require at least one enrolled TOTP authenticator. All modes reject malformed registrations and unsupported factor types, recheck enrollment changes during consent and preserve the normal OpenEMR login settings.

The [Google security bundle](https://developers.google.com/identity/siwg/security-bundle) describes the sign-in to Google in this browser. A recent NetBird login or a freshly issued ID token can reuse a much older Google session. The module requires the signed `amr` list to include the literal `mfa` and a positive integer `auth_time` at or before token issuance. The default window is **five minutes**. A Google-only client may set `google_mfa_max_age_seconds` to an integer from 1 through 3600. This pilot limit is a local policy choice. Other modes reject the override. Changes to either setting invalidate in-progress attempts.

The earlier of the Google token expiry and the MFA deadline applies at callback, when displaying consent and when approving it. At the cutoff the evidence is stale. The separate three-minute authorization timeout still applies. These timers do not shorten an issued OpenEMR token. Missing, malformed, stale or future evidence means denial on a Google-only desk. With `accept_recent`, the same conditions require local TOTP and a fresh permission review. Invalid signatures, identity mismatches and rejected Google requests always stop the attempt. Cancellation still cancels.

Google does not offer a way for this app to force a fresh Google Account authentication. Reopening the same link can reuse the same stale session. Use a fresh sign-in with MFA before restarting the flow. A shared demo user can keep its existing ordinary login unchanged. Assess the security of that separate entry point before deploying employee access.

### Verify with a live Google client

1. Identify the project for the web client configured in OpenEMR. The NetBird client can belong to a different project. Review [Google's prerequisites](https://developers.google.com/identity/siwg/security-bundle) and the project's publishing and verification status. Google documents a published, verified app. For an internal Workspace audience the console may say verification is unnecessary. Confirm actual claim delivery with test accounts before relying on either claim. Keep the audience unchanged.
2. With project-owner approval, enable **Session age claims** and **Authentication strength claims** in Google Auth Platform under **Settings → Advanced Settings**. Both switches are project-wide. Register the exact HTTPS callback on the intended demo web client and complete first-time consent. Keep credentials outside the repo.
3. Check fresh and stale evidence with the [loopback observer](#check-claim-delivery-without-staff-access). It needs no local enrollment. If testing an account with TOTP, you can also use `"google_mfa": "observe"` in the web mapping to verify the staff audit log and local challenge.
4. Set `"google_mfa": "google_only"` for the assigned desk and reload the pilot workers. Use the same browser for Google MFA, NetBird and desktop launch. Verify that recent MFA leads to permission review, stale or absent evidence ends with 403, and a different account is denied. Check staff audit attribution and test expiry while reviewing consent. Choose `accept_recent` instead only for a desk with an enrolled local fallback. Disable the dedicated client to stop new grants and revoke outstanding tokens separately.

### Check claim delivery without staff access

The [loopback observer](../observe-google) is an independent first check for the Alienware demo. It uses the installed module's Google MFA policy from a CLI process with `OPENEMR_WORKSPACE_SSO=observe`. The normal PHP workers keep the pilot disabled. The observer cannot sign in a staff user, issue an OpenEMR token or approve a NetBird peer. It does not need to read a patient or staff record.

Use a separate, internal Google web client from the same project, **DesktopOnDemand OpenEMR observation**, with only `http://localhost:18446/workspace-return` as its redirect and no JavaScript origins. The probe uses Google's [ID token response](https://developers.google.com/identity/siwg/security-bundle) with a form POST. The desktop flow still requires a confidential client, HTTPS redirect and PKCE. Do not use this loopback registration for desktop access.

From `examples/openemr-kiosk` on the Mac, set `OBSERVATION_CLIENT_ID` to the observer's public client ID and `WORKSPACE_EMAIL` to the expected primary Workspace address. Check that address against the intended staff user's Google sign-in field separately. The observer only verifies the supplied address. Check Tailscale SSH access to the demo.

For a fresh session, run the following command and open its one-use URL in a new, isolated Chrome session. Click **Start Google sign-in** within 15 minutes. The local page waits for a user click before opening SSH and starting the five-minute check. Start from this URL so Google can handle authentication and any first-use consent together. Leave the window open until both results appear.

```sh
sso/observe-google --repeat-silently "$OBSERVATION_CLIENT_ID" "$WORKSPACE_EMAIL"
```

Only a verified first response triggers the silent request. The second request needs the same browser cookie and uses a new verifier process, state, nonce and cookie. Each result is independent. A successful command means both responses verified. Check the two decisions for MFA evidence. A Google interaction or consent error provides no MFA decision.

To run the checks separately, open each URL in turn in the same Chrome profile.

```sh
sso/observe-google "$OBSERVATION_CLIENT_ID" "$WORKSPACE_EMAIL"
sso/observe-google --silent "$OBSERVATION_CLIENT_ID" "$WORKSPACE_EMAIL"
```

The first request allows consent for `openid email`. The second uses `prompt=none`. The local receiver accepts each browser-bound response on IPv4 loopback for under five minutes. It checks the host, one-use cookie and state. An opaque origin requires a cross-site document navigation. The ID token moves over Tailscale SSH to the installed CLI's standard input. The verifier checks Google's signature, issuer, audience, expected verified email, Workspace domain presence, nonce and time bounds. It prints only presence flags and the decision. No client secret is needed. Do not retain browser traces, authorization URLs or tokens.

To test fresh MFA, use a separate browser profile and complete a Google sign-in that actually challenges for a second factor. Repeat silently in that profile within five minutes. The expected result is `observed recent MFA`. A reused session may return both claims and still report `no MFA confirmation`. This observation cannot authorize omitting the OpenEMR challenge for another user or an existing browser session.

To check expiry, keep that browser session open. Wait more than five minutes after both checks report `observed recent MFA`, then run the `--silent` command again. Open the new URL in the same profile without signing in again. Expect a verified response with `stale evidence`. A timeout, rejected callback or Google prompt gives no evidence about expiry. Start a new check instead of reloading or resubmitting a callback.

## Try it on an isolated demo

Run the [disposable lab](../../TESTING.md#stock-openemr-module-lab) first. Use a fresh, unpatched copy of OpenEMR 8.6, a synthetic staff user and the default site. The [fallback patch](../openemr-8.6-workspace.patch) implements the same endpoints and must stay off this server.

1. Start in `examples/openemr-kiosk`. Set `OPENEMR` to the disposable checkout. Run as its non-root owner. Copy only the module directory. Keep the lab, fixture transport and secrets outside the document root. Discovery registers **all** newly found modules on this site, including hidden directories. Compare the registered list against both module trees with hidden files shown before running it. Use a clean demo with no other unregistered folders.

   ```sh
   dest="${OPENEMR:?}/interface/modules/custom_modules/oe-module-workspace-sso"
   test ! -e "$dest" && cp -R sso/oe-module-workspace-sso "$dest"
   cd "$OPENEMR"
   php bin/console openemr:zfc-module --site=default --modaction=discover
   php bin/console openemr:zfc-module --site=default --modaction=list
   ```

2. Install and enable the named module. No new tables or separate Composer install are required.

   ```sh
   php bin/console openemr:zfc-module --site=default --modname=oe-module-workspace-sso --modaction=install
   php bin/console openemr:zfc-module --site=default --modname=oe-module-workspace-sso --modaction=enable
   ```

3. Follow [shared registration](../README.md#shared-registration). Enable the APIs needed by the selected profile. Leave EHR launch and consent skipping off. Use the public HTTPS **origin** for OpenEMR's `site_addr_oath`. OpenEMR adds its installation path. The browser host, scheme and path must agree with that URL. Verify proxy handling of cookies, headers, log redaction and callbacks.
4. Choose the desk's MFA policy. Enroll a local authenticator only if that policy requires it. Check staff active status, login, access groups, linked Google sign-in address and UUID. Review each pairing between Google's stable subject and the staff ID independently, including when two email domains share an organization.
5. Make `OPENEMR_DESKTOP_CLIENTS`, `OPENEMR_DESKTOP_GOOGLE_SECRET` and `OPENEMR_WORKSPACE_SSO=pilot` available only to the intended PHP workers. Reload them. Complete [broker and guest setup](../README.md#broker-and-guest). Test with two synthetic employees before trusting the assignment.

To disable, first drain the desktop, revoke issued tokens and disable the dedicated OAuth client. Run the command below and complete [rollback](../README.md#acceptance-and-rollback). Removing the switch alone leaves the ordinary OpenEMR login available to enabled clients.

```sh
php bin/console openemr:zfc-module --site=default --modname=oe-module-workspace-sso --modaction=disable
```

## Where this depends on OpenEMR

- At `MODULES_LOADED`, the module handles only the default site's OAuth front controller. The dedicated start route submits the request to the native authorization validator. It requires a confidential staff client, exact redirect and scopes, S256 PKCE and fragment response mode. No SMART EHR launch context is required.
- On the native redirect to provider login, the module starts a second authorization request to Google with its own PKCE verifier, state and nonce. It validates the signed identity and rechecks the staff mapping and enrollment through consent. The pending request expires after three minutes.
- When a local challenge is required, the module renders the TOTP form and calls OpenEMR's `MfaUtils`. It checks the native MFA lockout and records failures. Some password and IP lockout checks are private in core. The module conservatively refuses accounts or addresses at their thresholds without aging or clearing those counters. Review this policy before deployment.
- `ConsentSession` supplies the staff identity only while OpenEMR displays consent and handles the decision. The pending browser session is never given a reusable logged-in identity. OpenEMR stores its own authorization grant, checks consent and issues the code and token. Remembering the grant is disabled. The module moves the callback parameters into the fragment for the existing broker.
- The response status, session fields and event order are version-specific. Re-run both lab profiles after changes to OpenEMR or other auth modules. Check revocation, role restrictions, audit attribution and browser cookie behavior on the real deployment. The local tests do not establish production readiness.
