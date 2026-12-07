# Security audit — 2026-12-07

## Verified controls

- Public OTP requests never return a code; pilot retrieval is allowlisted, encrypted, short-lived, audited and separately authorized.
- JWT role checks and resource ownership protect rides, driver locations and events.
- Driver approval, suspension, location freshness and offer ownership are enforced server-side.
- PostgreSQL is private; API is intended to bind to loopback behind Caddy.
- Admin deployment verifies SSH host keys and uses least-privilege workflow permissions.
- Secrets, keystores and `.env` files are ignored. Security CI audits Python/Node dependencies and scans Git history.

## Open risks

- Pilot APKs currently use Android debug signing. Configure an authorized protected keystore before distribution beyond internal testing.
- Access tokens have no refresh/revocation store; shorter lifetimes and forced re-authentication are used. Refresh-token rotation is P2.
- Document upload is deliberately not implemented; accepting files without malware/type/storage controls would be unsafe.
- Production was observed serving an older backend revision; secure OTP and migration 0006 require an approved deployment.
- External SMS, crash reporting and paid monitoring are not enabled.

Never log OTPs, tokens, exact location trails or Admin keys. Rotate any secret suspected of exposure.
