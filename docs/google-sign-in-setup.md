# Enable Google sign-in for Android

Google sign-in is disabled by default. The Customer and Driver apps use Flutter's [google_sign_in
7.2.0](https://pub.dev/packages/google_sign_in/versions/7.2.0). The API follows
[Google's server validation guidance](https://developers.google.com/identity/sign-in/android/backend-auth).

1. Configure the Google Auth consent screen and test users. Create a **Web application** OAuth client ID.
   Set that same public ID as server environment variable `GOOGLE_SERVER_CLIENT_ID` and Flutter build
   flag `--dart-define=GOOGLE_SERVER_CLIENT_ID=<web-client-id>` alongside the existing
   API URL and email sign-in flags. Never put an OAuth client secret in an APK or chat.
2. Create Android OAuth clients for each exact application ID and signing certificate SHA-1.
   Pilot IDs are `in.nammaride.namma_ride_customer.pilot` and
   `in.nammaride.namma_ride_driver.pilot`. For public apps use the public application IDs and
   actual release/Play App Signing certificate, not the upload certificate. Do not use unstable
   runner-generated debug certificates for an OAuth test program.
3. Apply migration `0009 → 0010 → 0011` in staging. Use HTTPS and configure ingress request/body
   limits for the auth routes before exposing them publicly; app and backend configuration must agree.
4. First use: complete email OTP sign-in (including contact phone for a new account), then tap
   **Link Google account** within five minutes and choose the same verified email. No email match
   auto-links accounts. Later use **Continue with Google** from the corresponding Customer or Driver app.
   Existing driver approval is not changed by linking or sign-in.
5. Verify both configured Android builds on phones: cancellation, wrong account, stale session,
   correct link, correct subsequent login, role separation, logout and fallback email OTP. Confirm
   actual Google integration with test users before enabling production. Reauthenticate with email OTP, then unlink and make sure the old Google API session is rejected.

The server validates Google JWT signature, issuer, audience, expiry, issued-at and verified email.
It stores the stable Google subject, not any Google token. Login by Google does not register accounts.
To disable rollout, remove the server setting and omit the Flutter define; email OTP remains available.

## Rate limits and session revocation

Google routes enforce a 12 KiB request-body cap, five-second upload deadline, eight in-flight requests,
and fixed per-process request bounds. The server allows one Google key fetch at a time per worker,
sets a three-second Google network socket timeout, and backs off for 30 seconds after a failed refresh.
Set a shared reverse-proxy rate limit and upload/body limits across replicas; local limits do not share state.
Only trust proxy client addresses from your configured ingress. Test the shared limits in staging.

Google API sessions expire after one hour and are rejected if the linked subject was removed or its
session version changed. Unlink requires a fresh email OTP session and immediately invalidates older
Google sessions, including after relinking. Existing Google event streams recheck at the next poll.
To disable Google and reject Google sessions, clear the server client ID and restart all workers.
Increment `GOOGLE_SESSION_GENERATION` before re-enabling so pre-disable sessions cannot resume.
