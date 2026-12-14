# Dispatch and contact phone rollout

1. Review and approve PR #13 before integrating PR #17 into main. Confirm Alembic has one head and the chain is 0007 → 0008 → 0009. The integration already contains the original 0008 commit. Do not generate a second revision for it.
2. On EC2, record the running backend image ID, deployed commit and Alembic revision. Take a fresh PostgreSQL custom-format dump in restricted storage using the backup runbook. Check the checksum and restore into a separate test database. Compare user and ride totals and verify existing email and legacy phone test accounts in the test environment.
3. With deployment approval, build the reviewed image. Confirm its Alembic head is 0009. Apply the migration once with the approved Compose configuration, then recreate the backend. Verify readiness, current revision, email OTP, new registrations, and driver matching. Keep the existing database volume.
4. Deploy the Admin through its approved workflow. Check sign-in, driver approval, contact numbers and ride views. Build both APKs from the approved commit and verify their SHA-256 files. Complete the two-phone checklist before pilot expansion.
5. If the application needs rollback, redeploy the recorded image and check readiness. Revert the Admin release separately if needed. Keep the wider ride status column and additive contact columns where compatible. Narrowing the ride status column can fail when a longer status exists. Dropping contact columns loses collected data. Use a database restore only with separate approval and an assessment of writes since the backup.

See [database backup](DATABASE_BACKUP.md), [production deployment](PRODUCTION_DEPLOYMENT.md), and [physical device testing](PHYSICAL_DEVICE_TESTING.md).
