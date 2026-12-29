# Verification record

## v0.4.0-rc.5

The [candidate commit](https://github.com/firatdem/Orenclocks/commit/3eb0cbcc612502bda7bbe1bb7e89bcfbce881b6a) was tested on disposable systems with fictional data. The [quick start](../README.md#quick-start) and [both agent prompts](operator-prompt.md) select the [same revision](revisions/v0.4.0-rc.5.txt).

| Check | Evidence |
| --- | --- |
| Clean archive | Both Ruff checks passed. `python3 ops/clock.py test` passed 242 tests and two subtests. Gunicorn passed both health checks and closed two scheduled shifts with one audit event each. |
| Browser and guides | 32 Chrome tests using local API fixtures and four installation checks passed after a locked npm install. They include a mobile cutoff edit, a conflicting save, a verified end time and overtime approval. |
| Fresh Compose setup | A restrictive checkout left `ops/init.sql` readable only by the host owner. The packaged script initialized PostgreSQL. A simulated owner created the first admin in a private terminal. All three roles signed in over loopback, temporary passwords were replaced and all three CSVs were checked. A lost clock-in reply replayed after another session closed the shift. |
| Review and recovery | A supervisor set a 6 p.m. cutoff and approved two hours of a ten-hour day. Restart preserved the cutoff, recorded hours and decision. The isolated restore passed schema checks and retained six entries, one approval, 21 audit events and 16 receipts. |
| Upgrade and rollback | An rc.4 fixture retained an open shift across migration 008. A supervisor closed it on rc.5. A separate recovery using the rc.4 backup and checkout retained the open shift and the original three- and five-hour phase totals. See [rollback instructions](deployment.md#upgrade-and-rollback). |

The local checks used Docker Engine 29.10.2, Compose 5.8.1, PostgreSQL 17, Flask 3.1.3, Gunicorn 27.0.1, psycopg 3.3.10 and Node 24. The test harness simulated the owner and ran the commands directly. No external coding agent, public HTTPS endpoint, VPN, physical crew phone or unattended backup schedule was tested.

### RC5 image scan

Trivy 0.77.0 checked the local Linux amd64 images using its vulnerability database dated 2026-12-29. Counts are package matches. Both the fresh build and the upgrade build returned these counts.

| Fresh image | High | Critical | With a listed fix |
| --- | ---: | ---: | ---: |
| App `3c97fe180c2d` | 53 | 0 | 0 |
| PostgreSQL `ccd62d795019` | 102 | 3 | 0 |

The database matches marked critical were SQLite CVE-2025-7458, libxml2 CVE-2026-6653 and zlib CVE-2023-45853. The scan does not determine whether these operations are reachable from Orenclocks. Review the [earlier assessment](#container-findings), rebuild and rescan on the target host, and assess the open findings before using real employee data or offering internet access.

## v0.4.0-rc.4

The checks for [`9db37a2`](https://github.com/firatdem/Orenclocks/commit/9db37a28fdb06b55783d446ff6dc741728e00852) used disposable PostgreSQL databases and fictional accounts. The browser suite uses local API fixtures. The [maintainer checklist](release.md) covers clean builds, install verification and recovery.

| Check | Evidence |
| --- | --- |
| Docker and PostgreSQL | 190 tests and two subtests passed. The Gunicorn runtime passed both health probes. |
| Browser and instructions | 26 Chrome tests and three install guide checks passed. The tests cover stale selections, interrupted imports, filtered downloads, permissions and narrow screens. |
| Three-role workflow | An admin imported a job. A supervisor assigned phases and closed an archived job’s open shift. The worker switched phases. Deactivation was blocked until clock-out. The final report kept three and five hours separate, and daily attendance showed eight hours. |
| Migration 007 | A schema 006 fixture retained its open shift, session, original receipt and audit event. The same key replayed the original clock-in and the worker could still clock out. |
| Privacy and recovery | Tests cover admin-only contact and address reads, exclusion of private values from receipts, rollback on failed audit writes and conflicts between simultaneous edits. |

The clean archive passed both Ruff checks, `python3 ops/clock.py test` and `npm test` after a locked install. The test environment used Node 24, Playwright 1.62.1, installed Chrome, Flask 3.1.3, Gunicorn 27.0.1, psycopg 3.3.10 and PostgreSQL 17. See [GitHub Actions](https://github.com/firatdem/Orenclocks/actions/workflows/checks.yml) for checks on published revisions.

In a separate loopback rehearsal, all three roles signed in on rc.3. The worker and supervisor replaced temporary passwords. A clock-in replayed after a second session closed it, leaving no open shift. A subsequent open shift survived migration 007. The supervisor closed it on rc.4 and the three CSV downloads returned the expected rows. The pre-upgrade archive passed isolated restore and a separate recovery on rc.3 retained the open shift and the original three- and five-hour entries. See the [rollback steps](deployment.md#upgrade-and-rollback).

### RC4 image scan

Trivy 0.77.0 checked the locally built Linux amd64 images with its vulnerability database dated 2026-12-21. Counts are package matches, including those without a listed fix.

| Local image | High | Critical | With a listed fix |
| --- | ---: | ---: | ---: |
| App `850348d12f98` | 51 | 0 | 0 |
| PostgreSQL `455b706f03a3` | 90 | 3 | 0 |

The critical matches were SQLite CVE-2025-7458, libxml2 CVE-2026-6653 and zlib CVE-2023-45853. These also appear in the [earlier review](#container-findings). The counts alone do not establish whether the application reaches an affected operation. An independent assessment and a review of every new match remain outstanding. Rebuild and rescan the images on the target before using real records or exposing the service to the internet.

## v0.4.0-rc.1

The release candidate was tested on disposable loopback installations with fictional accounts. The following results apply to that candidate.

| Check | Evidence |
| --- | --- |
| Docker, PostgreSQL and Gunicorn | 144 tests plus two subtests passed, including 14 operator tests. Both HTTP probes passed |
| Browser | 16 isolated Chrome tests passed with dependencies from the npm lockfile. Covers failed sign-out, idle lock, suspended tabs, first-use passwords, damaged retries, sensitive references, stale settings and report pagination |
| Live account flow | A temporary account was restricted until password rotation. A later personal password change invalidated a second device’s session. The worker clocked in, switched phase and clocked out. The supervisor checked 3 and 5 hours, downloaded both CSVs and inspected history |
| Recovery of uncertain work | Chrome dropped an actual user-creation 201, reloaded and resolved the reference without storing the password or the user’s details. One account remained. PostgreSQL tests race a delayed punch and reconciliation |
| Reports | A real PostgreSQL fixture exported 10,000 distinct rows with matching job and phase IDs. A 10,001st entry triggered the documented export limit. Two 50-entry pages had disjoint IDs and both retained the full summary. Regression tests include 124 workers with tied starts |
| Installation and upgrade | Fresh setup passed binding, schema, administrator and JSON checks. An isolated v0.3 backup restored on both versions. Migration 006 invalidated old sessions. Existing passwords still worked for all three roles. Restart preserved eight business tables, comparing the pre-existing columns. A new backup passed isolated restore |
| Responsive layout | Chrome checked all five workspace pages at 320, 390, 768, 937 and 1280 CSS pixels. No horizontal page overflow or uncaught script errors during the workflow |
| Release automation | Both Ruff targets and actionlint passed locally. [GitHub Actions](https://github.com/firatdem/Orenclocks/actions/runs/50409848432) passed lint, PostgreSQL tests, Gunicorn probes and browser tests at [`9620139`](https://github.com/firatdem/Orenclocks/commit/9620139821035ae4e39b53a923a37599cc27a781) |

### Container findings

A local Trivy 0.77.0 scan of the built Linux amd64 images after Debian updates and recompiling gosu found no high or critical package findings with a listed fix. There were still 49 high findings for the app image and 89 high and three critical findings for the database image. Counts are package matches. They can change with the vulnerability database and do not establish application reachability.

The critical Debian Bookworm matches were [SQLite CVE-2025-7458](https://security-tracker.debian.org/tracker/CVE-2025-7458), [libxml2 CVE-2026-6653](https://security-tracker.debian.org/tracker/CVE-2026-6653) and [zlib CVE-2023-45853](https://security-tracker.debian.org/tracker/CVE-2023-45853). Debian marks the latter ignored because the affected contrib/minizip code is not built by that package. Keep the findings visible. Recheck the built artifacts, their exposure and available patches before an internet-facing deployment. No independent security assessment is claimed.

The 141 package matches represented 43 distinct CVEs. A review of the rebuilt images and the default Compose configuration found no path from a built-in web request to the affected operations. For example, the database binary links to libxml2, but the application has no SQL/XML queries or XML imports. Reassess before adding those features or giving other clients database access. The review covered the reported identifiers only.

## Prior preview checks

The container checks used Docker Engine 29.10.2 and Compose 5.8.1 on Debian 13 under WSL 2. The app image ran Python 3.12, Gunicorn and Flask as UID 10001. Tests used PostgreSQL 17.12 with fictional names and time records.

| Check | Evidence |
| --- | --- |
| Automated suite | 116 passed in Docker, including eight operator tests. Two operator subtests also passed. The separate Gunicorn image passed both health checks |
| Individual reports | Verified 3 hours of Rough-in and 5 of Finishing for the same worker and job in Chrome and in both CSVs. PostgreSQL tests cover duplicate names, inactive workers, precision, DST, scope and concurrent changes |
| History | Walked 51 fictional events across pages without repeats. Checked the original and a correction, assisted punches and their replay, and a void that disappeared from reports but remained in History. Worker and supervisor restrictions passed |
| Request logging | Inspected JSON from a disposable Compose app. Matched 201 replay and 403 headers to log IDs, checked 401 and 404 responses, and searched for planted credentials, a key, a note and private URL text. Tests cover a failed log write and an unexpected exception |
| Browser suite | Seven isolated Chrome tests cover session changes, retry safety, supervisor scope, local zones, individual selection, history pagination, sign-out cleanup and a server error ID |
| Stale edits | The worker clocked out or switched phase after the supervisor opened Reports. Edit and Void returned a replayable 409 and all eight original hours remained. The Chrome drill also checked successful fresh edits and voids |
| Report snapshot | A worker clocked out between reading totals and details in the same request. Both reads reflected the open shift until the next request. Chrome loaded one report response for both sections |
| Supervisor scope | Self, peer and administrator adjustments were denied. An administrator could still make those changes. Promoting a worker prevented a supervisor replaying earlier adjustments. Chrome distinguished two identically named workers by number |
| Browser recovery | Delayed a session response, signed out and signed into another account in a second tab. The original tab stayed signed out. Replaced a successful clock-in reply with an unrecognized 409. Retry after reload kept the key and generation and replayed the original 201 |
| Migration 004 and recovery | Upgraded an isolated installation from 003, replayed a legacy receipt and rejected an unknown legacy action. Restored a new backup into a second database. After an ID was reused for a later shift, the pre-restore clock-out returned 409 twice. The shift stayed open until a fresh clock-out |
| Readiness | Renamed the login-attempt table and individually simulated other missing schema dependencies in the disposable test database. Readiness returned 503, liveness stayed 200 and readiness recovered after repair |
| Manual entry times | In Chrome set to Tokyo, moving an 8–11 a.m. New York entry from January to July previously displayed 9 a.m.–noon. The same date change now displays 8–11 a.m. Preserved fractional seconds on a phase edit, rejected a stale zone, checked a UTC midnight entry, a one-day report and an overnight entry |
| Daylight saving and retries | Refused a skipped minute and counted one hour between the two occurrences of 1:30 a.m. Reopened the editor with both choices intact. Dropped a validation reply and a successful 201 separately, then reloaded and retried each original key. A delayed validation error after sign-out kept the form closed |
| Crew job filter | Tested 52 fictional jobs at widths of 320, 390, 768 and 1280 pixels. Searched by partial name, selected an empty job, added a phase, closed an archived job's open shift, clocked in and out under a filter, refreshed and signed out |
| Supervisor controls | In separate Chrome sessions, a supervisor created a phase, reused it on another job and clocked a worker in and out. The job creation endpoint returned 403. A worker's phase switch invalidated an older clock-out dialog. A lost clock-out reply replayed after reload with the same key and re-entered reason |
| Deactivation | The admin received 409 during an open shift. The worker retained access. After clock-out, disabling the account revoked the worker's session. Re-enabling restored the worker off duty |
| Upgrade to migration 003 | Reproduced an inactive account with open time on the earlier version. Migration stopped at version 002. After the fictional account was reactivated on the previous revision, migration preserved all 19 entries including five open shifts. A later isolated restore passed with 21 entries and all three migrations |
| SQL migrations | Empty startup, repeated migration, upgrade to the operator audit migration, schema readiness |
| Authentication | First admin, password reset, expiry of login throttling, session revocation while waiting for a lock, role checks before replay, strict logout validation and rejection of a revoked session cookie |
| Time and retry semantics | Same and different keys in parallel, changed body and operation, stale target, saved rejection, expired tombstone, lock timeout, audit failure and commit acknowledgement loss |
| Lost morning response | Two independent sessions with controlled punch times. 8 a.m. success, 4 p.m. close and 4:05 p.m. retry returned the original 201 with zero open shifts |
| Reports | Three hours of rough-in and five of finishing, duplicate workers, start/end boundaries, overnight time, both daylight-saving transitions, CSV and escaped spreadsheet formulas |
| Browser to database | Chrome used separate administrator and 390-pixel worker contexts against the running Gunicorn container. Created a user, job, two phases and assignments, checked the board, switched and refreshed, clocked out, reviewed totals, added missed time, downloaded CSV and signed out |
| Interface | Checked clock, crew, reports and setup at 320, 390, 768 and 1280 pixels. Both bundled fonts loaded. No external page requests. Reduced motion hid the second hand |
| Browser retry | Intercepted the real clock-in response after commit, dropped it, reloaded and retried manually. The same UUID returned the same JSON and 201 with a replay indicator |
| TLS forwarding | Tested the restored installation through a temporary loopback HTTPS proxy with a local test certificate. Confirmed Secure, HttpOnly and SameSite=Strict cookie flags, CSRF writes, the 3-hour and 5-hour totals, and replay |
| Restart and recovery | The wrapper stopped and started both containers with the same volume. The backup passed an isolated restore test. A second fresh installation restored the same archive. Checksums matched for 5 entries, 15 audit events and 13 receipts, with zero active sessions restored |
| Operator utilities | Ran local initialization, config check, database startup, migration, interactive first administrator setup, startup, verification, backup, restore-test and restore-new. Existing configuration and nonempty restore targets were protected |
| Container configuration | Checked the non-root runtime, private database, loopback application port, isolated test network, disposable database and both HTTP health checks. A temporary-directory restart failure was reproduced and recovered by restoring the bind-mounted file. The full restart drill then passed in persistent storage |

Automated regression tests live in [tests](../tests) and [ops/test_operator.py](../ops/test_operator.py). The live browser, proxy and restart checks above were separate local exercises. Earlier migration and proxy drills describe the revisions tested at the time.

The [browser regressions](../tests/browser.cjs) use the actual templates and JavaScript with fictional HTTP responses intercepted locally. Follow the [contributor setup](../CONTRIBUTING.md#run-the-checks) for `npm ci`, Chromium and `npm test`. The developer tools are optional for operators.

## Repeat the browser checks

On a disposable installation, set the organization to `America/New_York` and use a different device zone. Use fictional workers without overlapping time.

1. Run a report for January 15–16, 2025, with the end date exclusive. Add an 8–11 a.m. entry. Confirm both dates start on January 15 and the report shows three hours.
2. Edit both dates to July 15. Run the July 15–16 report and confirm the entry still reads 8–11 a.m. The UTC start changes from 13:00 to 12:00. Change only the phase and verify the times stay put.
3. Try March 9, 2025 at 2:30 a.m. Confirm the form rejects that time and keeps the reason. On November 2, 2025, choose 1:30 a.m. twice, first occurrence to second occurrence. Expect one hour.
4. Open Crew with more jobs than fit in the quick list. Try **Find job** with part of a name, then with an unmatched name. Select a job, refresh, expand **Off the clock** and clock a worker in and out. Check the selected count and team totals after each action. Select **All jobs** to restore the roster.

## Remaining host checks

The routing check used a local proxy. Phone sizes were emulated in Chrome. Managed PostgreSQL, Cloud Run, public DNS and TLS, physical devices, production load and an independent security audit remain unverified.

Before using real time records, run the following on an authorized target.

1. Inspect the target using the [operator guide](deployment.md). Run `python ops/clock.py test`. This uses an isolated temporary project for the suite and the Gunicorn HTTP health probes.
2. Complete a fresh trial installation from the [quick start](../README.md). Record image versions, both health results, first login and a fictional shift across two phases.
3. Stop and restart with the same project and volume. Verify that the original worker sees the same entries.
4. Run `backup` and `restore-test` using the wrapper. Compare restored counts and business records. Confirm that recovery keeps session cookies invalid.
5. For remote service, validate the real domain, certificate chain, proxy path, secure cookies and sign-in from a phone. Confirm no database port is published, backups run off-host and the recovery procedure is owned.
