# Changelog

## v0.4.0-rc.5

- Supervisors can set a recurring cutoff for an active job in Crew. Automatic clock-outs are estimates. Verify or correct them in Reports.
- Admins can flag daily hours over eight per person and job. Supervisors can correct a worker's entries or approve accurate overtime. Daily attendance and its CSV keep recorded, standard, pending and approved hours visible.
- The database image includes its initialization script. A private checkout with restrictive file permissions works without making host files public. Separate [local and crew prompts](docs/operator-prompt.md) cover installation on office equipment and access from phones.
- Both job rules start off. [Migration 008](docs/deployment.md#upgrade-and-rollback) leaves existing shifts unchanged. The [manual and agent installs](README.md#quick-start) use the same [candidate commit](https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.5.txt).

## v0.4.0-rc.4

- Manage jobs, phase assignments and accounts from dedicated **Jobs** and **Team** pages. Job numbers, site addresses, phase codes and contact emails are optional. **Settings** holds the organization name and time zone.
- Duplicate a job's active phase assignments or preview and import up to 50 new jobs per CSV. One conflict cancels the whole import. A stale checklist cannot overwrite another person's change.
- Filter reports by worker, job and phase. Review daily attendance and export it as CSV. Crew flags shifts open for 12 hours and links to their local start day.
- **Upgrade requires migration 007.** Verify a pre-upgrade backup and read the [rollback instructions](docs/deployment.md#upgrade-and-rollback). The [installer and agent prompt](README.md#quick-start) use the same [candidate commit](https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.4.txt).

## v0.4.0-rc.3

- Admins can use **Copy invitation** in **Setup → Team** to share a sign-in link and username. The temporary password stays separate. A manual copy option appears if the browser blocks the clipboard.
- Both the [manual and agent installs](README.md#quick-start) use the same [candidate commit](https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.3.txt) and include the [crew onboarding guide](README.md#invite-a-team-member).
- No new migrations, configuration settings or messaging services are required. Existing installations can follow the [upgrade guide](docs/deployment.md#upgrade-and-rollback).

## v0.4.0-rc.2

- Added a quick start for workers and first-time operators. Manual and agent installs check the same [candidate commit](https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.2.txt) from either the public README or the tagged checkout.
- Preflight now includes stopped Compose projects, their assigned ports and persistent volumes.
- Added the project [attribution notice](NOTICE) to the source and both container images under Apache 2.0.
- No application behavior or database schema changes from rc.1.

## v0.4.0-rc.1

Release candidate for evaluation at [`9620139821035ae4e39b53a923a37599cc27a781`](https://github.com/firatdem/Orenclocks/commit/9620139821035ae4e39b53a923a37599cc27a781). Operators should read the [upgrade and rollback guide](docs/deployment.md#upgrade-and-rollback).

### Changes

- New users and users receiving a reset must replace their temporary passwords before accessing the clock. Existing users can change their own password. A successful change revokes all sessions for that account.
- Sessions expire after 15 minutes of inactivity or 14 days overall. The browser covers private content during revalidation and locks immediately on sign-out, even when the response is lost.
- Personal punches retain their original retry key and payload. For unconfirmed setup and supervised work, the client can check the result and permanently cancel an unseen request. A damaged local record can be resolved separately.
- Organization changes check only edited fields against the values the admin originally saw. Conflicting edits require review.
- Reports show 50 detail rows at a time. Totals still cover the entire period. Reports and downloads accept up to 366 days. Grouped results and itemized CSV downloads each have a 10,000-row limit. Exports append Job ID and Phase ID.
- Operator verification checks configuration, the project’s port binding, a usable admin and both health response bodies. Container builds pin their upstream image digests. Browser dependencies have a lockfile.

### Upgrade impact

Migration 006 expires pre-upgrade sessions. It preserves accounts, passwords and recorded time. Plan to sign in again. A bootstrap owner who chooses a password privately is exempt from forced rotation. Have existing staff change any administrator-assigned password on upgrade. Older clients should refresh their tabs. API integrations must include `expected` for organization changes and follow `next_before` for report details. See the [API contract](docs/specification.md).

## v0.3 preview

Added audit history, individual reports, CSV downloads and structured request logging. Migration 005 indexes historical events.

## v0.2 preview

Introduced recovery generations, conditional corrections and stricter supervisor controls. Migration 004 protects pending requests across restores.
