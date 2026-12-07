#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

backup_root="${BACKUP_ROOT:-/var/backups/namma-ride}"
retention_days="${BACKUP_RETENTION_DAYS:-14}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
destination="$backup_root/namma-ride-$timestamp.dump"

[[ "$retention_days" =~ ^[0-9]+$ ]] || { echo 'BACKUP_RETENTION_DAYS must be an integer.' >&2; exit 2; }
install -d -m 700 "$backup_root"
docker compose exec -T db pg_dump -U "${POSTGRES_USER:?}" -d "${POSTGRES_DB:?}" -Fc > "$destination"
test -s "$destination"
sha256sum "$destination" > "$destination.sha256"
find "$backup_root" -type f -name 'namma-ride-*.dump*' -mtime "+$retention_days" -delete
printf 'Backup created and checksummed: %s\n' "$destination"
