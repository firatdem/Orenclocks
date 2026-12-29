# Orenclocks operator guide

Run these commands on the chosen host from a trusted checkout. This path uses Python 3.10+ with its standard library, Docker Engine with Linux containers and the Docker Compose plugin with `--wait` support. Use `python3` or `py -3` in place of `python` if appropriate. Use current BuildKit with Dockerfile 1.6 or later. The first build downloads pinned Docker images, signed Debian package updates, Python packages and the checksum-pinned [gosu 1.20 source](https://github.com/tianon/gosu/tree/1.20) and its Go modules. Allow extra disk space for the build cache. The database target compiles the existing privilege-drop helper with a current Go toolchain and preserves PostgreSQL 17 on Debian Bookworm. Running the clock requires only the app and PostgreSQL.

For an agent-assisted installation, start with the [copyable prompt](operator-prompt.md). The agent follows [AGENTS.md](../AGENTS.md) and this same procedure. The owner enters credentials locally.

For `v0.4.0-rc.5`, compare `git rev-parse HEAD` and `git rev-parse 'refs/tags/v0.4.0-rc.5^{commit}'` with the [published commit for v0.4.0-rc.5](https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.5.txt) before running project code. Stop if the expected commit is missing or either value differs. Keep the verified commit with the installation and every backup. The manual and agent paths use the same revision.

## Inspect before changing anything

```sh
python --version
docker context show
docker version
docker compose version
docker compose ls --all
docker volume ls
docker ps --all --format '{{.Names}} {{.Status}}'
```

Confirm the Docker context is the intended local engine and the account is trusted to control it. Check disk space, DNS, backup destination and maintenance window. For existing installations, check when the last backup and isolated restore succeeded. Keep stopped projects and their volumes intact.

Check host listeners with `ss -ltn` on Linux or `Get-NetTCPConnection -State Listen` on Windows. A stopped container can still have a port assigned for its next start. For each relevant container, substitute its name for `CONTAINER` to see only the configured port bindings.

```sh
docker container inspect --format '{{json .HostConfig.PortBindings}}' CONTAINER
```

For a new installation, avoid ports used by listeners or assigned to existing projects. If port 8000 is taken, add `--port N` to the first `init` command with an available port number. Leave other installations unchanged.

Account for hosting, disk growth, backup storage, egress and domain costs. The commands below create a Compose project, pull images, build the app, create a persistent volume and bind a loopback port. Get explicit authorization before live deployment or public, billable or destructive changes.

Check for `.env` by filename only. An existing `.env` belongs to its installation. If a config has gone missing, recover it from secure storage. A newly generated project ID selects a different volume. Stop and investigate unfamiliar volumes or projects.

**Use persistent storage for the checkout.** Keep the checkout and generated `.env` together for restarts, backups and upgrades. Keep `.env` and backups private. The database image packages `ops/init.sql` with read access for PostgreSQL. It obtains the app password at runtime. Earlier candidates mounted that script from the original checkout. Keep that path available until those containers have been replaced.

If initialization failed on an earlier build, inspect the database state before retrying. PostgreSQL skips initialization scripts on an existing data directory. A new image alone cannot repair a missing role. Preserve the volume and configuration and arrange a reviewed recovery before continuing.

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

1. Initialization writes a new `.env` exclusively. It generates a unique project ID, separate random database passwords and a signing key. To select a different port, append `--port 8010` to the init command. The default is 8000. Keep the six generated settings in their original unquoted form. `config-check` checks the project, port and cookie mode, verifies three distinct 64-character lowercase hexadecimal secrets and validates the Compose file quietly. Unknown and duplicate settings fail.
2. Store an encrypted copy of `.env` separately from the database dump. Restrict file access to the operator. On Windows check the folder ACL explicitly. Keep the checkout outside shared folders. Anyone controlling Docker can read container environment variables. Avoid unredacted `docker inspect`, Compose config output, shell tracing and screenshots of secrets.
3. Database startup initializes an empty PostgreSQL 17 volume, the `btree_gist` extension and a non-superuser application role. The database has no published port. The role owns application tables for migrations. Protect it accordingly.
4. Migration builds the image and runs explicit versioned SQL. The app never migrates at startup. The owner runs first-admin setup in an interactive terminal and enters the requested organization, IANA time zone and credentials privately.
5. After `verify` passes, open [the local app](http://127.0.0.1:8000/) on the same host, substituting the configured port if needed. Sign in as the owner and confirm the organization and time zone. HTTP here is for a local trial. A phone on the LAN cannot reach this loopback listener. For remote use choose production mode.

## Passwords and shared devices

For [crew onboarding](../README.md#invite-a-team-member), open **Team → Add a team member**. Use the crew's HTTPS site. **Copy invitation** uses the current site's sign-in address and the selected username. The admin sends the message through their own service and shares the temporary password separately. A loopback link only works on the installation computer.

The first administrator chooses a personal password in `create-admin` and can use the clock immediately. For accounts created in the browser, give each person a unique temporary password privately. Administrative resets, including the host command `python ops/clock.py reset-password`, revoke the affected account’s sessions and set a temporary password. Run that command only in a private interactive terminal.

At the next sign-in, the person enters the temporary password as the current password and chooses a different personal password of 12–128 characters. They must finish this step before using the clock, reports or administration. To change a personal password later, including the owner’s, open **Time clock → Change password**. A successful change signs the person out on every device. Sign in again with the new password. Keep credentials out of logs, tickets and agent conversations.

The screen locks after 15 minutes without input. The server separately expires sessions after 15 minutes without authenticated requests, with a maximum lifetime of 14 days. An open shift continues during a screen lock or sign-out.

Use separate device or browser profiles on shared equipment. Pending request references and personal punch details can survive sign-out in browser storage. Resolve uncertain actions before clearing storage or handing over a profile. Choose **Sign out** when finished. If server sign-out is unconfirmed, keep the device locked and under your control. Reconnect, sign in again in the same profile to replace the prior session and confirm a successful sign-out.

## Choose how the crew connects

The single-host setup includes PostgreSQL and the web app. A cloud provider is optional. Choose a persistent machine that stays powered on, has a reliable clock and can reach the package and image sources during builds. App access and automatic clock-outs depend on that host running. Assign someone to install updates, check certificates, schedule encrypted off-host backups and periodically test a restore.

- **Local trial** runs on one computer. It is suitable for testing with fictional data.
- **Office Wi-Fi** can use an office server. Configure a hostname that resolves to that server on the crew network, a same-host HTTPS proxy and a certificate trusted by crew phones. Keep access restricted to that network.
- **Remote job sites** need a network path to the same HTTPS address. A business VPN can provide private access to the office server. An approved public HTTPS site can also run on a suitable office connection or a hosted server. Check reachability from a phone away from office Wi-Fi.

The wrapper configures the app and local database. It does not acquire a domain, install a proxy, configure a VPN or firewall, obtain certificates or schedule backups. Plan these separately. A production site needs a reviewed host and an approved network plan before setup.

## Production behind HTTPS

For a **fresh** production installation substitute `python ops/clock.py init --production` in the [fresh installation sequence](#fresh-local-installation). Production sets the secure cookie flag. The app still binds only to loopback. Keep the local HTTP trial and real installation separate. After `verify`, replace the local sign-in step with a visit to the crew's trusted HTTPS address. Use that address when copying invitations.

Use a trusted same-host TLS reverse proxy. Set DNS for a domain you control. Configure certificate issuance and renewal, redirect HTTP to HTTPS and preserve the external Host header including any non-default port. Serve the UI and API on the same origin. The app validates browser origins against that host and expects HTTPS in production. Restrict accepted domains at the proxy. Keep database and app ports off the public interface. Review proxy rate limits and avoid logging request bodies, authentication headers, cookies or query strings.

Example Caddy site for a host installation, after approval for exposure and certificate issuance. Replace the reserved domain and use the port selected during initialization. Certificate issuance and network reachability must work for the chosen site.

```caddyfile
clock.example.org {
    reverse_proxy 127.0.0.1:8000
}
```

Before accepting real records, test the intended HTTPS domain on a physical iPhone and Android phone. Check the certificate chain and hostname, HTTP redirect, both health endpoints and the session cookie’s Secure, HttpOnly and SameSite=Strict flags. Keep cookie values private. On an approved disposable installation with the same proxy configuration, complete the workflow below on each phone, background and reopen the browser, then sign out. Record the browser and OS versions, failures and any devices still untested. A passing local probe alone cannot verify the proxy, TLS or cookie policy.

## Acceptance checks

| Command or check | Evidence to record |
| --- | --- |
| `python ops/clock.py test` | Test summary against a new PostgreSQL project with temporary storage and no installed database connection |
| `python ops/clock.py verify` | One running app in this Compose project, the configured loopback binding, current schema, an active organization administrator and HTTP 200 with the expected JSON status for `/health/live` and `/health/ready` |
| Phone or browser on a disposable installation | Create a fictional worker, job and phases. Replace the worker’s temporary password, sign in again, clock in, switch phase and clock out. Confirm both phase totals and entry history as an administrator |
| Invitation on the disposable installation | In **Team**, use **Copy invitation** for the fictional worker. Check the sign-in URL and username privately. Confirm the temporary password is absent. If copying is blocked, check the selectable text. Do not send the invitation |
| Shared-device trial with fictional data | Check idle lock, reauthentication and sign-out. Interrupt connectivity during sign-out. Confirm that private views stay hidden on reload, then reconnect and confirm server sign-out |
| `python ops/clock.py stop` then `python ops/clock.py up` and `verify` | Existing records and status remain after restart. Schedule downtime first |
| Backup and isolated restore below | Archive validated against a fresh database, expected row counts and schema |

The test and restore-test commands automatically remove only their randomly named temporary projects. They require enough RAM for a temporary database and enough disk for builds. Check capacity before restoring a large archive. For larger installations use a separate disposable host with adequate storage.

## Backup and recovery

```sh
python ops/clock.py backup
python ops/clock.py restore-test backups/REPLACE_WITH_ARCHIVE.dump
```

Use the file path reported by a **successful** backup. The PostgreSQL custom-format archive includes private employee data, password hashes, receipts and audit history. It excludes active sessions, the recovery generation, host configuration and database role credentials. Treat it as a secret.

Only restore trusted dumps. A database archive can execute SQL. The isolated test restores under the app role in a separate project with fresh credentials, checks tables and runs the app's schema check. Compare reported counts with expectations. This checks schema compatibility and readability. It does not exercise replay of the original signed requests.

### Schedule and rehearse backups

1. Agree on the maximum acceptable data loss, time to recover, retention period and operator responsible for alerts. Use the host scheduler to run `python ops/clock.py backup` from the persistent checkout with the intended Docker context, for example nightly and before each upgrade. Set absolute paths to the interpreter and script. Prevent overlapping runs.
2. Dry-run the schedule on a disposable installation with fictional records. Trigger one backup as the scheduler account. This creates a real dump. Verify the exit status, file permissions and timestamp, then run `restore-test` on that exact file. Check that a failed run alerts the operator without sending raw output or credentials.
3. Encrypt successful archives and copy them to approved off-host storage. Keep the encrypted configuration backup separately. Verify the copy before applying any retention policy. Monitor the latest successful backup time, transfer failures and free space.
4. Periodically retrieve a trusted copy from off-host storage. Decrypt it in a protected directory for an isolated restore. Rehearse the full recovery procedure on an approved separate host with ingress closed. Confirm sign-in, compare records and totals privately, check that old sessions are invalid and record the recovery time.

### Restore an installation

The current `restore-test` rehearses pending migrations inside its disposable project, including upgrades from schemas 003 through 006. A real `restore-new` requires the explicit migration step before startup when the archive is older. Both commands clear sessions and rotate the recovery identifier if the archive has migration 004. On earlier schemas migration 004 creates it. Never copy an old generation into a recovered system. If you use an external snapshot restore, keep ingress closed, invalidate sessions and rotate the singleton generation before allowing writes.

An authorized personal punch retry can replay a surviving receipt. A stale punch with no surviving receipt returns 409 `generation_changed` even if the database reused the same entry ID. Never replace the original generation with the new one. For assisted or setup changes, **Check and cancel if missing** checks the restored records without sending the form again. A missing receipt could mean the change happened after the backup. Compare the worker’s actual entries and any records on the preserved source before making a new change.

**Recovery to a fresh host** requires owner approval. Keep the original host and volume intact. Use the same application revision as the archive, choose the appropriate mode and start a fresh, empty installation without running migrations first.

Transfer the encrypted backup of the original `.env` through the owner's secure storage. Decrypt it to an operator-only temporary file outside the checkout on the recovery host. Supply **only its path** to `--recover-config`. Initialization copies the original `ORENCLOCKS_SECRET_KEY` while generating fresh database credentials and a new project identity. Keep the file contents out of chat, shell arguments and logs. Remove the temporary decrypted copy after recovery.

```sh
python ops/clock.py init --production --recover-config /private/original.env
python ops/clock.py config-check
python ops/clock.py db-up
python ops/clock.py restore-new backups/REPLACE_WITH_ARCHIVE.dump --confirm-empty
python ops/clock.py migrate
python ops/clock.py up
python ops/clock.py verify
```

The recovery command refuses a destination with public tables and never drops objects. It invalidates any sessions found in the archive. Keep ingress closed until data, users, recent entries, totals and sign-in are verified. Restoring also rolls back password changes, revocations and recent activity. Review these before reopening access. Prevent simultaneous writes to two installations. Record the recovery point and reconcile missing activity with the owner.

If the original signing key is unavailable, stop and review pending actions with the owner. The stored request fingerprints use this key. A new key makes an otherwise identical request fail with HTTP 409 for a mismatched key. The old receipt remains and its key cannot be reused. Do not resubmit pending actions under new keys without reconciling them first.

## Upgrade and rollback

**Migration 008 and job rules (v0.4.0-rc.5)**

Follow [Run the upgrade](#run-the-upgrade) with a verified backup. Allow time for table locks, constraint checks and creation of the deadline index. [Migration 008](../migrations/008_job_time_rules.sql) starts both rules off. Existing shifts have no cutoff. Reload the browser and check open shifts and representative report totals. The previous app expects schema 007. To roll back, preserve the upgraded volume and recover the pre-upgrade archive in a separate empty project on the prior revision. Reconcile later time, settings and overtime decisions before switching back.

Keep the app running for scheduled clock-outs. The supplied [Gunicorn command](../Dockerfile) starts [a timer](../orenclocks/runtime.py) in each worker. It checks for work at startup and at least once a minute under normal conditions. A backlog or downtime can delay processing. Catch-up uses the saved cutoff as the estimated end. A fresh punch can also resolve an overdue shift. Keep the host clock accurate. If logs show `auto_close_failed`, check readiness, schema and database connectivity. The timer retries after 30 seconds. A healthy HTTP probe alone cannot prove the timer is processing shifts.

On a disposable system, set a job cutoff a few minutes ahead in organization time and clock in a fictional worker. Leave the browser idle past the cutoff, then refresh. Verify the worker is off the clock, the estimated end equals the cutoff and History shows one automatic clock-out. Check the end in Reports, enter a reason and verify that History retains both records. Confirm an approved day reopens on correction. Compare `overtime_approvals` counts when rehearsing a restore from schema 008.

**Migration 007 and the admin directories (v0.4.0-rc.4)**

The previous candidate uses schema 006. [Migration 007](../migrations/007_admin_directory.sql) adds optional job numbers, site addresses, phase codes and contact emails. Existing rows start with these fields empty. Reserve a maintenance window for table locks and index creation. Treat backups as sensitive, including the new contact and site information.

Follow [Run the upgrade](#run-the-upgrade) below. Verify the pre-upgrade backup first, preserve the config and project ID, and run the explicit migration before starting the new app. Skip initialization and first-admin creation on upgrades. Reload open browsers. Check Jobs, Team, open shifts and representative report totals against the pre-upgrade records.

The schema 006 app rejects the newer migration ledger. For rollback, keep the upgraded volume intact and restore the verified pre-upgrade backup with the matching older checkout in a separate empty project. Reconcile later punches, corrections and account or job changes before switching back.

**Migration 006 and v0.4 clients**

- Review unconfirmed requests before the maintenance window. Close open forms and ask everyone to reload after the upgrade. Migration 006 invalidates all earlier sessions. It preserves existing passwords, account roles and time entries, including open shifts. Existing users keep their personal passwords. New accounts created in Team and subsequent resets use the [temporary password flow](#passwords-and-shared-devices).
- Rehearse the pre-upgrade archive with `restore-test` from the candidate checkout. Keep the current installation on its original project and volume. Check the six generated configuration settings with `config-check` before migration. Resolve any validation failure against the protected original.
- After the upgrade, confirm that an old session cannot access crew records, sign in again and compare current shifts and totals. On a disposable installation, test temporary password replacement, personal password changes and idle lock. API clients must handle `password_change_required` and reauthenticate after expiry or password changes.
- The v0.3 app requires schema 005. For rollback after 006, preserve the upgraded volume and recover the verified **pre-upgrade** archive using the v0.3 checkout in a fresh project. Reconcile later time entries, password changes, permissions and outstanding requests before reopening access. Never remove migration rows or reuse the upgraded volume with the older app.

**Migration 005 and v0.3 clients**

Migration 005 adds three indexes for event ordering, subject lookup and entry joins. It preserves the existing audit records. Allow extra disk space for the indexes and schedule downtime while PostgreSQL builds them. Check your Docker host supports the local log driver. After upgrade, refresh open tabs, run an individual report, open an entry’s History and check the host logs for the matching request ID.

The v0.2 app requires schema 004 and will reject schema 005. If rollback is needed after migration, keep the upgraded volume intact. Recover the verified pre-upgrade backup with the previous checkout in a fresh project and reconcile later writes before switching back. Never remove migration rows by hand.

**Migration 004 and v0.2 clients**

- Review outstanding retries with the crew before the upgrade. Close open forms. Update all clients and reload old tabs after the upgrade. An older tab may still omit the new recovery header and correction precondition. The server refuses an unknown action without the generation it was created under.
- Custom clients need the [updated API contract](specification.md#retries-and-failure-behavior). Preserve `X-Orenclocks-Generation` alongside the original idempotency key. Send the exact expected end, including null, when correcting or voiding. Supervisors now adjust only worker accounts.
- The old app expects schema 003. For a rollback to that revision, keep the upgraded volume intact. Recover the pre-upgrade archive in an empty installation with the previous version and reconcile later activity before switching back. Reconcile pending browser requests separately because previous versions lack recovery generation checks.
- Verify that the organization uses a portable zone such as `America/New_York` or `UTC`. If a browser cannot display an older setting, the personal clock labels its UTC fallback. An administrator can still change the zone in Settings. Reports, Crew and History require a supported zone.

**Before migration 003**, review existing Manager accounts. They will appear as Supervisor and gain permission to add phases to existing jobs and clock workers in and out. Job creation stays with administrators.

Earlier versions could leave an inactive account with an open shift. Migration 003 checks all existing rows and rolls back if it finds one. Keep the old checkout and backup. Use that revision's **Reports → Crew entries** for a period covering the start of the shift. Record the verified end time with a correction and reason, or reactivate the account only if it should still be active. Never invent a closing time. Retry the upgrade after reconciliation. The new stored column can rewrite the time entries table, so allow space and a maintenance window.

### Run the upgrade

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
| Configuration rejected | Compare the six generated settings with the original in private. Check for duplicate names, extra settings or truncated values. Keep the project ID and secrets intact |
| Verification cannot find an active administrator | Complete `create-admin` if bootstrap was skipped on a fresh installation. For an existing system inspect the recovery state before acting |
| Verification reports a different listener | Check the Docker context and running app for this project. Confirm the loopback port agrees with the original configuration. A 200 response alone cannot establish which service replied |
| Port occupied | Pick a free loopback port. Adjust only `ORENCLOCKS_PORT` and the proxy upstream |
| Database unhealthy | Check volume identity, space, initialization and the original credentials. Regenerating a password in `.env` cannot rotate an existing DB role |
| Schema check fails | Confirm the revision, migration history and extension. Back up before applying outstanding migrations |
| Sign-in or writes fail | Check host, origin, scheme, cookie security, CSRF token and system clock |
| Unconfirmed time or setup change | Review current records. **Retry same request** can apply a personal punch now if the original never arrived. **Check and cancel if missing** preserves a recorded result and cancels a missing request so a delayed copy cannot apply |
| Damaged saved request | Check its outcome if the key is readable. Otherwise reconcile with an administrator before removing only the damaged copy. Removing local data cannot cancel a delayed request |
| App will not start | Inspect `python ops/clock.py logs` locally. Redact sensitive details before sharing diagnostics |

For routine shutdown use `python ops/clock.py stop`. Preserve the named volume and `.env`. Avoid volume-removal and global cleanup commands on the host.

Schedule `python ops/clock.py prune` daily. It removes expired sessions, login-attempt records and expired receipt bodies while preserving the receipt keys and fingerprints. Monitor table growth and available disk space.

## Optional managed paths

The image accepts `DATABASE_URL`, `SECRET_KEY`, `COOKIE_SECURE` and `PORT`. Supply credentials from the target's secret manager. For managed PostgreSQL use private connectivity or verified TLS, preinstall `btree_gist` as an operator, and give an application role ownership of its schema with migration privileges. Run `python -m orenclocks migrate` once as a controlled job and bootstrap via a trusted interactive terminal with the same settings. Check with `python -m orenclocks check`.

For Cloud Run, build the same runtime image, connect a managed PostgreSQL service, use HTTPS with the intended host, set `COOKIE_SECURE=1` and configure readiness and liveness probes. Cap instances and request concurrency against the available database connections. Keep migrations and first-admin setup outside request handling. Review regional, connection, logging and backup costs before provisioning. These paths require independent validation on the chosen provider. No hosted resources are created by this guide.

For scheduled cutoffs on any host, keep at least one runtime process with CPU available between requests. Account for that host's idle compute cost. With scale-to-zero or suspended CPU, expect catch-up when the app runs again.
