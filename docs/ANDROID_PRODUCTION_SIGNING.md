# Protected Android signing

Both applications use version 0.4.3+8. Existing pilot application IDs remain unchanged. Production signing does not itself authorize public distribution or operation.

## Key ownership and upgrade compatibility

Use the original authorised application signing keys when an installed production application must be upgraded. Obtain the expected SHA-256 certificate fingerprints independently from the key custodian or a verified installed APK. New keys cannot update applications signed with previous keys. CI debug certificates are temporary and differ across runners. Preserve installed app data before any separately authorised reinstall. Do not generate replacement production keys just to obtain a passing build.

## GitHub configuration

Create the production-android environment with required reviewers and deployment branches restricted to main. Protect main with code review and passing checks. Store signing credentials as environment secrets. Keep production keys out of repository secrets and all pull-request jobs.

For each CUSTOMER and DRIVER prefix, configure the following environment secrets.

- PREFIX_KEYSTORE_BASE64 contains the single-line base64 encoding of the authorised keystore.
- PREFIX_STORE_PASSWORD contains its store password.
- PREFIX_KEY_ALIAS identifies the authorised signing key.
- PREFIX_KEY_PASSWORD contains its key password.

Set environment variables CUSTOMER_SIGNING_CERT_SHA256 and DRIVER_SIGNING_CERT_SHA256 to the independently approved certificate fingerprints. Accept either 64 hexadecimal characters or colon-separated bytes. Verify these values against the custodian's record before approving the job. Never paste keystores or passwords into chat, logs, workflow inputs or source control. Keep recoverable encrypted offline backups under the owner's control.

## Build and verification

After review and merge, manually dispatch Android production signing from main. The workflow checks out the triggering immutable commit and runs both apps from that revision. It checks required secrets, writes each keystore with owner-only permissions, analyzes and tests each app, builds with the production API URL and email sign-in, then verifies the certificate, package, version and manifest before uploading artifacts. Signing runs only from main in production-android. Missing inputs fail the build. Production APKs never fall back to debug signing.

Artifacts include the named APK, SHA-256 checksum and JSON identifying source revision, package, version, certificate fingerprint and APK hash. No public GitHub release is created. Retention is 14 days. Download and preserve approved artifacts in the operator's authorised archive before expiry. A successful build still needs upgrade testing on real devices.

The existing Android pilot release APKs workflow explicitly sets NAMMA_SIGNING_MODE=testing and labels its artifacts as testing builds. Its Android jobs also prove that production mode without credentials and an unspecified release signing mode fail before building a testing APK.

For a local authorised production build, supply NAMMA_SIGNING_MODE=production and NAMMA_ANDROID_KEYSTORE_PATH, NAMMA_ANDROID_STORE_PASSWORD, NAMMA_ANDROID_KEY_ALIAS and NAMMA_ANDROID_KEY_PASSWORD from a secure local environment. Run the release build and scripts/verify_android_apk.py with the approved fingerprint before distribution. Unset credentials afterwards. The shared local helper defaults explicitly to testing mode.

## Device sign-off

Verify fresh installation, application name and icon, installed package and version, certificate continuity, upgrade without data loss, login restoration, online and offline logout, permissions, approval and category matching, and the complete ride lifecycle. Record physical device model and Android version. Validate both Auto and Car using test accounts with Admin-verified categories. Avoid real passenger bookings during verification.

## Current limitation

The production keystores and approved fingerprints have not been connected to this execution environment. The protected workflow is prepared for the owner to configure and approve. Testing APKs provide no evidence of production signing or installed-app upgrade compatibility.
