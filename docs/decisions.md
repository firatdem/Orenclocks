# Engineering decisions

For a shorter tour, start with the [engineering quick reference](engineering-quick-reference.md).

Each decision records the failure it addresses, the alternative, its cost and a test or release check. All paths refer to this source tree.

## 1. Installation boundary

Shared tenancy would spread hosting costs over several teams, but a single authorization error could cross customer boundaries. Use one organization per database and installation. A generated singleton column enforces that limit. Every business query also uses the organization from the active session. The owner runs separate stacks for separate organizations. Revisit only if an operator needs to manage many installations.

[Schema](../migrations/001_initial.sql) · [Session lookup](../orenclocks/repositories/auth.py) · [Isolation and singleton tests](../tests/test_clock.py)

## 2. Deployment and routing

A managed-only service would require provider accounts. A stateless Flask app plus PostgreSQL supports a private Compose installation and an optional managed service. Keep the HTML shell, assets, JSON endpoints and health checks on one origin. Preserve Host through the edge and select the outside scheme explicitly. Trusting a fixed count of forwarded headers would couple security to one proxy topology.

This requires root-path hosting and separate TLS configuration. Revisit when an operator needs a subpath, rewritten public host or multiple trusted proxies. Test secure cookie flags, origin rejection, session revocation, direct navigation, wrong methods and unknown routes. A live provider test still requires its own authorization.

[Application](../orenclocks/__init__.py) · [Production image](../Dockerfile) · [Compose](../compose.yaml) · [Routing tests](../tests/test_routing.py)

## 3. Local accounts and authority

Long-lived role claims can survive permission changes. Use random opaque cookies with hashed database tokens, active-account checks, CSRF protection and server-side revocation. For a business write, lock the actor first, then re-read and lock the session before claiming a key. This prevents a queued action from replaying after a concurrent revocation.

Each request needs a database lookup. Concurrent writes for one actor queue. Review connection pooling or an identity provider if authentication load or account provisioning becomes a burden.

[Authentication](../orenclocks/services/auth.py) · [Session queries](../orenclocks/repositories/auth.py) · [Revocation race test](../tests/test_routing.py) · [Demotion test](../tests/test_management.py)

## 4. Phase-level time and stale actions

A daily job total hides how the work was divided. Store a continuous interval per assignment. An explicit switch closes and opens at the same database instant. Selecting whichever shift is open during clock-out could close a later shift from a stale tab. Require the expected entry ID and condition the update on organization, worker, open state and validity.

The browser must refresh status and carry the ID. A partial unique index protects open shifts. A second exclusion constraint prevents overlapping historical edits and requires `btree_gist`. Review only if the team intentionally splits simultaneous time across activities.

[Clock rules](../orenclocks/services/clock.py) · [Conditional update](../orenclocks/repositories/clock.py) · [Three-plus-five, stale tab and concurrency tests](../tests/test_clock.py)

## 5. Durable business rejections

Retrying an earlier conflict after conditions change can create unintended paid time. Persist successful responses and definitive 409 business conflicts. Bind an actor-scoped UUID to an operation and keyed fingerprint. Use a savepoint for business changes so a known conflict can roll back a failed insert and still commit the rejection. Invalid input and permission failures do not reserve the key. Unexpected failures abort everything.

A new action after a conflict needs a new key. Full responses expire after 90 days. Keep tombstones indefinitely, which requires capacity monitoring and the original signing key during recovery. Review retention with operators as usage grows. Recovery from a backup cannot restore keys committed after the backup point. Reconcile those actions before allowing manual retries.

[Action service](../orenclocks/services/actions.py) · [Receipt queries](../orenclocks/repositories/receipts.py) · [Retry UI](../orenclocks/static/pending.js) · [Duplicate, expiry, lost-response and commit tests](../tests/test_clock.py)

## 6. Corrections and audit integrity

An in-place edit would erase what the worker recorded. Void the previous row, link a replacement, and require an explanation and audit event in the same transaction. An entirely missed interval has its own audited supervisor operation. A time-only correction may keep a historical assignment. A reassignment must be valid now. Terminal password recovery uses the affected user as the audit target with no signed-in actor.

This grows history and requires explicit exclusion of voids. The trigger prevents ordinary modification of audit rows. An operator with ownership rights can alter the database. Consider independent retention or a separate migration role if stronger tamper resistance becomes necessary.

[Correction rules](../orenclocks/services/management.py) · [Operator attribution](../migrations/002_operator_audit.sql) · [Correction tests](../tests/test_management.py) · [Audit failure test](../tests/test_clock.py)

## 7. Reporting boundaries

Splitting time by overlap is useful for daily allocation. Costing uses the full duration of a completed, valid entry in the period where it started. Convert both local date boundaries separately, then compare UTC instants. Group by stable job and phase IDs and sum elapsed durations before rounding. CSV uses the same query.

Overnight work stays in the starting period. A time zone change can move prior work between reports. Revisit with a separate, explicitly labeled overlap report if daily allocation becomes a requirement.

[Report service](../orenclocks/services/management.py) · [Report SQL](../orenclocks/repositories/management.py) · [Export](../orenclocks/http/exports.py) · [Boundary tests](../tests/test_management.py)

## 8. Installation and recovery

Automatic schema upgrades during web startup risk races and make rollbacks harder. The operator runs ordered, checksummed SQL explicitly behind a migration lock. Direct SQL keeps this small schema easy to inspect and avoids an ORM migration dependency. The trade-off is manual migration authoring and forward recovery. An incompatible rollback uses an isolated restore.

A generated project name prevents accidental reuse of a volume. Operator secrets and dumps live outside version control. Startup is more involved than a single container. Review the migration runner when an upgrade needs long-running backfills or nontransactional DDL.

[Database runner](../orenclocks/db.py) · [Operator commands](../ops/clock.py) · [Wrapper tests](../ops/test_operator.py) · [Recovery drill](verification.md)

## 9. Supervised work

A worker whose phone is unavailable still needs an accurate start time. Giving supervisors full admin access would also let them change roles and reset passwords. Crew offers two narrower operations. Supervisors can attach an existing or new phase to an active job and can act on a worker's live shift. The existing `manager` role keeps its stored identifier. Job creation, global phase changes and assignment removal remain administrative.

The actor owns the receipt and audit event. The worker owns the entry. Both user rows are locked in ID order, and the server verifies the target before replay. Supervisor punches use the same time rules as personal punches and include a reason. This adds a confirmation step and can briefly queue competing requests. Revisit if separate crews need different supervisor assignments within an organization.

[Crew permissions](../orenclocks/services/board.py) · [Clock rules](../orenclocks/services/clock.py) · [Phase rules](../orenclocks/services/phases.py) · [Live shift tests](../tests/test_supervised_clock.py) · [Phase tests](../tests/test_supervisor_phases.py)

## 10. Account deactivation

Removing a worker from the board mid-shift can hide open time. Automatically ending the shift would guess when the work ended. Reject the disable action until the entry is closed or corrected. The account stays active, so an urgent access removal requires prompt resolution of the shift.

PostgreSQL enforces the rule even for a direct database write. An open, nonvoided entry generates a true value that must match its worker's active flag. A closed or voided entry generates NULL, so it retains its worker reference without requiring the account to stay active. This costs an extra index and a table rewrite at upgrade. Revisit if the product needs a separate emergency sign-in suspension.

[Database constraint](../migrations/003_active_worker.sql) · [Account changes](../orenclocks/services/management.py) · [Direct SQL tests](../tests/test_clock.py) · [Deactivation races](../tests/test_supervised_clock.py)

## 11. Local date and time corrections

Changing a January date to July could carry a winter UTC offset into summer. Letting the browser convert a local time would instead depend on the supervisor's device zone. The picker sends local minutes and the zone shown to the user. After checking for a receipt, the server locks the organization setting and resolves each changed endpoint with its own date. A skipped minute requires a different time. A repeated minute requires an explicit choice. Existing absolute-time API requests remain valid.

Manual edits have minute precision. Omitting an unchanged endpoint preserves its original precision. Revisit if work records require second-level manual adjustments or jobs in different zones within one organization.

[Time conversion](../orenclocks/services/local_times.py) · [Write path](../orenclocks/services/management.py) · [Time zone and replay tests](../tests/test_local_times.py)

## 12. Job filters on Crew

A row of buttons for every job pushes the roster off a phone screen. Show headcounts for the busiest jobs and offer a searchable list for the rest. Filter the existing authorized snapshot by job ID so totals, names and assignment details share a timestamp. Only the finder needs the full active job list. Include staffed jobs from the snapshot even after archival so supervisors can still close those shifts.

Off-clock people have no current assignment. Keep them in a separate team-wide list and collapse it when filtering. Refresh keeps the selection and sign-out clears it. This design loads the full roster. Revisit server-side search and paging if roster size or refresh time becomes a problem.

[Crew interface](../orenclocks/static/crew.js) · [Roster tests](../tests/test_board.py) · [Browser checks](verification.md)

## 13. Stale review forms and supervisor scope

A worker can close a shift while an editor still sees it as open. Locking by ID alone allowed the stale form to remove those hours. Require the original end value on a new correction or void, including null for an open entry. A closed or switched entry retains its ID and changes its end. Other corrections replace the row and void the original. These two checks detect both changes without introducing a version counter. Revisit if more fields become editable in place.

Supervisors may review all entries but can only adjust worker records. Checking the current target role before replay can prevent a previously successful result from being returned after a promotion. That is preferable to disclosing a privileged entry. Revisit if organizations need separate approval roles or assigned crews.

[Review service](../orenclocks/services/management.py) · [Race and permission tests](../tests/test_review.py)

## 14. Recovery and pending writes

Restoring an earlier database can discard a committed action and allow a later entry to reuse its ID. A restored receipt can still settle the original request. For unseen actions require the database generation recorded when the action began. Reject stale or missing generations before mutation. This also protects operations that do not carry entry IDs. A stable ID on each time entry alone would leave those operations unprotected.

Generation survives ordinary restarts. The supported restore procedure generates a new value and invalidates sessions. This requires custom clients to persist one additional header and operators to reconcile requests without surviving receipts. Revisit if adding replication, point-in-time recovery or offline queues.

[Migration](../migrations/004_recovery_generation.sql) · [Action transaction](../orenclocks/services/actions.py) · [Restore](../ops/clock.py) · [Recovery tests](../tests/test_recovery.py)

## 15. Consistent report and session reads

Parallel requests could show totals that disagreed with the visible records. One read-only repeatable-read transaction supplies each detail page, its whole-period totals and the organization zone. Changing pages or downloading a CSV starts a new snapshot, so intervening corrections can change totals. Revisit if operators need immutable exports.

Changing accounts in another tab invalidates the current browser session's outstanding requests. A previously loaded tab also supplies its session token check on API reads. Unrecognized errors retain pending requests even when an intermediary returns a plausible conflict. Maintaining a list of known errors costs additional client work whenever the API changes. Revisit if the protocol gains an explicit response type for all validation failures.

[Report query](../orenclocks/repositories/management.py) · [Review test](../tests/test_review.py) · [Browser client](../orenclocks/static/app.js) · [Browser tests](../tests/browser.cjs)

## 16. Following an entry through corrections

A corrected entry receives a new ID and a void disappears from reports. A list filtered by the current ID would hide earlier decisions. The read-only viewer walks the existing replacement links in both directions, restricting every hop to the same organization and worker. The feed uses the change date, with ID breaking ties for pagination. Supervisors see time history for current worker accounts. Admins also see setup and elevated accounts. Only selected snapshot fields leave the server. A later promotion can change who can see earlier notes. Revisit if historical role-based access or exact historical labels become necessary.

[Feed and chain queries](../orenclocks/repositories/audit.py) · [Projection](../orenclocks/services/audit.py) · [Indexes](../migrations/005_audit_history.sql) · [History tests](../tests/test_audit.py)

## 17. Individual hours and exports

Summing phase rows can double-count people and compound rounding. The database narrows entries by worker before grouping and computes the summary from elapsed seconds in the same snapshot. Individual exports add identity and an optional itemized download with local offsets. Both CSV formats append stable job and phase IDs so a rename or reused label cannot confuse historical joins. Importers that expect an exact column count need an update. Revisit if customers need a versioned interchange format.

[Queries](../orenclocks/repositories/management.py) · [Downloads](../orenclocks/http/exports.py) · [Worker report tests](../tests/test_worker_reports.py)

## 18. Diagnostics and privacy

A failed request needs a traceable reference even when no business action commits. Full access logs could include personal data, and using the audit table for request telemetry would tie troubleshooting to database availability. Each Flask response carries a fresh request ID. Bounded JSON fields on stderr connect it to the route, actor, outcome, timing and replay status. Diagnostic write failures leave the response intact. Rotation limits local retention, and a sanitized code alone may be insufficient for debugging. Revisit when operators need cross-host correlation or a longer retention policy.

[Request hooks](../orenclocks/observability.py) · [Container settings](../compose.yaml) · [Logging tests](../tests/test_observability.py)

## 19. Personal passwords

An administrator who sets a permanent password could continue signing in as a worker. New accounts and administrative or operator resets use temporary passwords. These sessions can inspect their own session, change the password or sign out. The first owner chooses a personal password at bootstrap. Existing users keep their passwords on upgrade.

Changing a password requires the current one and a different replacement. The server limits failed attempts. A successful change updates the password, records an audit event and revokes that user's sessions in one transaction. The user must sign in again on each device. Revisit if installations need self-service activation or an external identity provider.

[Migration](../migrations/006_passwords.sql) · [Access checks](../orenclocks/http/auth.py) · [Password changes](../orenclocks/services/auth.py) · [Rotation and concurrency tests](../tests/test_passwords.py) · [Operator reset test](../tests/test_routing.py)

## 20. Shared screens and session expiry

Waiting for a logout reply left reports and notes visible during an outage. The browser now clears the screen immediately, records a local lock across reloads and warns if server revocation is unconfirmed. A returning tab conceals data while rechecking its session. The browser locks after 15 minutes without input. PostgreSQL separately enforces 15 minutes without authenticated activity and an absolute 14-day limit. Sessions predating activity tracking expire on upgrade.

A local lock protects the screen while the server session may still exist. Active requests update the session row and long pauses require sign-in again. Revisit these limits for dedicated kiosks or long-running field workflows.

[Screen lock](../orenclocks/static/session.js) · [Session queries](../orenclocks/repositories/auth.py) · [Idle expiry tests](../tests/test_passwords.py) · [Browser tests](../tests/browser.cjs)

## 21. Reconciling uncertain requests

Retyping an omitted password or reason can change an action that never reached the server. Personal punches retain their exact payload, key and generation for manual retry. For setup, corrections and assisted punches the browser saves only a reference. It handles damaged records separately so one unreadable value cannot hide valid retries.

A read-only check could miss a delayed request. After confirmation the browser sends `POST /api/actions/reconcile` with `{}` and the original `Idempotency-Key`. The server takes the actor lock used by writes and returns only that actor's outcome within the organization. A saved receipt yields `applied`, `rejected` or `expired`. An unseen key becomes permanently `cancelled`. A delayed copy then receives 409. Cancellation requires a new deliberate action if the work is still needed. After recovery a missing receipt cannot settle what happened before the backup was restored. Revisit for offline synchronization.

[Pending actions](../orenclocks/static/pending.js) · [Route](../orenclocks/http/actions.py) · [Reconciliation](../orenclocks/services/actions.py) · [Delayed request and race tests](../tests/test_reconcile.py)

## 22. Concurrent organization edits

Saving a stale name form could undo another administrator's time-zone change and move entries between report dates. Each new edit sends only changed fields and their original values in `expected`. The server checks those values under the organization lock. Independent edits merge. A conflicting edit receives a replayable 409 and requires a refresh. A single revision number would also reject unrelated changes. Field comparisons cannot detect a change followed by a return to the original value. Revisit if that distinction matters.

[Settings form](../orenclocks/static/management.js) · [Locked update](../orenclocks/services/management.py) · [Merge, conflict and legacy replay tests](../tests/test_management.py)

## 23. Report size and pagination

Loading every shift into a phone and buffering a second copy of each CSV scales poorly. Reports cover at most 366 days. The detail view reads 50 entries per page, ordered by start time and ID. The server verifies each cursor against the selected worker, period and visible entries. Summaries always cover the full selection.

Grouped results and itemized exports are limited to 10,000 rows each. The server checks one extra row so it can reject oversized requests before sending a partial file. It releases the database connection before sending CSV chunks. Operators may have to split a large period. Revisit for background exports or sustained high volume.

[Report limits](../orenclocks/services/management.py) · [Cursor queries](../orenclocks/repositories/management.py) · [CSV output](../orenclocks/http/exports.py) · [Paging, limits and export tests](../tests/test_worker_reports.py)

## 24. Installation verification and container maintenance

An unrelated HTTP listener could answer a health probe and an incomplete installation could have a valid schema. Verification now checks the selected project and port, both expected JSON responses and an active administrator. Schema checks remain independent so they can run before account creation. The additional checks assume a single app service on host loopback. Revisit if a supported topology uses multiple app instances.

The base images included high-severity package findings with available fixes. We kept the PostgreSQL 17 Bookworm base to preserve data-directory and locale compatibility, pinned upstream image digests, applied targeted Debian updates and rebuilt gosu with a patched Go toolchain. A new database build takes more time, disk space and network access. Debian upgrades come from the configured signed repositories at build time. Revisit the extra build steps when the upstream image incorporates these fixes. Review unresolved findings before using real data.

[Operator](../ops/clock.py) · [Operator tests](../ops/test_operator.py) · [Build](../Dockerfile) · [Scan results](verification.md#container-findings)

## 25. Team contacts and invitations

Putting contact details on the shared crew roster would expose them to supervisors. The admin directory rechecks access in the same snapshot as the account list. It returns optional email, open-shift state and the password-change requirement. A new account and a reset both require a password change, so the UI cannot infer a first sign-in. Login still uses the username. Email edits record a change flag and keep the address out of audit snapshots and response receipts.

Automatic delivery would require a messaging service and a trusted destination. **Copy invitation** builds a message locally from the site origin, username and password instructions. The admin verifies the recipient, sends the message and shares any temporary password separately. There is no delivery confirmation. Revisit if owners need verified addresses or tracked onboarding.

[Team interface](../orenclocks/static/team.js) · [Account rules](../orenclocks/services/management.py) · [Directory queries](../orenclocks/repositories/management.py) · [Contact and rollback tests](../tests/test_team_admin.py) · [Clipboard tests](../tests/browser.cjs)

## 26. Job identity, archival and duplication

Deleting a finished job would break references from past entries. Archive jobs and phases in place. Restore makes enabled links usable again when both ends are active. Stable IDs preserve the costing groups across renames. Optional job numbers and phase codes stay unique within each organization and catalog, ignoring case. Archiving keeps them reserved. Site addresses belong to the admin directory and stay out of action receipts and audit snapshots.

Rebuilding the same checklist by hand risks omissions. Duplication creates a fresh job and copies only enabled links to active phases under the source job lock. The new number and address must be supplied separately if needed. Time stays with the source. The two jobs can later diverge. Revisit if teams need centrally maintained templates or labels fixed at the time of work.

[Directory migration](../migrations/007_admin_directory.sql) · [Catalog rules](../orenclocks/services/management.py) · [Duplicate operation](../orenclocks/services/job_admin.py) · [Archive, identifier and copy tests](../tests/test_job_admin.py)

## 27. Saving a job's allowed phases

Saving one request per checkbox could leave a partially updated job. Replacing every link unconditionally could erase a supervisor's recent addition. One action supplies the original and desired sets of active phase IDs. The server locks the job and relevant phases, then compares the original set with the current enabled links to active phases. A mismatch records a replayable 409. An accepted save changes only the differences and commits each link's audit event with the receipt. Hidden links to archived phases survive.

Concurrent editors may have to review and submit their choices again, even if they touched different phases. Revisit if conflicts become frequent enough to justify merging edits. Race two admins, add a phase from Crew during editing and force a failure on the second audit event to check atomicity.

[Checklist](../orenclocks/static/jobs.js) · [Selection rules](../orenclocks/services/job_admin.py) · [Phase locks](../orenclocks/repositories/job_admin.py) · [Concurrency and rollback tests](../tests/test_job_admin.py)

## 28. Report filters and downloads

Filtering the current page in the browser would leave totals and downloads covering different work. Apply worker, job and phase IDs together in the organization-scoped SQL for summaries, grouped hours, entry pages, cursors and exports. Historical review includes archived assignments even when the active clock no longer offers them. Reject malformed or unknown selections before returning data.

An itemized job export can include several people's hours. Require a worker or job before producing that file. A phase-only search still supports grouped totals across jobs. Revisit if a broader itemized export needs its own permission. Compare both CSVs with the same archived job and phase, and reject a cursor from another selection.

[Report filters](../orenclocks/http/management.py) · [Report SQL](../orenclocks/repositories/management.py) · [CSV output](../orenclocks/http/exports.py) · [Filter and paging tests](../tests/test_report_filters.py)

## 29. A job import creates a whole batch or nothing

Entering jobs individually is slow. Updating existing records by a matching name could silently change historical report labels. The administrator previews a UTF-8 CSV, then confirms a create-only import of at most 50 jobs. The server checks the file again and commits one receipt for the batch plus a separate audit event for each new job. One conflict rolls back the entire batch. A retry replays that outcome.

Preview checks formatting. It cannot reserve names while the admin reviews them. A conflict requires correcting the file and submitting a new action. Revisit the batch limit if ordinary lists regularly need splitting. Exercise duplicate names, competing imports, an interrupted reply and an audit failure.

[Import rules](../orenclocks/services/job_admin.py) · [Import tests](../tests/test_job_import.py) · [Preview and interrupted reply](../tests/browser.cjs)

## 30. Attendance and long shifts

The gap between first in and last out can include breaks. Group matching entries by worker and local start date, sum elapsed time on completed entries and mark the day open while a matching entry remains open. This keeps phase changes visible in costing and counts the same work once in attendance. Days with no matching entries say nothing about scheduled work or absence.

Crew flags shifts open for 12 hours at the last refresh. This threshold is a review aid. The shortcut selects the start day even when a shift crosses a month boundary. A legitimate long shift can still trigger the reminder. Revisit the threshold if teams need different review intervals or splitting overnight work becomes a requirement.

[Crew](../orenclocks/static/crew.js) · [Attendance tests](../tests/test_attendance.py) · [Three-role workflow](../tests/test_supervised_clock.py) · [Month boundary check](../tests/browser.cjs)

## 31. A scheduled clock-out is an estimate

A forgotten punch can leave a worker on yesterday's job. A universal midnight stop would interrupt real night shifts. Each job can instead have an optional local cutoff. A supervisor can change it in Crew. Capture the next occurrence as a UTC instant on clock-in and carry it through phase changes on that job. A later settings change cannot shorten an open shift.

The container runs a timer. Worker row locks and a conditional update let multiple processes share the work. A late punch can resolve an overdue shift before the timer runs. The estimate and audit event commit together. The timer can run late during downtime. A scheduled end still needs a person to verify it, even when it happens to be accurate. Revisit a separate scheduler if request-driven hosting or a large backlog makes timing unreliable.

Test the exact boundary, lost replies, disabled rules, both sides of a repeated hour, skipped minutes, a locked worker and audit failure. Confirm that an unchanged end can be verified with a reason.

[Deadline and audit](../orenclocks/services/auto_close.py) · [Timer](../orenclocks/runtime.py) · [Punch path](../orenclocks/services/clock.py) · [Tests](../tests/test_auto_close.py)

## 32. Approve the hours a supervisor actually reviewed

Truncating a ten-hour day to eight would understate job costs. On flagged jobs, allocate elapsed time across phases in start order before applying any phase filter. Keep all ten hours. Show eight standard hours and two for review. A supervisor can correct an entry or approve the excess for that worker, job and local start day. This threshold cannot model a weekly rule or a combined limit across jobs. Revisit it if either becomes a requirement.

Approval checks the full set of entry IDs, permissions, time zone, closed shifts and verified ends under lock. Completed entries are immutable apart from voiding and replacement. An entry change removes the current approval in the same transaction. Even a small correction can require another review. The earlier decision remains in History. This avoids locking a whole period and keeps the correction path available.

Test two reviewers competing, a lost response, corrections that roll back, a phase filter and an approval replay after an edit. The replay must leave the changed day unapproved.

[Approval](../orenclocks/services/overtime.py) · [Database rules](../migrations/008_job_time_rules.sql) · [Concurrent review](../tests/test_overtime.py) · [Attendance and CSV](../tests/test_daily_review.py) · [Browser flow](../tests/browser.cjs)

## 33. Package the database setup script

A private checkout can make a host-mounted SQL file unreadable to PostgreSQL. The database directory then exists even though the app role was never created. Retrying startup skips initialization. Package the SQL with read permissions in the database image and set read permissions on the application files inside the image. The operator keeps the original host permissions. The SQL reads its password from the container environment at first startup.

This requires an image rebuild for changes to initialization. Existing installations still use migrations. Test a fresh checkout with a restrictive umask, a restart and an isolated restore. Revisit if the database image is distributed separately or a host needs custom initialization.

[Image build](../Dockerfile) · [SQL](../ops/init.sql) · [Packaging checks](../tests/install-docs.cjs)
