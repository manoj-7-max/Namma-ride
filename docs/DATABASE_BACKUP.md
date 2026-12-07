# Database backup and recovery

Run `scripts/backup_postgres.sh` from the deployment checkout with the Compose environment loaded. Default storage is `/var/backups/namma-ride`, mode 0700, with 14-day retention. Copy encrypted backups to a restricted off-host location; local-only backup is not disaster recovery.

Verify checksum and archive structure with `scripts/verify_postgres_backup.sh FILE.dump`. Monthly, restore into a separate disposable PostgreSQL database, run migrations and record row-count/health evidence. Never restore over production during a drill.

Recovery order: declare incident, stop writes, preserve logs/current volume, select latest verified backup, provision a separate database, restore with `pg_restore`, run integrity and application checks, obtain approval, then redirect traffic. Document RPO/RTO and all decisions.
