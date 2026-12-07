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
5. Verify `/health`, `/health/ready`, CORS from the Admin origin, logs, and a non-destructive authentication request.
6. Roll back the application image if health checks fail. Restore data only from a verified backup and only with explicit authorization.

The Admin workflow uses a pinned host key, a dedicated key, an atomic symlink, a deployment lock, HTTPS checks and `scripts/rollback_admin_remote.sh`. Keep `ENABLE_ADMIN_DEPLOYMENT=false` except during an approved release window.

## Required production values

Set strong, distinct secrets for database, JWT, OTP pepper, general Admin, Pilot OTP Admin and Fernet encryption. Restrict CORS to the exact Admin origin. Never expose ports 5432 or 8000 in the EC2 security group.
