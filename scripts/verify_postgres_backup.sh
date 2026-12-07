#!/usr/bin/env bash
set -Eeuo pipefail

backup="${1:?Usage: verify_postgres_backup.sh /path/to/backup.dump}"
test -s "$backup"
test -s "$backup.sha256"
sha256sum --check "$backup.sha256"
pg_restore --list "$backup" >/dev/null
printf 'Backup checksum and archive structure verified: %s\n' "$backup"
