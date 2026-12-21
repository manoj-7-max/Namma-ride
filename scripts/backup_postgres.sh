#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

backup_root="${BACKUP_ROOT:-/var/backups/namma-ride}"
retention_days="${BACKUP_RETENTION_DAYS:-14}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"

[[ "$retention_days" =~ ^[1-9][0-9]{0,3}$ ]] || { echo 'BACKUP_RETENTION_DAYS must be 1–9999.' >&2; exit 2; }
[[ "$backup_root" == /* && "$backup_root" != / ]] || { echo 'Choose an absolute backup directory.' >&2; exit 2; }
install -d -m 700 -- "$backup_root"
backup_root="$(realpath -e -- "$backup_root")"
destination="$backup_root/namma-ride-$timestamp.dump"
exec 9>"$backup_root/.backup.lock"
flock -n 9
test ! -e "$destination"
temporary="$(mktemp "$backup_root/.dump-XXXXXXXX")"
trap 'rm -f -- "$temporary" "$temporary.sha256"' EXIT
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$temporary"
test -s "$temporary"
docker compose exec -T db pg_restore --list < "$temporary" >/dev/null
hash="$(sha256sum "$temporary")"
printf '%s  %s\n' "${hash%% *}" "$destination" > "$temporary.sha256"
mv -- "$temporary" "$destination"
mv -- "$temporary.sha256" "$destination.sha256"
find "$backup_root" -maxdepth 1 -type f -name 'namma-ride-*.dump*' -mtime "+$retention_days" -delete
printf 'Backup created and checksummed: %s\n' "$destination"
