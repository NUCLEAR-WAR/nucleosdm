# Migration to NucleoSDM

This guide covers the fork baseline `e82480753ab7d7c664c02882a7502f4d56a6bdaa`.
It does not promise drop-in compatibility with arbitrary upstream PyHSS
versions, earlier lab archives or separately maintained 5GC services.

| Area | Old | New |
| --- | --- | --- |
| Python distribution/import namespace | `pyhss` | `nucleosdm` |
| Source config module | `pyhss_config` | `nucleosdm_config` |
| Service commands and units | `pyhss_*` | `nucleosdm_*` |
| Config variable | `PYHSS_CONFIG` | `NUCLEOSDM_CONFIG`, old name remains a fallback |
| System configuration | `/etc/pyhss` | `/etc/nucleosdm` |
| Container source | `/opt/pyhss` | `/opt/nucleosdm` |
| Container database mount | `/var/lib/pyhss` | `/var/lib/nucleosdm` |
| Default local image | upstream development image | `nucleosdm:local` |
| Published image target | inherited registry path | `ghcr.io/nuclear-war/nucleosdm` |
| Database schema version | `3` at baseline | `3`; retained |
| SQL tables, columns and subscriber data | existing layout | retained |
| Redis queues, keys and metric names | existing names | retained |
| Diameter IDs, AVPs and API URLs | existing definitions | retained |

`NUCLEOSDM_REDIS_USERNAME`, `NUCLEOSDM_REDIS_PASSWORD` and
`NUCLEOSDM_LOG_STDOUT_NO_TIMESTAMP` take precedence over their `PYHSS_*`
equivalents. The existing `HSS_*`, `DATABASE_*`, `REDIS_*` and other settings in
`docker/.env` remain in use. Config discovery does not silently select the old
`/etc/pyhss/config.yaml`; specify an explicit path when reusing it. Update custom
imports, service overrides and monitoring service-name filters as appropriate.

## Back up and test

1. Record the running source/image version and Compose project. Retain the old
   deployment files and image for rollback.
2. Stop writes and old HSS workers before taking a consistent database backup.
   Back up Redis state if needed. For SQLite use its backup API or a quiesced
   backup that includes WAL state; copying a live `.db` alone can miss writes.
3. Inventory actual volumes and bind mounts using `docker inspect` and
   `docker volume inspect`. Do not guess Compose-prefixed volume names.
4. Restore the backup in an isolated test environment and validate NucleoSDM
   there first. Do not share that test database or Redis with live workers.

## Docker volume selection at cutover

Fresh deployments default to `nucleosdm_sqlite` and `nucleosdm_redis_data`.
To reuse existing volumes after backups and testing, set their inspected names:

```sh
export NUCLEOSDM_SQLITE_VOLUME='actual-existing-sqlite-volume-name'
export NUCLEOSDM_REDIS_VOLUME='actual-existing-redis-volume-name'
docker volume inspect "$NUCLEOSDM_SQLITE_VOLUME" "$NUCLEOSDM_REDIS_VOLUME"
docker compose -f docker/docker-compose.yaml build
docker compose -f docker/docker-compose.yaml up -d --no-build
```

Set these in the shell or the Compose interpolation `.env` used by the command.
`docker/.env` is the containers' env_file and is a separate mechanism.
The existing volume can mount at `/var/lib/nucleosdm` without changing contents.
Set `DATABASE_NAME=/var/lib/nucleosdm/hss.db` in the runtime env file only if
that is the actual database filename. Preserve custom filenames and SQL backend
settings. Adjust bind-mount targets similarly and verify UID/GID permissions.

Never use `docker compose down -v` during migration. Do not run old and new
workers concurrently against the same state.

## Validation and rollback

Verify schema metadata, subscriber/AuC/IMS row counts, identity associations,
iFC profiles, API authentication and provisioning, AKA/Digest registration,
de-registration, PPR/RTR, Diameter peers, Redis, metrics and logs. Test all SQL
backends and optional roles your deployment uses.

If checks fail, stop the new workers and restore the matched old software,
configuration, database and Redis backup. Restoring discards writes since that
backup; reconcile them as necessary. Do not reset schema metadata to make an
older binary start. Existing schema/Cx initialization may still modify older
databases, so rollback requires a backup.

`tools/migrate_5g_sqlite.py` is only for importing actual separate legacy lab
UDR/PCF SQLite files. It is not required merely to change the project name.
If needed, begin with backups, `--dry-run` and its documented validation.

## Repository publication

Import the selected baseline and its history, then the NucleoSDM commits.
Use `main` as default and `devel` for continuing work. Issues, PRs, secrets,
release assets and repository settings are handled separately from Git history.
Keep the original fork intact and do not present its releases as NucleoSDM
releases. Publish a candidate after Linux CI and live deployment checks pass.
