# Orenclocks interface guide

## Start with the work

The personal clock answers three questions. Am I clocked in? Which job and phase am I on? What can I do next? Status, assignment and actions share a single area. Recent entries follow on a phone. Crew, Reports, History and Setup are visible only to the roles that use them.

## Account access

The first administrator signs in with the password chosen during terminal setup. New team members and anyone whose password was reset must replace their temporary password before using the app. Share it privately with the account holder. Existing users can select their name or **Change password** on Time clock. Enter the current password and confirm a different one of 12–128 characters. Saving signs the account out on all devices. If the change is unconfirmed, try signing in with the new password.

The screen locks after 15 minutes of inactivity. A hidden tab conceals its contents and checks the session when you return. **Sign out** immediately hides private records. If the connection fails, server sign-out may still be pending. Reconnect and sign in again to replace the previous session. Use a trusted browser profile, particularly for admin work. Saved pending requests can remain in that profile after sign-out.

Setup sends only the organization settings you edited. If another admin changed the same field first, check the latest values before saving again. A time-zone change can move earlier shifts between report dates.

## Visual language

- Use warm paper, dark ink and straight rules. A rule separates jobs, sections or actions. Avoid decorative panels around every field.
- Use League Spartan for names, page headings and readable form labels. IBM Plex Mono distinguishes navigation, time summaries and small labels. Serve both fonts locally. The [font notices](../orenclocks/static/fonts/README.md) accompany the unmodified Latin subsets.
- Use blue for active work and primary clock actions. Yellow carries the dial. A red hand marks seconds. Text always identifies the current state, including a visible error or a voided entry.
- Use a working clock as the illustration. Before sign-in it follows the device. After sign-in it uses the server clock and the organization's time zone. Punches always use database time. Reduced motion hides the second hand.

## Interaction rules

Keep the main actions at least 44 CSS pixels tall. Use visible keyboard focus, native inputs, explicit action labels and a single primary submit button per task. A phase change requires the worker to select a different assignment. A void requires confirmation and an explanation.

Crew displays the last check time, team-wide on and off counts and the number of staffed jobs. Choose a busy job directly or use **Find job** for a searchable list with counts. The list includes active jobs with no workers and archived jobs with an open shift. **Refresh** keeps the selection. **All jobs** clears it.

With a job selected, the heading counts only people clocked in there. Expand **Off the clock** to see everyone available across the team. **Clock in** and **Add phase** preselect the current job when eligible. Both still require confirmation.

Use the worker number beside each name to distinguish people who share a name. In Reports, supervisors can add, edit or void worker time. Administrators can also adjust supervisors and administrators. If someone closes a shift while a form is open, refresh and check the recorded end before submitting another change.

In Reports, use **Add missed entry** or **Edit**. The date and time pickers follow the displayed organization zone. For a one-day report the date starts on that day. A wider report uses today if it falls within the period and otherwise leaves the date blank. Choose a different end date for overnight work. During the repeated hour, select the first or second occurrence. An open shift needs an explicit end time for correction.

Apply a worker and up to 366 days with **Run report**. The name and ID above the totals identify the selection. **Next entries** and **Previous entries** move through 50 entries at a time, newest first. Each page refreshes the totals for the whole period. If a correction invalidates a page, run the report again. On phones, job and phase sit above labeled values to keep hours visible without horizontal scrolling.

**Totals CSV** downloads fresh totals for the selected period. **Entries CSV** appears for one person and exports all their completed, valid entries in that period. Both include job and phase IDs for tracking renames. For more than 10,000 export rows, use shorter periods. Changing a filter hides downloads, page controls and **Add missed entry** until the report runs again.

Use **History** beside an entry for the full sequence of changes, oldest first. Use the **History** tab to search by change date, newest first. Expand **Before and after** to see what changed. Supervisors see worker time history. Admins can also filter on **Setup**. The worker selection then clears because setup events concern the organization.

## Unconfirmed actions

Review current records first. A personal punch offers **Retry same request** with the original assignment or entry IDs. If the server never received it, the punch would take effect now. Ask a supervisor to record verified missed time if you need an earlier start.

**Check and cancel if missing** keeps any recorded outcome and permanently cancels an unseen request, including a delayed copy. This is the only option for an uncertain setup change, correction or assisted punch. If the receipt expired or the database was restored, confirm the actual records with an administrator before taking further action.

Damaged records appear separately. A readable key can still be checked. If the key itself is unreadable, review the records with an administrator before choosing **Remove damaged copy**. Removing that copy cannot cancel an action on the server.

## Review checklist

Check worker and administrator flows at phone and desktop widths. Include temporary passwords, interrupted sign-out, idle lock, two admins editing Setup, a long name, empty and multi-page reports, an archived assignment, a lost reply, keyboard navigation and reduced motion. Check the clock title, job name, phase and action labels together.
