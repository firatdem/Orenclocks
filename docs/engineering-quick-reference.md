# Orenclocks engineering quick reference

[One-page PDF for v0.4.0-rc.1](Orenclocks-engineering-decisions.pdf) · [Full decision records](decisions.md)

**What are we protecting?** A worker spends three hours on rough-in and five on finishing at the same job. A useful costing report keeps both entries, counts one person and accounts for exactly eight hours.

## Follow one shift

| Local time | What happens | Why it works |
| --- | --- | --- |
| 08:00 | Sam clocks in for rough-in. | The server checks the signed-in worker, organization and active job/phase pair. PostgreSQL supplies the time. |
| 11:00 | Sam switches to finishing. | One transaction closes the first entry and opens the next at the same instant. If either half fails, the original stays open. |
| 16:00 | Sam clocks out. | The update must match the expected entry ID, worker and organization, and the entry must still be open and valid. An old tab cannot close the new entry. |

The [clock service](../orenclocks/services/clock.py) orders the work. A [partial unique index and an exclusion constraint](../migrations/001_initial.sql#L82-L87) prevent two open entries and overlapping time even when requests race. This rules out allocating the same minute to two jobs. [Phase split test](../tests/test_clock.py#L44-L63) · [Stale tab test](../tests/test_clock.py#L172-L178) · [Decision 4](decisions.md#4-phase-level-time-and-stale-actions)

## What happens when the phone retries?

**A receipt answers “What happened to that request?”** [Current status](../orenclocks/http/clock.py#L12) answers “Is Sam working now?” Each intended action gets one idempotency key. The server scopes it to the organization and actor, checks current permissions before replay and verifies that the operation and payload match the original.

| Separate scenarios | Expected result |
| --- | --- |
| [Lost reply](../tests/test_clock.py#L80-L103) | The 08:00 clock-in commits. Another device clocks out at 16:00. Retrying the morning key at 16:05 returns the original `201` with `Idempotency-Replayed: true`. Current status shows zero open entries. |
| [Rejected second punch](../tests/test_clock.py#L66-L77) | Sam clocks in with key A. A second clock-in with key B gets `409 already_clocked_in`. After Sam clocks out, retrying B still returns that rejection. A deliberate new punch needs a fresh key. |
| [Audit failure](../tests/test_clock.py#L236-L251) | An audit insert fails during a switch. PostgreSQL rolls back both time changes, the audit work and the receipt. The original key can be retried. |

The [action service](../orenclocks/services/actions.py) reserves the key before a savepoint. A known business conflict rolls back the attempted changes while the outer transaction saves the rejection. Invalid input and permission failures reserve no key. If commit is uncertain, retry the same personal punch unchanged. A request that never arrived cannot establish an earlier start.

Full receipts expire after 90 days. Retained keys prevent reuse and cost storage. Sensitive forms retain only a reference in the browser. [Reconciliation](../tests/test_reconcile.py) checks the outcome and permanently cancels a missing request. [Decisions 5](decisions.md#5-durable-business-rejections) and [21](decisions.md#21-reconciling-uncertain-requests)

## Other choices worth remembering

| Decision | Why we chose it | Cost or reason to revisit |
| --- | --- | --- |
| [One organization](decisions.md#1-installation-boundary) · [Flask and PostgreSQL](decisions.md#2-deployment-and-routing) | One deployable app separates HTTP, rules and SQL. A small team can run it on its own host. Session identity scopes access to business records. | Each organization needs its own stack. Shared hosting would require new isolation guarantees. |
| [Server-side sessions](decisions.md#3-local-accounts-and-authority) · [Passwords](decisions.md#19-personal-passwords) · [Shared screens](decisions.md#20-shared-screens-and-session-expiry) | Server checks make revocation effective across devices. Changing a password ends all sessions. A shared screen locks immediately on logout. | Session checks require database work. A local lock during an outage cannot confirm server revocation. |
| [Supervision](decisions.md#9-supervised-work) · [Deactivation](decisions.md#10-account-deactivation) | Supervisors can add phases to existing jobs and punch for workers with a reason. The audit records who acted. Admins create jobs. | Disabling a worker waits for open time to be resolved. Emergency suspension would need a separate control. |
| [Corrections](decisions.md#6-corrections-and-audit-integrity) · [History](decisions.md#16-following-an-entry-through-corrections) · [Logs](decisions.md#18-diagnostics-and-privacy) | A correction voids and links the original to a replacement. Audit history explains the change. Request IDs help diagnose failed attempts. | History grows. The database owner can still alter it. Independent retention would offer stronger protection. |
| [Stale forms](decisions.md#13-stale-review-forms-and-supervisor-scope) · [Settings](decisions.md#22-concurrent-organization-edits) | Check the original shift end or edited setting before saving. This protects another person's change while letting unrelated settings merge. | The editor must refresh on conflict. Equal values can hide an intervening change. |
| [Local times](decisions.md#11-local-date-and-time-corrections) · [Report boundaries](decisions.md#7-reporting-boundaries) | Resolve local dates in the organization zone and measure elapsed time in UTC. Reject skipped minutes and ask which repeated minute was intended. | Completed, nonvoided entries count in full by start in `[start, end)`. A 23:00 to 01:00 shift puts both hours on day one. An overlap report would put one on each day. |
| [Crew](decisions.md#12-job-filters-on-crew) · [Snapshots](decisions.md#15-consistent-report-and-session-reads) · [Exports](decisions.md#17-individual-hours-and-exports) · [Limits](decisions.md#23-report-size-and-pagination) | Crew filters one authorized roster. Each report page and its whole-period totals share a snapshot. Stable job and phase IDs survive renames. | A later page can reflect a correction. Large exports need shorter periods. Revisit for frozen reports or larger crews. |
| [Migrations](decisions.md#8-installation-and-recovery) · [Recovery](decisions.md#14-recovery-and-pending-writes) · [Verification](decisions.md#24-installation-verification-and-container-maintenance) | Explicit migrations keep upgrades out of web startup. A restore changes the database generation so an old request with no surviving receipt cannot act on a reused ID. | Operators must rehearse restores and reconcile work after the backup point. Recheck package findings on each build. |

## Review the admin controls

- [Team](decisions.md#25-team-contacts-and-invitations) keeps contact details private. A reset requires a new password. A worker with an open shift stays active until someone closes or corrects it.
- [Jobs](decisions.md#26-job-identity-archival-and-duplication) keeps past time attached to stable IDs. A [phase checklist](decisions.md#27-saving-a-jobs-allowed-phases) compares the original selection under lock. A [batch import](decisions.md#29-a-job-import-creates-a-whole-batch-or-nothing) rolls back every job on a conflict. Both actions leave one receipt per request.
- [Reports](decisions.md#28-report-filters-and-downloads) use the same filters for entries, totals and CSV files. [Daily attendance](decisions.md#30-attendance-and-long-shifts) adds completed intervals so a gap between shifts adds no hours.
- [Daily cutoffs](decisions.md#31-a-scheduled-clock-out-is-an-estimate) save a deadline at clock-in. A phase change keeps it. A supervisor can verify the estimate or replace it with the actual end.
- [Overtime review](decisions.md#32-approve-the-hours-a-supervisor-actually-reviewed) covers one person's full job day. A correction clears the active decision and keeps its history. Approval never changes recorded hours.

**Why review container findings individually?** One advisory can appear against several packages. For each match, check the installed build, the affected feature and whether untrusted input can reach it. PostgreSQL links to libxml2, for example, while the built-in workflows use no SQL/XML. Revisit that assessment before adding XML imports or direct database clients. Keep [unresolved findings](verification.md#container-findings) visible.

See the [full decision records](decisions.md) for alternatives and implementation links, the [clock-in diagram](specification.md#one-clock-in) for the call sequence and the [verification record](verification.md) for the checks actually performed.
