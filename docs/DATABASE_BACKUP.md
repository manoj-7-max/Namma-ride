# Database backup and recovery

The daily systemd timer in `deploy/systemd` is an installation template. Review the absolute checkout path, backup destination and retention, then install both units in `/etc/systemd/system/` during an approved operations window. Run `sudo systemctl daemon-reload`, start `namma-ride-backup.service` once, inspect its journal, and enable the timer with `sudo systemctl enable --now namma-ride-backup.timer`. A failed backup exits nonzero and appears as a failed unit. Connect that unit to the operator's alert destination before launch.

The script uses the PostgreSQL container's environment, checks the archive before publishing it and keeps backups owner-only. Run it from the deployed Compose checkout before migration. Set up encrypted off-host storage separately. CI restores the migrated test database into an isolated database and compares the migration revision and representative row counts.

Run `scripts/backup_postgres.sh` from the deployment checkout with the Compose environment loaded. Default storage is `/var/backups/namma-ride`, mode 0700, with 14-day retention. Copy encrypted backups to a restricted off-host location; local-only backup is not disaster recovery.

Verify checksum and archive structure with `scripts/verify_postgres_backup.sh FILE.dump`. Monthly, restore into a separate disposable PostgreSQL database, run migrations and record row-count/health evidence. Never restore over production during a drill.

Recovery order: declare incident, stop writes, preserve logs/current volume, select latest verified backup, provision a separate database, restore with `pg_restore`, run integrity and application checks, obtain approval, then redirect traffic. Document RPO/RTO and all decisions.
