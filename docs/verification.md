# Verification record

## Local build checks

The container checks used Docker Engine 29.10.2 and Compose 5.8.1 on Debian 13 under WSL 2. The app image ran Python 3.12, Gunicorn and Flask as UID 10001. Tests used PostgreSQL 17.12 with fictional names and time records.

| Check | Evidence |
| --- | --- |
| Automated suite | 65 passed in Docker. 60 application cases and five operator safety cases. The separate Gunicorn image passed both health checks |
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

Automated regression tests live in [tests](../tests) and [ops/test_operator.py](../ops/test_operator.py). The browser, proxy and restart checks above were separate local exercises.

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
