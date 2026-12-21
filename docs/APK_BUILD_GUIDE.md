# Android APK build and installation

Run the **Android pilot release APKs** workflow manually. Leave `publish_release` off for ordinary tests. It builds both apps with `API_BASE_URL=https://api.manojbusinesssolutions.in`, runs analysis/tests, uploads `NammaRide-Customer.apk` and `NammaRide-Driver.apk`, and supplies SHA-256 files.

Download from the workflow run's **Artifacts** section (`namma-ride-customer-apk`, `namma-ride-driver-apk`). Verify with `sha256sum -c <file>.sha256`, transfer to a test phone, allow installation from the chosen file manager, and install. The backend must be reachable over HTTPS.

The current pilot builds are release-mode binaries signed with the standard debug key. They are installable for internal testing but are not Play Store/release-signing ready. Do not store a keystore in Git. A repository/environment secret based signing design requires an authorized keystore owner and rotation/recovery procedure.

Production signing is prepared in the separate [protected signing workflow](ANDROID_PRODUCTION_SIGNING.md). It requires authorised keys, approved fingerprints and the protected production-android environment. Testing builds continue to use explicit testing mode.
