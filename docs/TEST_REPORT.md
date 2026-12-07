# Test report

This file records evidence from the pilot-readiness branch. Update it with immutable workflow URLs before merge.

## Baseline audit (2026-12-07)

- All pull requests #1–#9 were merged; no open issues or pull requests were found.
- The latest Admin deployment workflow had succeeded.
- No current GitHub Release or downloadable APK artifact existed; older artifacts had expired.
- Production Admin and `/health/ready` responded over HTTPS.
- Production Pilot OTP Admin token route returned 404, proving the deployed backend was older than `main`.

## Required verification

Backend: Ruff, Pytest, Alembic upgrade/downgrade, database check, concurrency check. Flutter: format, analyze, test, two APK builds and SHA-256 verification. Admin: clean install and production build. Infrastructure: Compose config, HTTPS, CORS, backup archive and isolated restore. Physical device results must be recorded separately; none are claimed here.

## Branch results (2026-12-07)

- Backend Ruff: passed. Pytest: **25 passed**, one upstream Starlette/httpx deprecation warning.
- Customer: format and analyze passed; widget tests **2 passed**.
- Driver: format and analyze passed; widget tests **2 passed**.
- React Admin: `npm ci` and production build passed (28 modules).
- Workflow YAML: all four workflow files parsed successfully.
- Production read-only probes: API readiness and Admin HTML passed over HTTPS. Secure Pilot OTP Admin route returned 404 because production is behind `main`.
- Local APK build was blocked because this runner has no Android SDK. GitHub Actions run [47845741223](https://github.com/manoj-7-max/Namma-ride/actions/runs/47845741223) subsequently built both release-mode pilot APKs, ran both mobile suites, generated SHA-256 files and uploaded both artifacts successfully.
- Local Alembic/PostgreSQL was blocked by runner disk exhaustion. GitHub Actions run [47845726046](https://github.com/manoj-7-max/Namma-ride/actions/runs/47845726046) passed upgrade, database/concurrency checks, downgrade and re-upgrade against PostgreSQL 16.
- Compose validation: **blocked locally** by the pre-existing incomplete ignored `.env`; production secrets were not inspected or changed.
- Security run [47845741322](https://github.com/manoj-7-max/Namma-ride/actions/runs/47845741322) passed pip-audit, npm audit and Gitleaks after upgrading the vulnerable Pytest constraint.
