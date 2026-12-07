# Pilot readiness completion report

Status date: 2026-12-07. Branch: `production/pilot-readiness`.

## Repository audit

| Area | Status | Evidence / gap |
|---|---|---|
| Phase 2/3 auth, rides, dispatch, GPS, SSE | COMPLETED AND VERIFIED | Automated backend tests pass; row locking, offer ownership and location access checks are present. |
| Secure pilot OTP code on `main` | COMPLETED AND VERIFIED | Security tests exist; public endpoint does not return codes. |
| Secure pilot OTP in production | BLOCKED | Read-only production probe returned 404; approved backend build/migration is required. |
| Admin deployment automation | COMPLETED AND VERIFIED | Atomic releases, host verification, lock, rollback and HTTPS/CORS health checks; latest audited run succeeded. |
| Production API/Admin availability | COMPLETED AND VERIFIED | HTTPS readiness and Admin HTML probes passed on 2026-12-07. |
| Current downloadable APKs | COMPLETED AND VERIFIED | GitHub Actions run 47845741223 built and uploaded separate Customer/Driver artifacts with checksums; expires 2026-12-21. |
| Android signing | IMPLEMENTED BUT NOT VERIFIED | Pilot release-mode APKs use debug signing; protected release keystore not authorized/configured. |
| Payments/public operations | COMPLETED AND VERIFIED | Disabled; no payment processor exists. Bike is labelled demo-only. |

## Implemented on this branch

- Server-authoritative category fares and estimate endpoint for Auto, Car and demo-only Bike.
- Payment status explicitly disabled; completed-ride customer rating API with ownership/state validation.
- Customer vehicle selection, server estimate, payment label and rating action; driver category display.
- APK naming, checksums and explicit opt-in prerelease publishing.
- Dependency/secret CI, backup/checksum tools and operational/legal-review documentation.

## Not complete

Document upload, push notifications, route search/routing, production SMS, refresh-token revocation, real payments, Tamil localization, advanced Admin fare editing/charts/CSV, crash telemetry and physical-device execution are NOT STARTED or BLOCKED. They must not be represented as production-ready. File upload was intentionally excluded until safe storage, content validation and malware scanning are designed.

## Priority decision

- P0: IMPLEMENTED BUT NOT VERIFIED — code, APK and migration CI pass; approved production backend release and device verification remain.
- P1: IMPLEMENTED BUT NOT VERIFIED — core approval/GPS/matching/concurrency and backup tooling exist; restore drill and operator procedures require execution.
- P2: NOT STARTED — localization, full analytics, notifications and telemetry remain.

Pilot launch recommendation: **NO-GO** until both APK artifacts exist, migration CI passes, production runs the reviewed backend, an isolated restore and physical-device end-to-end test pass, and transport/insurance/privacy review is signed off.
