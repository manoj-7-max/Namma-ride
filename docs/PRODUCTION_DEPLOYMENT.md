# Production deployment

Production changes require an approved GitHub environment and must not be run from a developer laptop.

## Current topology

- Caddy terminates HTTPS. PostgreSQL has no published port and FastAPI binds to loopback.
- Admin: `https://adminnammaride.manojbusinesssolutions.in`
- API: `https://api.manojbusinesssolutions.in`
- `EXPOSE_TEST_OTP=false` is mandatory. Never place secrets in Git or workflow inputs.

## Backend release procedure

1. Take and verify a database backup using `scripts/backup_postgres.sh` and `scripts/verify_postgres_backup.sh`.
2. Review `alembic current` and `alembic heads`. Test upgrade and downgrade on a restored copy.
3. Pull the approved commit, run `sudo docker compose build backend`, then `sudo docker compose run --rm backend alembic upgrade head`.
4. Recreate only the backend: `sudo docker compose up -d --no-deps --force-recreate backend`.
5. Verify `/health/live`, `/health/ready`, CORS from the Admin origin, logs, and a non-destructive authentication request.
6. Roll back the application image if health checks fail. Restore data only from a verified backup and only with explicit authorization.

The Admin workflow uses a pinned host key, a dedicated key, an atomic symlink, a deployment lock, HTTPS checks and `scripts/rollback_admin_remote.sh`. Keep `ENABLE_ADMIN_DEPLOYMENT=false` except during an approved release window.

## Required production values

Set strong, distinct secrets for database, JWT, OTP pepper, general Admin, Pilot OTP Admin and Fernet encryption. Restrict CORS to the exact Admin origin. Never expose ports 5432 or 8000 in the EC2 security group.

After approval, drain writes and verify a restore on a separate host. From a clean checkout, run `APPROVED_BACKEND_SHA=<approved-full-sha> scripts/deploy_backend.sh` for the backup, upgrade and backend replacement. Save the printed previous image ID. Keep traffic closed through authenticated checks. Never enable the Admin deployment flag during an unrelated merge.

On failure, retain logs, check schema compatibility and restore the previous environment file. Use an approved Compose override pointing backend.image to the saved rollback tag and backend.command to `uvicorn app.main:app --host 0.0.0.0 --port 8000` to avoid automatic migrations. Run `docker compose -f docker-compose.yml -f rollback.yml up -d --no-deps --no-build --force-recreate --wait backend`. Older code ignores revoked sessions. Invalidate existing JWTs before reopening traffic on a version without revocation. If incompatible, keep traffic closed and follow the separate recovery decision in DATABASE_BACKUP.md.
