# Orenclocks interface guide

## Start with the work

The first screen after sign-in answers three questions. Am I clocked in? Which job and phase am I on? What can I do next? Status, assignment and actions share a single area. History follows on a phone. Crew, Reports, History and Setup are visible only to the roles that use them.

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

On narrow screens, report rows stack job and phase above labeled values so the hours remain visible without horizontal scrolling. The displayed entries and totals share one snapshot. Apply a worker and dates with **Run report**. The name and ID above the totals identify the applied selection. **Totals CSV** downloads a fresh report using those filters. **Entries CSV** appears for one person and exports completed entries only. Changing the filter hides downloads and **Add missed entry** until the report runs again.

Use **History** beside an entry for the full sequence of changes, oldest first. Use the **History** tab to search by change date, newest first. Expand **Before and after** to see what changed. Supervisors see worker time history. Admins can also filter on **Setup**. The worker selection then clears because setup events concern the organization.

Show uncertainty honestly. When a reply goes missing, keep the request available and explain that a first arrival would execute now. The user may retry or discard the local copy. A replay always refreshes current status.

## Review checklist

Before changing the interface, check a worker and an administrator at phone and desktop widths. Check a long name, an empty list, an archived assignment, a lost reply, keyboard navigation and reduced motion. Check the clock title, job name, phase and action labels together. A screenshot should make it clear what work is being recorded.
