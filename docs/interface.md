# Orenclocks interface guide

## Start with the work

The personal clock answers three questions. Am I clocked in? Which job and phase am I on? What can I do next? Status, assignment and actions share a single area. Recent entries follow on a phone.

Supervisors and administrators also see **Crew**, **Reports** and **History**. Administrators have **Jobs**, **Team** and **Settings**. Use **Refresh** for the latest records.

## Account access

The first administrator signs in with the password chosen during terminal setup. New team members and anyone whose password was reset must replace their temporary password before using the app. Share it privately with the account holder. Existing users can select their name or **Change password** on Time clock. Enter the current password and confirm a different one of 12–128 characters. Saving signs the account out on all devices. If the change is unconfirmed, try signing in with the new password.

The screen locks after 15 minutes of inactivity. A hidden tab conceals its contents and checks the session when you return. **Sign out** immediately hides private records. If the connection fails, server sign-out may still be pending. Reconnect and sign in again to replace the previous session. Use a trusted browser profile, particularly for admin work. Saved pending requests can remain in that profile after sign-out.

**Settings** sends only the organization fields you edited. If another admin changed the same field first, check the latest values before saving again. A time-zone change can move earlier shifts between report dates.

## Team

Search by display name, username or email. Combine **Role** and **Status** to narrow the list. **Temporary password** finds accounts marked **Password change required**. Both new accounts and resets have this status. It gives no sign-in history.

1. Under **Add a team member**, enter a display name and unique username. Choose a role, set a unique temporary password and select **Create user**. On a phone, **Add member** takes you to the form.
2. Select **Copy invitation** beside the right username. It is available for active accounts other than your own. If the browser blocks copying, copy the selectable text. The invitation includes the site's sign-in address, username and instructions. For phones, copy from the crew's HTTPS site. A local trial link works only on the installation computer.
3. Paste the invitation into your own text message or email. Check the recipient and send it yourself. Share the temporary password separately and privately. Orenclocks sends no SMS or email.

The optional email is an admin contact field. Sign-in uses the username. **Details → Edit** lets you change the display name, email or role, or set a new temporary password. Clear the email field to remove it. A role change or password reset signs that person out everywhere. For your own password use **Change password**.

Use **Details → Individual report** for hours and **Time history** for changes to entries. **Disable** blocks access and preserves time records. If the person has an open shift, confirm when the work ended. Use **Crew** to clock them out now or correct the end in **Reports**, then refresh **Team**. To restore access, find the inactive account and choose **Enable**. You cannot disable your own account or remove your own admin role.

## Jobs and phases

Find a job by name, number or site address. **Needs phases** lists active jobs with no usable assignment. Select a job to see who is working there. **View crew** opens the roster for the job. **View hours** opens its report.

1. Select **New job** and give it a name. The job number and site address are optional. Only admins see the site address.
2. In **Allowed phases**, check the work people can record. **Save phases** applies the selection together. **Reset selection** discards unsaved checks. If another person changed the assignments, review the latest list before saving again.
3. To create and attach a phase immediately, choose **New phase** on the job. Save any pending selections first. To manage reusable phases and their optional codes, switch to **Phase library**. Search by name or code and select an active phase to see linked jobs or view hours across jobs.

For several new jobs, choose **Import CSV**. Download the blank template and keep the headings. Save up to 50 rows in UTF-8, one job per line. Use commas for blank numbers and addresses and quote values containing commas. Choose **Preview jobs** and review the parsed rows. A duplicate job name or number during import cancels the whole batch, even if the existing job is archived. After import, **Needs phases** shows jobs still waiting for assignments.

**Duplicate** creates a new job with the original's enabled, active phases. Give it a new name and enter its own number and address if needed. All shifts stay with the original job.

**Archive** prevents new clock-ins against that job or phase. Existing shifts can still close, and past hours stay in reports. To remove a phase from just one job, uncheck it there and save. Removing the last usable phase blocks new clock-ins on that job.

To bring an archived item back, filter by **Archived** and select **Restore**. Check the enabled links that become available again. Archiving retains job numbers and phase codes. Each must be unique within its own list, even with different capitalization.

### Job rules

Administrators can set two independent rules in **Jobs** under **New job** or **Edit**. Both start off, including on imported and duplicated jobs.

- **Flag hours over 8 for review** applies to past and future reports. Each person gets a separate eight-hour threshold for each job and local start date, across all phases.
- **Enable daily cutoff** lets you set a recurring **Cutoff time** for future clock-ins. It starts at midnight (`00:00`) when enabled. Choose the time and select **Create job** or **Save job**. Supervisors can also [set a cutoff in Crew](#set-a-daily-cutoff).

## Visual language

- Use warm paper, dark ink and straight rules. A rule separates jobs, sections or actions. Avoid decorative panels around every field.
- Use League Spartan for names, page headings and readable form labels. IBM Plex Mono distinguishes navigation, time summaries and small labels. Serve both fonts locally. The [font notices](../orenclocks/static/fonts/README.md) accompany the unmodified Latin subsets.
- Use blue for active work and primary clock actions. Yellow carries the dial. A red hand marks seconds. Text always identifies the current state, including a visible error or a voided entry.
- Use a working clock as the illustration. Before sign-in it follows the device. After sign-in it uses the server clock and the organization's time zone. Punches always use database time. Reduced motion hides the second hand.

## Interaction rules

Keep the main actions at least 44 CSS pixels tall. Use visible keyboard focus, native inputs, explicit action labels and a single primary submit button per task. A phase change requires the worker to select a different assignment. A void requires confirmation and an explanation.

Crew displays the last check time, team-wide on and off counts and the number of staffed jobs. Choose a busy job directly or use **Find job** for a searchable list with counts. The list includes active jobs with no workers and archived jobs with an open shift. **Refresh** keeps the selection. **All jobs** clears it.

With a job selected, the heading counts only people clocked in there. Expand **Off the clock** to see everyone available across the team. **Clock in** and **Add phase** preselect the current job when eligible. Both still require confirmation.

**Job hours** opens a report for the selected job. Crew flags visible shifts open for at least 12 hours at the last check. **Review hours** selects the worker and the day the shift started in the organization’s time zone. Confirm actual working time before correcting anything. The alert leaves the shift open.

### Set a daily cutoff

1. In **Crew**, select one active job from the list or use **Find job**. Supervisors and administrators can change its cutoff.
2. Open **Daily cutoff**, check **Enable daily cutoff**, choose **Cutoff time** and select **Save cutoff**. To turn it off, clear the checkbox and save. If another person changed it first, refresh and check the new setting.

The personal clock shows the scheduled cutoff in the organization’s time zone. With an `18:00` cutoff, an 8 a.m. clock-in gets a 6 p.m. cutoff that day. A clock-in at 6 p.m. or later gets the next day’s cutoff. Changing phases on the same job or editing the rule leaves an existing shift’s deadline unchanged.

If the shift is still open at the cutoff, the system records an **Estimated clock-out**. Check that time in **Reports**, especially if work continued past the cutoff.

## Reports and history

Use the worker number beside each name to distinguish people who share a name. In Reports, supervisors can add, edit or void worker time. Administrators can also adjust supervisors and administrators. If someone closes a shift while a form is open, refresh and check the recorded end before submitting another change.

In Reports, use **Add missed entry** or **Edit**. The date and time pickers follow the displayed organization zone. For a one-day report the date starts on that day. A wider report uses today if it falls within the period and otherwise leaves the date blank. Choose a different end date for overnight work. During the repeated hour, select the first or second occurrence. An open shift needs an explicit end time for correction.

Choose up to 366 days and any combination of **Worker**, **Job** and **Phase**, then select **Run report**. The end date is exclusive. For June, start on June 1 and set the end date to July 1. Select a job to compare its phases or a phase to compare jobs. Combining filters keeps only entries matching every selection. Archived jobs and phases remain available in reports. A rename changes the label shown for earlier work.

**Daily attendance** shows first in, last out, entry count and completed hours for each person and local start date. The current filters apply, so a job-specific view only shows time on that job. **Open** means a matching shift has no end time yet. A day with no matching entries has no row. **Attendance CSV** downloads all matching days.

Hours count completed, nonvoided entries that started in the selected period. Overnight work stays on the start date. Open shifts appear separately. **Next entries** and **Previous entries** move through 50 entries at a time, newest first. Each page refreshes totals for the whole selection. If a correction invalidates a page, run the report again.

**Totals CSV** downloads fresh totals by job and phase. Choose a worker or job to enable **Entries CSV**. It includes every matching completed, nonvoided entry across all pages. A job export can include multiple people's names and hours. Both files include job and phase IDs. For more than 10,000 export rows, use shorter periods. Changing a filter hides downloads, page controls and **Add missed entry** until the report runs again.

Use **History** beside an entry for the full sequence of changes, oldest first. Use the **History** tab to search by change date, newest first. Expand **Before and after** to see what changed. Supervisors see worker time history. Admins can also filter on **Setup**. The worker selection then clears because setup events concern the organization.

### Review a day

Ten completed hours on a flagged job show as **8 standard hours** and **2 hours to review** in Daily attendance and its CSV. All 10 hours count toward job and phase totals. A phase filter shows only that phase’s share in attendance. In **Overtime**, choose **Review day** to clear the phase filter and see the person’s full day on that job.

1. Resolve open shifts. Use **Correct hours** or **Edit** to fix mistakes. For an **Estimated clock-out**, select **Check end** beside the entry, verify the end date and time, give a reason and choose **Save verified times**. Do this even if the cutoff was correct. History keeps the estimate.
2. If the hours are accurate, choose **Approve OT** and confirm. The 2 hours move from review to approved OT. Supervisors can approve worker time. Administrators can also approve time for supervisors and other administrators. Nobody can approve their own overtime.
3. If the entries change, review the day again. The earlier decision stays in History.

## Unconfirmed actions

Review current records first. A personal punch offers **Retry same request** with the original assignment or entry IDs. If the server never received it, the punch would take effect now. Ask a supervisor to record verified missed time if you need an earlier start.

**Check and cancel if missing** keeps any recorded outcome and permanently cancels an unseen request, including a delayed copy. This is the only option for an uncertain setup change, correction, assisted punch or overtime approval. If the receipt expired or the database was restored, confirm the actual records with an administrator before taking further action.

Damaged records appear separately. A readable key can still be checked. If the key itself is unreadable, review the records with an administrator before choosing **Remove damaged copy**. Removing that copy cannot cancel an action on the server.

## Review checklist

Use fictional records on a disposable installation. Check worker, supervisor and administrator flows at phone and desktop widths. Include temporary passwords, a blocked clipboard, interrupted sign-out, idle lock, a long name, empty and multi-page reports, a lost reply, keyboard navigation and reduced motion. Check the clock title, job name, phase and action labels together.

Try simultaneous edits to organization settings and a job's allowed phases. Duplicate a job and check that its hours start at zero. Archive and restore a phase. Compare a filtered report to both downloads. Check that the invitation omits email and password, then discard the test message without sending it.
