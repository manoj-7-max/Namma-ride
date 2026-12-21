#!/usr/bin/env bash
# Run from the approved deployment checkout during a maintenance window.
set -euo pipefail
if [[ ${APPROVED_BACKEND_SHA:-} != "$(git rev-parse HEAD)" || -n "$(git status --porcelain)" ]]; then
  echo 'Require a clean checkout and the explicitly approved full commit SHA.' >&2
  exit 1
fi
docker compose config --quiet
running=$(docker compose ps -q backend)
test -n "$running"
previous=$(docker inspect -f '{{.Image}}' "$running")
docker image tag "$previous" "namma-ride-backend:rollback-${previous#sha256:}"
echo "Previous backend image $previous"
docker compose build backend
docker compose run --no-deps --rm backend python -c '
from app.config import get_settings
s = get_settings()
if (not s.pilot_service_area or s.google_server_client_id or s.expose_test_otp
    or not all((s.smtp_host, s.smtp_username, s.smtp_password.get_secret_value()))
    or s.cors_origins != ["https://adminnammaride.manojbusinesssolutions.in"]):
    raise SystemExit("Review boundary, authentication, SMTP and CORS settings")
'
scripts/backup_postgres.sh
docker compose run --rm --no-deps backend alembic upgrade head
docker compose up -d --no-deps --no-build --force-recreate --wait --wait-timeout 120 backend
curl --fail --silent --show-error --max-time 15 https://api.manojbusinesssolutions.in/health/ready
