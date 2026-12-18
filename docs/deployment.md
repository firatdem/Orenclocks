# Orenclocks operator guide

Run these commands on the chosen host from a trusted checkout. This path uses Python 3.10+ with its standard library, Docker Engine with Linux containers and the Docker Compose plugin with `--wait` support. Use `python3` or `py -3` in place of `python` if appropriate. The first build needs registry and Python package downloads. Running the clock requires only the app and PostgreSQL.

For an agent-assisted installation, start with the [copyable prompt](operator-prompt.md). The agent follows [AGENTS.md](../AGENTS.md) and this same procedure. The owner enters credentials locally.

## Inspect before changing anything

```sh
python --version
docker context show
docker version
docker compose version
docker compose ls
docker volume ls
```

Confirm the Docker context is the intended local engine and the account is trusted to control it. Check disk space, the proposed port, any existing installation, DNS, backup destination and maintenance window. Account for hosting, disk growth, backup storage, egress and domain costs. The commands below create a Compose project, pull images, build the app, create a persistent volume and bind a loopback port. Get explicit authorization before live deployment or public, billable or destructive changes.

An existing `.env` belongs to its installation. If a config has gone missing, recover it from secure storage. A newly generated project ID selects a different volume. Stop and investigate unfamiliar volumes or projects.

**Use persistent storage for the checkout.** The database container mounts `ops/init.sql` from its original path even after initialization. Keep the checkout and generated `.env` together. A temporary directory such as `/tmp` can disappear on restart and prevent the container from starting. If the bind mount disappears, restore the trusted file and configuration at the original path before starting the same project. Keep its existing volume.

If the host uses restrictive file permissions, check that the container's PostgreSQL user can read the mounted `ops/init.sql` and the non-root app can read the packaged source files. The SQL file contains no credentials. Keep `.env` and backups private. If initialization fails, inspect the database state before retrying. PostgreSQL skips initialization scripts on an existing data directory.

For local Windows testing with Docker Engine inside WSL 2, run the commands in the Linux distribution that owns Docker. Use a persistent directory there, run `python3` and keep the distribution running while using the site. A WSL session can stop when its last user process exits. The reference checks used Debian 13 with systemd and the [Docker Engine packages for Debian](https://docs.docker.com/engine/install/debian/). Use an always-on host for regular crew operations.

## Fresh local installation

Use a new installation directory. Stop at the first error and use the troubleshooting section below. Preserve the generated configuration if the installation is interrupted.

```sh
python ops/clock.py init --local
python ops/clock.py config-check
python ops/clock.py db-up
python ops/clock.py migrate
```

Have the owner run the interactive step separately in the same directory.

```sh
python ops/clock.py create-admin
```

Once the terminal confirms the organization and first administrator were created, continue with startup.

```sh
python ops/clock.py up
python ops/clock.py verify
```

1. Initialization writes a new `.env` exclusively. It generates a unique project ID, separate random database passwords and a signing key. To select a different port, append `--port 8010` to the init command. The default is 8000.
2. Store an encrypted copy of `.env` separately from the database dump. Restrict file access to the operator. On Windows check the folder ACL explicitly. Keep the checkout outside shared folders. Anyone controlling Docker can read container environment variables. Avoid unredacted `docker inspect`, Compose config output, shell tracing and screenshots of secrets.
3. Database startup initializes an empty PostgreSQL 17 volume, the `btree_gist` extension and a non-superuser application role. The database has no published port. The role owns application tables for migrations. Protect it accordingly.
4. Migration builds the image and runs explicit versioned SQL. The app never migrates at startup. The owner runs first-admin setup in an interactive terminal and enters the requested organization, IANA time zone and credentials privately. Use `python ops/clock.py reset-password` for operator-assisted recovery.
5. Open [the local app](http://127.0.0.1:8000/) on the same host. HTTP here is for a local trial. A phone on the LAN cannot reach this loopback listener. For remote use choose production mode.

## Production behind HTTPS

For a **fresh** production installation substitute `python ops/clock.py init --production` in the sequence above. Production sets the secure cookie flag. The app still binds only to loopback. Keep the local HTTP trial and real installation separate.

Use a trusted same-host TLS reverse proxy. Set DNS for a domain you control. Configure certificate issuance and renewal, redirect HTTP to HTTPS and preserve the external Host header including any non-default port. Serve the UI and API on the same origin. The app validates browser origins against that host and expects HTTPS in production. Restrict accepted domains at the proxy. Keep database and app ports off the public interface. Review proxy rate limits and avoid logging request bodies, authentication headers, cookies or query strings.

Example Caddy site for a host installation, after approval for exposure and certificate issuance. Replace the reserved domain.

```caddyfile
clock.example.org {
    reverse_proxy 127.0.0.1:8000
}
```

Test HTTPS from a second device. Check the certificate, both health endpoints, sign-in, session cookie attributes, sign-out and one authorized workflow. A passing local health probe alone cannot verify the proxy, TLS or cookie policy.

## Acceptance checks

| Command or check | Evidence to record |
| --- | --- |
| `python ops/clock.py test` | Test summary against a new PostgreSQL project with temporary storage and no installed database connection |
| `python ops/clock.py verify` | Schema readiness and local HTTP 200 for both `/health/live` and `/health/ready` |
| Phone or browser on a disposable installation | Create fictional job and phases, sign in as worker, clock in, switch phase, clock out, review grouped totals |
| `python ops/clock.py stop` then `python ops/clock.py up` and `verify` | Existing records and status remain after restart. Schedule downtime first |
| Backup and isolated restore below | Archive validated against a fresh database, expected row counts and schema |

The test and restore-test commands automatically remove only their randomly named temporary projects. They require enough RAM for a temporary database and enough disk for builds. Check capacity before restoring a large archive. For larger installations use a separate disposable host with adequate storage.

## Backup and recovery

```sh
python ops/clock.py backup
python ops/clock.py restore-test backups/REPLACE_WITH_ARCHIVE.dump
```

Use the file path reported by a **successful** backup. The PostgreSQL custom-format archive includes private employee data, password hashes, receipts and audit history. It excludes active sessions, the recovery generation, host configuration and database role credentials. Treat it as a secret. Schedule backups on the host, for example nightly and before each upgrade. Encrypt and copy successful dumps off-host, monitor failures and periodically test restoration. Select a retention period and frequency based on how much data the owner can afford to lose.

Only restore trusted dumps. A database archive can execute SQL. The isolated test restores under the app role in a separate project with fresh credentials, checks tables and runs the app's schema check. Compare reported counts with expectations. This checks schema compatibility and readability. It does not exercise replay of the original signed requests.

The current `restore-test` rehearses pending migrations inside its disposable project. This includes archives from schema 004. A real `restore-new` requires the explicit migration step before startup when the archive is older. Both commands clear sessions and rotate the recovery identifier if the archive has migration 004. On earlier schemas migration 004 creates it. Never copy an old generation into a recovered system. If you use an external snapshot restore, keep ingress closed, invalidate sessions and rotate the singleton generation before allowing writes.

When an old pending action still has its receipt, an authorized retry can replay that result. If the receipt was lost in recovery, a stale request returns 409 `generation_changed` even if the database reused the same entry ID. Check the worker's actual entries and the recovery point. Discard the old retry only after reconciliation. Never replace its generation with the new one.

**Recovery to a fresh host** requires owner approval. Keep the original host and volume intact. Use the same application revision as the archive, choose the appropriate mode and start a fresh, empty installation without running migrations first.

Transfer the encrypted backup of the original `.env` through the owner's secure storage. Decrypt it to an operator-only temporary file outside the checkout on the recovery host. Supply **only its path** to `--recover-config`. Initialization copies the original `ORENCLOCKS_SECRET_KEY` while generating fresh database credentials and a new project identity. Keep the file contents out of chat, shell arguments and logs. Remove the temporary decrypted copy after recovery.

```sh
python ops/clock.py init --production --recover-config /private/original.env
python ops/clock.py db-up
python ops/clock.py restore-new backups/REPLACE_WITH_ARCHIVE.dump --confirm-empty
python ops/clock.py migrate
python ops/clock.py up
python ops/clock.py verify
```

The recovery command refuses a destination with public tables and never drops objects. It invalidates any sessions found in the archive. Keep ingress closed until data, users, recent entries, totals and sign-in are verified. Restoring also rolls back password changes, revocations and recent activity. Review these before reopening access. Prevent simultaneous writes to two installations. Record the recovery point and reconcile missing activity with the owner.

If the original signing key is unavailable, stop and review pending actions with the owner. The stored request fingerprints use this key. A new key makes an otherwise identical request fail with HTTP 409 for a mismatched key. The old receipt remains and its key cannot be reused. Do not resubmit pending actions under new keys without reconciling them first.

## Upgrade and rollback

**Migration 005 and v0.3 clients**

Migration 005 adds three indexes for event ordering, subject lookup and entry joins. It preserves the existing audit records. Allow extra disk space for the indexes and schedule downtime while PostgreSQL builds them. Check your Docker host supports the local log driver. After upgrade, refresh open tabs, run an individual report, open an entry’s History and check the host logs for the matching request ID.

The v0.2 app requires schema 004 and will reject schema 005. If rollback is needed after migration, keep the upgraded volume intact. Recover the verified pre-upgrade backup with the previous checkout in a fresh project and reconcile later writes before switching back. Never remove migration rows by hand.

**Migration 004 and v0.2 clients**

- Review outstanding retries with the crew before the upgrade. Close open forms. Update all clients and reload old tabs after the upgrade. An older tab may still omit the new recovery header and correction precondition. The server refuses an unknown action without the generation it was created under.
- Custom clients need the [updated API contract](specification.md#retries-and-failure-behavior). Preserve `X-Orenclocks-Generation` alongside the original idempotency key. Send the exact expected end, including null, when correcting or voiding. Supervisors now adjust only worker accounts.
- The old app expects schema 003. For a rollback to that revision, keep the upgraded volume intact. Recover the pre-upgrade archive in an empty installation with the previous version and reconcile later activity before switching back. Reconcile pending browser requests separately because previous versions lack recovery generation checks.
- Verify that the organization uses a portable zone such as `America/New_York` or `UTC`. If a browser cannot display an older setting, the personal clock labels its UTC fallback. An administrator can still change the zone in Setup. Reports, Crew and History require a supported zone.

**Before migration 003**, review existing Manager accounts. They will appear as Supervisor and gain permission to add phases to existing jobs and clock workers in and out. Job creation stays with administrators.

Earlier versions could leave an inactive account with an open shift. Migration 003 checks all existing rows and rolls back if it finds one. Keep the old checkout and backup. Use that revision's **Reports → Crew entries** for a period covering the start of the shift. Record the verified end time with a correction and reason, or reactivate the account only if it should still be active. Never invent a closing time. Retry the upgrade after reconciliation. The new stored column can rewrite the time entries table, so allow space and a maintenance window.

1. Record the installed revision and image identifiers, current project ID and PostgreSQL major version. Keep the previous checkout and image available. Read migration notes and rehearse with a restored copy.
2. Schedule downtime and block writes at the proxy. Take a final backup and run `restore-test` with the old revision. Stop the old stack with `python ops/clock.py stop`.
3. Switch to the reviewed revision, preserving the same protected config and project ID. Run `config-check`, `db-up`, `migrate`, `up` and `verify` in order using the wrapper. Check representative records before reopening ingress.
4. If the old app supports the resulting schema, return to the old revision and rebuild it. Otherwise recover the pre-upgrade backup on a separate empty installation, verify and switch traffic after approval. Restoring an older backup loses newer writes. Never attempt an unreviewed reverse migration or start a newer PostgreSQL major against an existing volume.

## Request logs

Run `python ops/clock.py logs` on the host to inspect the last 100 app container lines locally. For a server error, match the request ID on screen or the response’s `X-Request-ID` header to `request_id` in the JSON event. A retry has its own request ID. Use `replayed` to see whether the API returned a saved receipt. Check **History** for the durable record of a time or setup change. A missing log line cannot establish whether a write committed.

Flask logs UTC timestamp, level, method, route template and endpoint, status, duration in milliseconds, outcome, a bounded error code, replay flag and authenticated organization and actor IDs when available. Successful health and static requests are quiet. The app omits raw URLs, request and response bodies, cookies, names, IP addresses, headers, passwords, keys and reasons. Unknown routes have no route label. Gunicorn, PostgreSQL and the reverse proxy can emit their own diagnostics. Check each separately. Restrict access, and redact details before sharing anything.

Compose uses Docker’s local driver for the app with three files of up to 10 MB each. Container replacement can discard logs. Database backups retain the audit trail separately. If longer diagnostic retention is required, choose protected storage, set access and deletion rules and review its cost before enabling forwarding.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| Docker unavailable | Confirm local context, engine status, Compose plugin and permission to use the socket |
| Port occupied | Pick a free loopback port. Adjust only `ORENCLOCKS_PORT` and the proxy upstream |
| Database unhealthy | Check volume identity, space, initialization and the original credentials. Regenerating a password in `.env` cannot rotate an existing DB role |
| Schema check fails | Confirm the revision, migration history and extension. Back up before applying outstanding migrations |
| Sign-in or writes fail | Check host, origin, scheme, cookie security, CSRF token and system clock |
| App will not start | Inspect `python ops/clock.py logs` locally. Redact sensitive details before sharing diagnostics |

For routine shutdown use `python ops/clock.py stop`. Preserve the named volume and `.env`. Avoid volume-removal and global cleanup commands on the host.

Schedule `python ops/clock.py prune` daily. It removes expired sessions, login-attempt records and expired receipt bodies while preserving the receipt keys and fingerprints. Monitor table growth and available disk space.

## Optional managed paths

The image accepts `DATABASE_URL`, `SECRET_KEY`, `COOKIE_SECURE` and `PORT`. Supply credentials from the target's secret manager. For managed PostgreSQL use private connectivity or verified TLS, preinstall `btree_gist` as an operator, and give an application role ownership of its schema with migration privileges. Run `python -m orenclocks migrate` once as a controlled job and bootstrap via a trusted interactive terminal with the same settings. Check with `python -m orenclocks check`.

For Cloud Run, build the same runtime image, connect a managed PostgreSQL service, use HTTPS with the intended host, set `COOKIE_SECURE=1` and configure readiness and liveness probes. Cap instances and request concurrency against the available database connections. Keep migrations and first-admin setup outside request handling. Review regional, connection, logging and backup costs before provisioning. These paths require independent validation on the chosen provider. No hosted resources are created by this guide.
