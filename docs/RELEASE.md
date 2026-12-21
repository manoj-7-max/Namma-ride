# Madurantakam release gates

Hold public operation. Registration is uncapped by account count. Keep email throttling (3 codes per address and 100 overall per 15 minutes) and confirm provider throughput before launch. Mobile number is contact data. Returning sign-in verifies email ownership only. Sessions expire and logout clears local key material. Online logout revokes the session on the API. If offline, a copied token may remain valid until expiry.

## Integration

Main contains #14–16. Start from #26 including merged #27–28. This includes #13, #17–18, #21–22 and #24–25, with #20 UI work integrated via #22 and #23 identity work reconciled via #25. Merge #19 once for customer serialization and backups. Keep one linear migration chain through 0012 (additive session revocation table). Never replay the stacked PRs over this candidate.

## Before deployment

- Obtain written transport clearance for Auto and Car, the approved area and fares. Verify each driver's licence, registration, category permit, vehicle fitness, commercial passenger and third-party insurance, expiry dates and emergency contacts before approval. Record verification and review suspension procedures.
- Confirm the actual service boundary and test [area enforcement](PILOT_SERVICE_AREA.md). Require PILOT_SERVICE_AREA, verified SMTP settings and the Admin CORS origin. Keep EXPOSE_TEST_OTP false and GOOGLE_SERVER_CLIENT_ID blank. Verify real email delivery, limits, support escalation and data retention. Confirm dispatch by authorised vehicle class before public use.
- Follow [device tests](PHYSICAL_DEVICE_TESTING.md) on both low-end and current Android devices. Test fresh install, signed upgrade, icon, denied and stale GPS, boundary crossing, logout after restart, token expiry, approval and suspension, simultaneous offers, cancellation, completion and network interruption.
- Both 0.4.2+7 pilot APKs are **testing only**. Keep existing .pilot IDs. Verify installed certificate fingerprints and version codes before upgrade. Obtain the original signing keys from the custodian or generate a separate protected upload key for a new distribution. Back up keys offline. Configure Gradle release signing from protected runner files and masked secrets in a reviewed signing job. Fail closed if missing. Never give PR jobs signing access. Verify apksigner output against approved fingerprints, rehash and test upgrades on devices. Debug certificates may differ with every build.
- With explicit approval only, follow [deployment](PRODUCTION_DEPLOYMENT.md) and [backup drills](DATABASE_BACKUP.md). Save the prior image digest and configuration. Check EC2 firewall, disk, Caddy TLS, DB health, off-host encrypted backups, alert delivery and on-call ownership. Stop traffic on errors, restore the known compatible previous image and config, roll back Admin via scripts/rollback_admin_remote.sh and verify readiness. Never downgrade or restore live data without a separate recovery decision.
- Investigate sustained five-minute p95 above 500 ms, errors above 1%, dispatch under 99% with available drivers, CPU over 70%, DB pool over 80% or disk under 25% free. Tune queries and pools first. Price any change against the ₹10,000 total ceiling and obtain spending approval.

## Reproduce capacity checks

Use disposable loopback PostgreSQL, random secrets, DB_HOST=127.0.0.1 and synthetic PILOT_SERVICE_AREA=12.508,79.884,8 only in staging. Create fresh rc_capacity_100, rc_capacity_500 and rc_capacity_1000 databases. For each export DB_NAME, run `alembic upgrade head` and `python scripts/check_capacity.py` from backend with dev dependencies. The local server uses port 18931. The harness seeds 10% approved drivers, authenticates synthetic clients, exercises nearby search, estimates, booking, dispatch and status changes. It reads assignment IDs directly. This excludes OTP delivery, real devices, SSE load, driver polling and internet latency.
