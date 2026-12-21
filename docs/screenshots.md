# Orenclocks in use

The shift walkthrough shows a fictional crew working across four jobs on a local Docker installation. The phone views use a 390-pixel viewport. The [admin preview](#admin-preview) uses separate browser fixtures. Select an image for the full-size capture.

## Clock in and change phase

Zoe selects Rough-in at Bridge House. Sam is already wiring Birch Library and can switch to Fixtures without starting a second shift.

<p align="center">
  <a href="screenshots/mobile-start.png"><img src="screenshots/mobile-start.png" width="31%" alt="Zoe selects Bridge House and Rough-in before clocking in"></a>
  <a href="screenshots/mobile-clock.png"><img src="screenshots/mobile-clock.png" width="31%" alt="Sam is clocked in on Wiring after three hours of Rough-in"></a>
  <a href="screenshots/mobile-switch.png"><img src="screenshots/mobile-switch.png" width="31%" alt="Sam selects Fixtures and can confirm the phase switch or cancel"></a>
</p>

## Find the crew

Five people are on the clock. Rosa can clock a worker in or out, or add a phase to an existing job. As a supervisor, she uses **Time clock** for her own shift. The timestamp shows when she last refreshed the board.

![Five crew members on the clock across four jobs and eight people off the clock](screenshots/crew.png)

## Focus on one job or correct a time

Selecting Birch Library shows Ivy and Sam on two different phases. **Find job** searches the full list. In **Reports**, the date and time controls use the organization's time zone even if the supervisor is traveling.

<p align="center">
  <a href="screenshots/crew-filter.png"><img src="screenshots/crew-filter.png" width="38%" alt="Crew filtered to two people at Birch Library with the off-clock team collapsed"></a>
  <a href="screenshots/correction.png"><img src="screenshots/correction.png" width="38%" alt="Sam's correction form with start and end pickers set to Los Angeles time"></a>
</p>

## Check yesterday's hours

Sam worked at Bridge House from 8 a.m. to 4 p.m. The 11 a.m. change separates three hours of rough-in from five hours of finishing. Both entries appear below the totals.

<p align="center">
  <a href="screenshots/phase-report.png"><img src="screenshots/phase-report.png" width="70%" alt="Desktop report showing five hours of finishing, three hours of rough-in and the two underlying records"></a>
  <a href="screenshots/mobile-report.png"><img src="screenshots/mobile-report.png" width="26%" alt="The same report on a phone with a worker count and hours for each phase"></a>
</p>

## Review one worker

Choose a worker by name and number. This day's two completed entries add up to eight hours. The two downloads give a phase summary or individual rows.

![Worker report showing separate three-hour and five-hour phases](screenshots/worker-report.png)

## Trace a correction

Filter by the date of the change. Open **Before and after** for the previous times and the replacement. **Entry history** follows every version, including changes made outside the current date range.

![Audit history showing a corrected end time and the reason](screenshots/history.png)

## Review personal entries

On a larger screen, Sam can review the active assignment and recent entries side by side.

![Sam's clock and personal history, including the two Bridge House entries](screenshots/time-clock.png)

## Sign in

Each installation has its own accounts. The clock shows device time before sign-in and organization time afterward.

![Orenclocks sign-in form and yellow clock face with blank credentials](screenshots/sign-in.png)

## Admin preview

These three Chrome captures show the admin controls in v0.4.0-rc.4 using fictional API responses.

An admin can find jobs that need phases and change several assignments in one save.

![Jobs with Birch Library selected, one person clocked in and two allowed phases](screenshots/admin-jobs.png)

Robin has an open shift. Team shows why the admin needs to close or correct the shift before disabling access.

![Team directory with the supervisor's account details and disabled action](screenshots/admin-team.png)

Sam’s eight hours appear once in attendance. The costing report keeps the three hours of rough-in separate from the five hours of wiring.

![Attendance, phase totals and individual entries for Birch Library](screenshots/admin-reports.png)

[Install with an agent](operator-prompt.md) · [Install manually](deployment.md#fresh-local-installation) · [Back to the overview](../README.md)
