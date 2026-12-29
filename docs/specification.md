# Orenclocks · Product and backend specification

## What the clock records

A time entry represents one worker doing one phase of one job over a continuous interval. The crew board answers who is working where right now. The costing report answers how much completed time belongs to each job and phase.

One portable installation serves one organization. A browser, the application and PostgreSQL are sufficient at runtime. No location, background synchronization, hosted account or AI service is required.

### Acceptance example

Sam works on Bridge House from 8 a.m. to 4 p.m. At 11 a.m., Sam changes phase. Closing and opening at the same instant keeps the boundary exact.

| Job | Phase | Interval | Entries | Workers | Hours |
| --- | --- | --- | --- | --- | --- |
| Bridge House | Rough-in | 08:00–11:00 | 1 | 1 | 3 |
| Bridge House | Finishing | 11:00–16:00 | 1 | 1 | 5 |

There is one distinct worker across the job. Adding the two phase-level worker counts would double-count Sam.

## Roles and pages

| Page | Who can use it | What it does |
| --- | --- | --- |
| Time clock `/` | Every active account | Sign in, refresh status, clock in or out, switch phase and see the most recent 100 personal entries including voids |
| Crew `/board` | Supervisor, administrator | Find staffed jobs, clock people in or out, add phases to existing jobs and [set recurring cutoffs](#job-rules-and-overtime) |
| Jobs `/jobs` | Administrator | Manage jobs and the phase library, choose allowed phases, duplicate a job, archive or restore records and open crew or hours views |
| Team `/team` | Administrator | Find accounts, review access and password state, create or edit accounts, copy invitations and open individual reports or history |
| Reports `/reports` | Supervisor, administrator | Filter by dates, worker, job and phase. Export completed time, record missed time, correct or void entries and [review overtime](#daily-overtime) |
| History `/audit` | Supervisor, administrator | Review worker time changes, reasons and entry versions. Admins can also review elevated accounts and setup |
| Settings `/setup` | Administrator | Set the organization name and time zone |

The seven page routes serve the same application shell. No private data is embedded. The API enforces access even if someone bypasses browser navigation. Usernames are unique per organization and normalized to lowercase. The Supervisor label uses the `manager` role in the API and database.

Every role uses the personal clock for its own shifts. Supervisors can punch for active workers. Only an administrator can add, correct or void time for a supervisor or administrator. Administrators can punch for any other active team member. A supervisor can review all crew entries but can adjust only worker accounts. The server checks the target's current role on writes and again before replay. An assisted punch requires a reason, uses database time and records the signed-in actor separately from the worker.

The owner runs `python ops/clock.py create-admin` in a private terminal to create the organization and first administrator. The owner chooses a personal password and can sign in directly. There is no public registration endpoint.

Accounts created in Team and passwords reset by an admin or host operator use temporary passwords. The session reports `user.must_change_password`. When true, only session lookup, password change and logout are available after login. Other authenticated requests return 403 `password_change_required`. Choosing a personal password clears the flag and requires a new sign-in. Migration 006 expires older sessions and preserves existing passwords.

Deactivation, password changes and role changes revoke the affected sessions. Administrators cannot disable or demote themselves. Attempting to disable someone with an open, nonvoided shift returns 409 `open_shift`. The account stays active and visible on Crew. Close the shift or correct it in Reports, then submit a new disable action with a fresh key.

## One clock-in

```text
Phone              Flask HTTP             Clock service               PostgreSQL
  | Save key + body    |                       |                           |
  | POST /api/clock-in |                       |                           |
  |------------------->| Check session + CSRF  |                           |
  |                    |---------------------->| Lock worker, recheck      |
  |                    |                       | session, claim receipt -->|
  |                    |                       |                           |
  |                    |                       | Existing key? Replay or    |
  |                    |                       | reject mismatch / expiry  |
  |                    |                       |                           |
  |                    |                       | New key? Lock valid pair, |
  |                    |                       | use database time, insert |
  |                    |                       | entry + audit + result -->|
  |                    |                       |<------------------ COMMIT |
  |<-------------------| 201 and original body |                           |
  | GET /api/status -->| Read current state ------------------------------>|
  |<-------------------| Current entry or null                              |
```

The user and organization come from a revocable session. All personal queries include both identifiers. Role-restricted organization operations use the authenticated organization and a scoped target. A supplied actor or organization field is invalid.

Job and phase must exist together and both must be active for a new assignment. Existing open time can still be closed after the pair is disabled. A switch requires the expected open entry, closes it, opens a different assignment at the same instant and writes both audit events in one transaction. The phone offers a phase change on the same job. To move to a different job from the phone, clock out and select it.

## HTTP contract

All paths below are relative to the host root. Serve browser, assets and API on the same origin. The API expects JSON objects up to 32 KiB. Identifiers are positive integers. Unknown fields are rejected. Success returns 200 unless noted. Errors have `error` and `message`. Requests use exact paths without trailing slashes. Unknown paths return 404. Unsupported methods return 405.

Send the HttpOnly session cookie on all authenticated requests. Include `X-CSRF-Token` on every authenticated write, including logout. The browser also sends this token on authenticated JSON reads once it has a session. If supplied, it must match the current cookie. An account change in another tab clears the local view. In-flight writes may have committed.

For time and setup writes, send a UUID v4 `Idempotency-Key` per intended action and `X-Orenclocks-Generation` from the session's `generation` when that action was first created. Preserve both across retries. Login, personal password changes and logout are separate from business receipts.

### Session and worker operations

| Method and path | Input | Result |
| --- | --- | --- |
| `POST /api/login` | `username, password` | Session cookie, user profile, `generation` and `csrf_token` |
| `GET /api/session` | Cookie | User profile, `generation` and `csrf_token` |
| `POST /api/change-password` | `current_password, new_password` | Check current password, require a different one, record an audit event and revoke all sessions. Returns `{"signed_out":true}` |
| `POST /api/logout` | Empty JSON object `{}` | Revoke the current session and clear the cookie. Missing, malformed or nonempty bodies return 400 after authentication and CSRF checks, leaving the session active |
| `POST /api/actions/reconcile` | `{}` and original `Idempotency-Key` | Return `state` only. **Permanently cancel an unseen key** as described below |
| `GET /api/status` | None | `server_time` plus current `entry` or null |
| `GET /api/catalog` | None | Active jobs with allowed active phases |
| `GET /api/entries` | None | Latest personal entries, newest start first |
| `POST /api/clock-in` | `job_id, phase_id` | 201 with the new entry |
| `POST /api/clock-out` | `entry_id` | 200 with the closed entry |
| `POST /api/switch` | `entry_id, job_id, phase_id` | 201 with the new entry |

An entry includes `id`, `worker_id`, `job_id`, `phase_id`, `started_at`, `ended_at`, `voided_at` and `replaces_id`. Personal responses include the job and phase names. Time values are ISO 8601 instants with a UTC offset, or null where appropriate. Normal punches never accept timestamps from the browser.

### Supervisor and administrator operations

| Method and path | Input | Result |
| --- | --- | --- |
| `GET /api/board` | None | Snapshot time, time zone, on/off counts and active crew. Each member has a nullable `entry_id` and a viewer-specific `can_clock` flag. Also includes active job [cutoffs](#daily-cutoffs) |
| `PATCH /api/management/jobs/{job_id}/cutoff` | `auto_close_time, expected_auto_close_time` | Return `job_id` and the saved `auto_close_time` |
| `GET /api/management/phase-options` | None | Active jobs, including unassigned jobs, active phases and enabled pairs |
| `POST /api/management/job-phases` | `job_id` and exactly one of `phase_id` or `name` | 201, link an existing active phase or create and link a new phase atomically. Duplicate names and enabled pairs return 409 |
| `POST /api/management/clock-in` | `worker_id, job_id, phase_id, reason` | 201, the worker's new open entry |
| `POST /api/management/clock-out` | `worker_id, entry_id, reason` | Close only that worker's specified open entry. A stale target returns 409 |
| `GET /api/reports` | `start, end` and optional `worker_id`, `job_id`, `phase_id` | Job and phase rows with names, IDs, counts and hours, plus a period `summary` |
| `GET /api/management/attendance` | Same filters | One row per worker and local start day, with first in, last out, entry count, open count and completed hours |
| `GET /api/reports/attendance.csv` | Same filters | Daily attendance with local timestamps, offsets, period, time zone and selected filter IDs |
| `GET /api/reports.csv` | Same filters | Fresh grouped totals. Selecting a worker adds their ID and name |
| `GET /api/reports/entries.csv` | Same filters, with at least one of `worker_id` or `job_id` | One row per completed valid entry, with worker ID and name, job, phase, local timestamps with offsets, elapsed hours, period and zone |
| `GET /api/management/entries` | Same filters as reports plus optional `before` | `as_of`, `workers`, `jobs`, `phases`, `summary`, `rows`, up to 50 nonvoided `entries` including open time, and nullable `next_before` |
| `POST /api/management/overtime/approve` | `worker_id, job_id, day, timezone, entry_ids` | 201, [approve one job day](#daily-overtime) across all phases |
| `GET /api/management/audit` | `start, end`, optional `worker_id`, `kind` and `before` | Newest 30 visible events, eligible workers, zone and nullable `next_before` |
| `GET /api/entries/{id}/history` | Any version's entry ID | All visible events for the original, replacements and voids in chronological order |
| `POST /api/management/entries` | `worker_id, job_id, phase_id, started_at, ended_at, reason` | 201, audited complete missed entry |
| `POST /api/entries/{id}/correct` | `reason`, `expected_ended_at` and changed time, job or phase fields | 201, replacement referencing original |
| `POST /api/entries/{id}/void` | `reason, expected_ended_at` | 200, voided entry |

For both correction and void, copy the original `ended_at` into `expected_ended_at` exactly, including fractional seconds. Send JSON null for an open entry. The server compares it after locking the entry. If a worker has since clocked out or changed phase, the server saves a 409 `stale_entry` response. Review the latest record before making a new request. Older receipts can still replay their original requests.

### Reading reports and history

Every entry must match all selected filters. A phase alone spans jobs. A job alone spans phases and workers. Adding a worker restricts either view to that person's time. Shortcuts replace the selected filters without putting them in the page URL. **Review hours** for a shift open at least 12 hours selects the shift’s local start day. People with past entries remain selectable after deactivation. The job and phase lists include archived records with `id`, `name` and `active`. Disabling a link preserves its historical entries.

The maximum report period is 366 calendar days. Supply each ID once as a positive decimal integer. Unknown keys, duplicate parameters, blank or malformed IDs return 400. An unavailable worker, job or phase returns 404. Both JSON reports return `summary.worker` (null for all crew), `entry_count`, `distinct_workers`, `open_count` and `total_hours`. Only `open_count` includes unfinished time. A worker in several phase rows counts once in the summary.

Detail pages sort by descending start instant and entry ID. Each entry includes worker ID and name, `local_times`, `elapsed_hours` and `can_revise`. Pass `next_before` as `before` with unchanged filters until null. If the anchor was voided or no longer matches, 400 `invalid_before` means restart from page one. Each page takes a fresh snapshot. The totals and summary cover the entire selected period in that snapshot.

The [totals and entry CSVs](../orenclocks/http/exports.py) rerun the full filtered query across all pages, escape formula-like text and append stable `Job ID` and `Phase ID` columns after `Time zone`. Filenames include the selected IDs and dates. The totals CSV accepts any combination of optional filters. The entries CSV requires a worker or job and otherwise returns 400 `invalid_worker_id`. Only the JSON detail page accepts `before`.

Daily attendance uses the same nonvoided entries and period. It includes matching open entries in the count, returns null for `last_out` while one is open and sums elapsed time on closed entries only. The CSV leaves an open last-out field blank. No matching work means no row. Gaps between entries add no time. An overnight entry belongs to the local date on which it started. See [attendance tests](../tests/test_attendance.py).

Grouped reports allow up to 10,000 rows in JSON or CSV. A detailed CSV can contain up to 10,000 completed entries. Larger results return 400 `report_too_large` before sending partial data. Narrow the dates or add a filter. See [report filter tests](../tests/test_report_filters.py).

History filters on the **event timestamp** using the same local date convention. For example, a Friday correction to a Monday shift appears in Friday's History. The corrected hours appear in Monday's report if the start is still on Monday. A worker filter selects the person whose time changed. Use `kind=all` (default), `time` or `setup`. Only admins can request setup. Supervisors see events about people who currently have the worker role, including inactive workers. Entry history spans all dates. It follows corrections in either direction from the requested version. Switching phase starts a separate entry.

Each event includes `id`, `occurred_at`, `action`, entity type and ID, actor and worker IDs and names where available, reason, and filtered before/after snapshots. Host actions can have a null actor. Password changes expose only an indicator. People are labeled with current display names and stable IDs. Punch snapshots retain recorded job and phase names when present. ID-only records use current catalog labels. Feed pages sort by descending event time and ID. Pass the returned `next_before` as `before` with unchanged filters and stop at null. Refresh to see new changes.

### Manual times

The editor shows dates and times in the organization's configured IANA zone. For each endpoint, `local_times` supplies a `local` value in `YYYY-MM-DDTHH:MM` format and, for repeated minutes, the stored `fold` and both `choices`. An open entry has a null end. The editor normally sends only changed fields so untouched instants keep their seconds and fractional precision.

For a local-time write, include `timezone` from the report response and supply the changed `started_at` or `ended_at` as local minutes. The server checks this zone against the organization's current setting before resolving each date independently. A mismatch returns 409 `timezone_changed`. Review the refreshed times before making a new request. Saved receipts still replay their original result.

- A skipped minute returns 400 `nonexistent_time`. Choose a valid time.
- A repeated minute returns 400 `ambiguous_time` with `choices` keyed by endpoint. Resubmit with `started_fold` or `ended_fold` only for those endpoints. Integer 0 means the first occurrence and 1 means the second.
- API clients that omit `timezone` must send explicit ISO 8601 offsets or `Z`. These continue to represent absolute instants. The server rejects mixed formats.

A reason is required and limited to 500 characters. Completed entries must end after the start and no later than server time. The database rejects overlapping valid time. Correcting an open record requires its end time. A time-only correction can retain an archived assignment. Reassigning it requires a currently allowed pair. A void or correction preserves the prior row, marks it void and excludes it from totals. A rejected replacement leaves the prior row valid.

### Job rules and overtime

Admin job creation and PATCH accept two independent rules. The boolean `review_after_8h` defaults to false. The recurring `auto_close_time` accepts a 24-hour `HH:MM` string (`00:00`–`23:59`) or null (off, the default). Import and duplication always start with both rules off. Omitting a rule on PATCH preserves it. See [job rule tests](../tests/test_job_rules.py).

#### Daily cutoffs

`GET /api/board` returns `cutoffs`, an array of `job_id` and `auto_close_time` pairs for every active job, including those without phases. The Crew cutoff endpoint accepts active jobs only. A missing job returns 404. An archived job returns 409 `inactive_pair`, though administrators can still edit it through the admin job endpoint.

On either PATCH, send the previously read `expected_auto_close_time` with the new `auto_close_time`, even when either is null. For example, `{"auto_close_time":"18:00","expected_auto_close_time":null}` enables a 6 p.m. cutoff on a job with none. Omit the expectation on creation or when editing unrelated fields. Malformed inputs return 400 `invalid_body`. A mismatch saves 409 `stale_settings`. A successful change records `jobs.update`.

At clock-in, the [clock service](../orenclocks/services/clock.py) saves the next cutoff strictly after the start as `auto_close_at` in UTC. It uses the organization’s time zone, choosing the earliest future occurrence of a repeated minute or the first valid minute after a gap. Personal entries expose the deadline only while open. A same-job phase switch preserves the original deadline or its absence. Later cutoff or time-zone changes leave open shifts unchanged.

The [timer](../orenclocks/runtime.py) catches up after restart. A fresh punch can also resolve a due shift under the worker lock. The [automatic clock-out](../orenclocks/services/auto_close.py) records the saved deadline as `ended_at`, sets `estimated_end: true` and writes `system.auto_close` atomically. A late clock-out or switch targeting that entry returns 409 `stale_entry`.

Estimated entries count toward completed hours. Details flag `estimated_end` when true. Attendance, grouped rows and the report summary include `estimated_count` when positive. CSVs with estimates add `Estimated end` (Yes/No) on entries or `Estimated ends` (count) on totals and attendance. Corrections require explicit `ended_at` and a reason, even to verify the identical end. The replacement clears the estimate. See [cutoff tests](../tests/test_auto_close.py).

#### Daily overtime

The current `review_after_8h` setting applies to historical reports. [Attendance](../orenclocks/repositories/management.py) allocates completed seconds chronologically per worker, job and local start day before filtering phases. Ten hours on one enabled job yield 8 standard and 2 pending or approved. Recorded hours and phase costing remain intact.

Matching days with an enabled job include `standard_hours`, `review_hours` and `approved_hours`. Jobs without the rule contribute entirely to standard hours on mixed days. Attendance CSV adds `Standard hours`, `Hours to review` and `Approved OT hours` when applicable, leaving these cells blank on unaffected days. See [daily review tests](../tests/test_daily_review.py).

`GET /api/management/entries` adds an `overtime` array for visible days over eight hours on enabled jobs. A phase filter selects days but each snapshot covers all phases. **Review day** selects that worker, job and day and clears the phase filter before approval.

Each snapshot includes `worker_id`, `worker_name`, `job_id`, `job_name`, `day`, `entry_ids`, `total_hours`, `overtime_hours`, `open_count`, `estimated_count`, `can_approve` and nullable `approved_by`, `approved_by_name`, `approved_at`. The server sets `overtime_limited: true` when it omits snapshots exceeding 1,000 completed IDs per group or 10,000 across the report.

The [approval request](../orenclocks/http/overtime.py) uses the snapshot's worker, job, `day` (YYYY-MM-DD), report `timezone` and `entry_ids` (1–1,000 distinct positive completed entry IDs in ascending order). Supervisors may approve only workers. Administrators may approve any other account. Self-approval returns 403. Open or estimated entries block approval. The server rechecks the full day and computes the duration. A changed, ineligible or already approved snapshot returns 409 `stale_overtime`.

Success returns 201 with the submitted fields plus `overtime_hours`, `approved_by` and `approved_at`. The [approval](../orenclocks/services/overtime.py), audit event and receipt commit together. [Migration 008](../migrations/008_job_time_rules.sql) keys `overtime_approvals` by organization, worker, job, local day and time zone. A trigger removes affected approvals when entries change. History retains the reviewed snapshot. See [approval tests](../tests/test_overtime.py).

### Administrator configuration

| Resource | Methods | Fields |
| --- | --- | --- |
| `/api/admin/organization` | GET, PATCH | Change `name` or IANA `timezone` with `expected` values |
| `/api/admin/users` | GET, POST | List accounts or create one with `username, display_name, role, password` and optional `email`. Creation returns 201 |
| `/api/admin/users/{id}` | PATCH | `display_name`, `role`, `active`, `email` or a temporary `password` for another user |
| `/api/admin/jobs` | GET, POST | List jobs or create one with `name` and optional `job_number`, `site_address` and [job rules](#job-rules-and-overtime). Creation returns 201 |
| `/api/admin/phases` | GET, POST | List phases or create one with `name` and optional `code`. Creation returns 201 |
| `/api/admin/jobs/{id}` and `/api/admin/phases/{id}` | PATCH | Any creation field for that item, or `active` to archive or restore it |
| `/api/admin/jobs/import/preview` | POST | Parse `csv` text without changing data or reserving names. Requires admin access and CSRF, with no action receipt |
| `/api/admin/jobs/import` | POST | Validate `csv` again and create the full batch with one idempotency key. Returns 201 with the count in `created` |
| `/api/admin/job-phases` | GET, PUT | List links or set `job_id, phase_id, active` for one pair |
| `/api/admin/jobs/{id}/phases` | PUT | Replace allowed phases with `phase_ids` and the original `expected_phase_ids`. Returns the job summary and saved selection |
| `/api/admin/jobs/{id}/duplicate` | POST | Supply a new `name` and optional `job_number`, `site_address`. Returns 201 with the new job summary and copied selection |

Names are 1–100 characters after trimming. Usernames use 3–64 letters, digits, dots, underscores or hyphens. Passwords use 12–128 characters and scrypt hashes. Roles are `worker`, `manager` and `admin`. PATCH needs at least one permitted field. No API returns password hashes.

#### Settings

For an organization PATCH send only the edited fields and their original values in `expected`. A rename can send `{"name":"Grove","expected":{"name":"Cedar Workshop"}}`. An unrelated time-zone change is preserved. Missing or malformed expectations return 400. If any supplied original no longer matches the locked row, the server changes nothing and stores 409 `stale_settings`. Refresh Settings before starting a new action. Existing receipts from older versions can still replay.

#### Team

The [directory](../orenclocks/repositories/management.py) lists `id`, `username`, `display_name`, `email`, `role`, `active`, `must_change_password`, `open_shift` and `has_entries`. The last two flags distinguish a current nonvoided shift from any history, including voids. Use `/api/change-password` for your own password. **Copy invitation** includes the sign-in address, username and instructions for the current password state. The administrator sends it and shares any temporary password separately.

Administrators can optionally record a team member's email for reference. Sign-in uses the username. Orenclocks sends no email. Supply one ASCII address up to 254 characters, omit it on PATCH to preserve it, or send null or an empty string to clear it. Invalid input returns 422 `invalid_email`. Only the administrator directory returns the email address. Write responses and saved receipts omit it. History records an `email_changed` flag. See [Team tests](../tests/test_team_admin.py).

#### Jobs and phases

Job numbers and phase codes accept up to 40 characters each. Site addresses accept up to 250. These fields use trimmed, printable single-line text. Omit a field on PATCH to preserve it, or send null or a blank string to clear it. Job numbers and phase codes are each unique within the organization ignoring case, including archived items. A duplicate name, number or code returns 409 `name_taken`. Only the administrator jobs list returns a saved site address. The import preview shows addresses from the uploaded file. History can show numbers, codes and an `address_changed` flag.

Use the [CSV template](../orenclocks/static/jobs-template.csv) with 1–50 single-line records. The three headings and their order must match. Each row requires a name and two optional values. Use UTF-8 and keep the complete JSON request within 32 KiB. Preview checks the file format. Saving checks uniqueness in PostgreSQL, including archived jobs. One duplicate returns a replayable 409 with the row number and rolls back the batch. Jobs start with no assigned phases. See [import tests](../tests/test_job_import.py).

**Save phases** sends two lists of distinct positive IDs. For example, `{"expected_phase_ids":[2,5],"phase_ids":[5,7]}` removes phase 2, keeps 5 and adds 7. The [service](../orenclocks/services/job_admin.py) locks the job and relevant phases, then compares the expected set with the currently enabled links to active phases. A mismatch saves 409 `stale_job_phases` without changing any links. Refresh and review before submitting a new action. Selecting an archived phase returns 409 `inactive_pair` if the expected set matches. Unknown IDs return 404.

An empty selection removes all active choices. Links to archived phases survive a checklist save and can become available again on restore. Both the checklist and single-link API require active jobs and phases. Restore an archived record before editing its links. Archiving a job or phase preserves earlier entries and allows an open shift to end.

**Duplicate** creates an active job using the source's enabled links to active phases at the time of the operation. The source may be archived. Time entries, job number and site address stay with the original. New details come from the request.

Both operations return `job` with `id`, `name` and `active`, plus sorted `phase_ids`. Each changed link records a `job_phase.set` event. Duplication also records `jobs.create`. All writes, events and the receipt commit together. A failed audit rolls back the entire action. See [job transaction tests](../tests/test_job_admin.py).

## Retries and failure behavior

One UUID identifies the intended action. Before submission the browser saves its key, label, generation and time under the organization and account. Only personal punches also store their exact request for manual retry. For setup, corrections and assisted work the browser can reconcile the key without storing names, passwords or reasons. Pending records survive sign-out on that browser profile. Clearing storage cannot cancel a delayed request.

| Condition | Response and effect |
| --- | --- |
| First successful business write | Save status, JSON body and required audit events in the same commit |
| Same scoped key, operation and payload | Return the original status and body with `Idempotency-Replayed: true`. A first result carries `false` |
| Same key with changed operation, target or payload | 409 `key_mismatch`, retain original receipt |
| Missing or stale generation, no receipt | 409 `generation_changed`. No mutation. Reconcile before starting another action |
| Unrecognized response or business conflict missing a receipt indicator | Preserve the pending record. Check current state before retry or reconciliation |
| Already clocked in, stale target, archived assignment or overlap | Save the definitive 409. A fresh deliberate action needs a fresh key |
| Malformed input, missing key, unknown pair or missing resource | 400, 404 or 422. No terminal receipt |
| Invalid session, role or CSRF | 401 or 403 before replay. No receipt disclosed |
| Simultaneous requests | Serialize by actor. The second identical request replays. Different keys must each satisfy the business rules |
| Lock timeout, database fault, dropped connection or proxy error | An unknown commit may already have succeeded. Retry only with the exact original request and key, or reconcile |
| After 90 days | Ordinary receipts return 410. Pruning removes their bodies but retains keys and fingerprints permanently |

The request fingerprint is an HMAC over canonical JSON. The operation is checked separately. The database key is organization, actor and UUID. A worker lock orders competing actions. A savepoint rolls back any partial business writes before saving a known conflict. Other failures abort the whole transaction. PostgreSQL lock waits are limited to four seconds and normal statements to fifteen seconds. A connection error can reach the caller after a commit. A receipt resolves that uncertainty.

**Reconciliation is a final decision.** Send `POST /api/actions/reconcile` with the same account, its current session and CSRF token, the original key and `{}`. No generation header is required. It uses the same lock and key as the original action. If the original commits first, the response reports `applied` or `rejected`. An expired result reports `expired`. These states disclose no target or receipt body.

If reconciliation claims the key first, it saves a cancellation and returns `cancelled`. Later business requests using that key return 409 `cancelled_key`. Repeating reconciliation with the same key is safe, including after a lost reply. Check current records before starting a fresh action, especially after recovery or receipt expiry.

**Two important cases**

1. A opens a shift. B is rejected because A is open. Closing A and retrying B replays 409. There are zero open shifts.
2. An 8 a.m. clock-in commits and its response is lost. Another device clocks out at 4 p.m. A 4:05 retry of the morning key returns the original 201. The separate status call reports zero open shifts.

A phone tap that never reached the server creates no historical record. A manual retry may execute for the first time at the current server time. The interface warns about this before retry. A supervisor can record verified missed time separately with a reason.

## Periods and costing

Reports use `start=YYYY-MM-DD&end=YYYY-MM-DD` with an exclusive end. Convert each local midnight independently to UTC using the organization time zone. Include completed, nonvoided entries whose start is in `[start, end)`. Sum elapsed seconds before converting to hours. The API rounds each aggregate to four decimals. The screen shows two. A short entry can display as 0.00 hours.

- An entry starting exactly at the end belongs to the next period. Open time is visible in crew review and excluded from cost totals.
- An 11 p.m.–1 a.m. shift contributes two hours to its start day. An overlap report would assign one hour to each day. This release implements the start-day method.
- Spring and autumn time changes can make the day 23 or 25 hours long. The two occurrences of 1:30 a.m. on a fall-back day can be an hour apart. Elapsed time is computed from instants.
- Changing the organization zone changes historical date grouping. Renaming a job or phase updates its displayed label. Stable IDs preserve group identity.

## Database invariants

| Table | Responsibility and constraints |
| --- | --- |
| `organizations` | One row enforced by a generated unique constant. Owner-selected name and time zone |
| `users` | Organization-qualified identity, unique normalized login, optional contact email, constrained role, active and mandatory password-change flags |
| `sessions` and `login_attempts` | Hashed opaque session tokens, last activity, expiry and per-login failure counters |
| `jobs` and `phases` | Organization-scoped names, active flags and optional site address on jobs. [Migration 007](../migrations/007_admin_directory.sql) adds unique indexes for non-null job numbers and phase codes |
| `job_phases` | Composite key and foreign keys restrict combinations to one organization |
| `time_entries` | Qualified worker and pair foreign keys, UTC instants, positive duration, optional void and replacement link. An estimated end must match the stored cutoff |
| `overtime_approvals` | One current approval per organization, worker, job, local date and zone. Approver and worker must differ. Entry changes reopen review |
| `audit_events` | Actor, target, before and after values, timestamp and reason. Trigger rejects updates, deletes and truncation |
| `recovery_state` | A single random generation ID. Remains stable through restarts and changes on recovery |
| `action_receipts` | Scoped UUID, operation, keyed fingerprint, response and expiry. Deferred trigger rejects unfinished claims |
| `schema_migrations` | Ordered SQL file names, SHA-256 checksums and application time |

A partial unique index permits at most one open, nonvoided row per worker. An additional foreign key requires an active account for that row. A GiST exclusion constraint prevents overlapping nonvoided intervals for a worker, including historical corrections. Half-open intervals allow adjacent assignments. Clock-out checks the organization, authorized worker, expected entry ID and still-valid open state.

## Hosting and boundaries

Responses carry a server-generated `X-Request-ID`. The Flask request log uses that ID for correlation and records timing and outcome separately from the durable audit trail. See [request logs](deployment.md#request-logs) for fields and retention.

Gunicorn runs a stateless Flask app with two processes and four threads each. PostgreSQL owns sessions, entries, audits and receipts. The runtime container listens on `0.0.0.0:$PORT`. Compose publishes the app on loopback, defaults to port 8000 and keeps the database private on persistent storage. Apply migrations explicitly. `GET /health/live` checks the process. `GET /health/ready` checks database access, migration history, required columns, the recovery generation and critical indexes, constraints and triggers. After bootstrap, `python ops/clock.py verify` also checks the project's running app, loopback binding, active administrator and both JSON responses.

A remote installation needs a trusted TLS edge preserving the external Host and exact paths. Set secure cookies, serve at the domain root and keep UI and API together. The app compares any browser Origin to the configured scheme and received Host. It does not infer authority from forwarded headers. The [Cloud Run container contract](https://docs.cloud.google.com/run/docs/container-contract) describes the injected port and platform TLS termination. [Flask's proxy guidance](https://flask.palletsprojects.com/en/stable/deploying/proxy_fix/) explains why forwarded-header trust must match a known proxy topology.

Sessions expire after 15 minutes without authenticated requests or 14 days from sign-in, whichever comes first. The browser separately locks after 15 minutes without user input. Sign-in and current-password checks share a limit of ten failures per username in a 15-minute window. Apply additional rate limits at the edge. Restrict database ownership and backup access. The audit trigger protects application history from ordinary edits. A database owner can change the schema.

Out of scope for this release are multi-organization hosting, payroll approvals and locks, third-party exports, location enforcement, automatic offline synchronization and old-client compatibility. It is a fresh installation with its own API. CSV import accepts job names, numbers and addresses. Accounts, sessions, time records and internal database IDs stay specific to each installation.
