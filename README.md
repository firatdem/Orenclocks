# Orenclocks

**A self-hosted time clock for small crews that tracks hours by job and phase.** Built with Flask and PostgreSQL. Runs on Docker Compose.

I built my first time clock to replace a whiteboard that showed which crews were on each job. The crew pointed out what a daily total missed. Eight hours on one job could mean three hours of rough-in and five of finishing. Keeping those hours separate makes the next estimate more useful.

Orenclocks is an independent, open-source rebuild of that idea.

[Quick start](#quick-start) · [Screenshots](docs/screenshots.md) · [Backend design](#backend-design) · [Engineering decisions](docs/engineering-quick-reference.md) · [Test results](docs/verification.md)

<p align="center">
  <img src="docs/screenshots/crew.png" width="71%" alt="Crew board with five people clocked in, including Sam Lee working on wiring at Birch Library">
  <img src="docs/screenshots/mobile-clock.png" width="25%" alt="Sam's phone showing Wiring at Birch Library, the earlier Rough-in entry and the Change phase button">
</p>

*The same shift on the crew board and Sam’s phone. All records shown are fictional.*

## Quick start

**Joining a crew?** Open the link from your administrator. Sign in, replace your temporary password and sign back in. In **Time clock**, choose your job and phase, then tap **Clock in**. Tap **Change phase** when the work changes and **Clock out** when you finish.

**Adding someone to your crew?** Open **Team**, create an account and [send an invitation](#invite-a-team-member) through your usual messaging service.

**Where should it run?** You can host Orenclocks on your own equipment. The app and PostgreSQL run together. No cloud account or AI service is required.

| Who needs access? | What you need |
| --- | --- |
| One person trying it out | A computer with Git, Python 3.10+, Docker Compose and internet access for the initial build. [Use the local prompt](#install-with-an-agent) or [install manually](#install-manually). |
| Phones on the office network | An always-on office computer or server, a name your phones can resolve and a trusted HTTPS address. [Plan a crew installation](docs/operator-prompt.md#crew-installation). |
| Crews at remote job sites | The same office server reachable through a VPN, or an approved internet-facing HTTPS site. A hosted server is optional. [Review network choices](docs/deployment.md#choose-how-the-crew-connects). |

**Try it on one computer**

1. [Copy the agent prompt](#install-with-an-agent) or [follow the manual steps](#install-manually). Enter the first admin password privately in your terminal.
2. After verification, open [the local clock](http://127.0.0.1:8000/) on that computer. Use your chosen port if you changed it.
3. [Try a shift with fictional data](#try-a-shift-with-fictional-data). Check that **Reports** shows separate hours for each phase.

The local trial is reachable only on the installation computer. A link to `localhost` on a phone opens the phone itself. For a crew, use the [crew installation prompt](docs/operator-prompt.md#crew-installation) before inviting anyone.

**[v0.4.0-rc.5](CHANGELOG.md) is a release candidate for evaluation.** Review the [deployment checks](docs/deployment.md#acceptance-checks) and [verification record](docs/verification.md) before using real records or exposing a site to the internet. [Report security issues privately](SECURITY.md).

## Admin controls

[See Jobs, Team and daily attendance](docs/screenshots.md#admin-preview)

- In **Jobs**, search by job name, number or address. Select a job, check its allowed phases and choose **Save phases**. Unchecking a phase removes it from just that job. Archiving it in **Phase library** affects every linked job. **Duplicate** copies active phases to a new job. **Import CSV** previews up to 50 jobs before you save.
- In **Team**, filter by role or account status and open **Details** to edit a profile, reset access or review hours. Disabling an account keeps its history. Email is optional and visible only to admins.
- In **Crew**, use **Job hours** to review a job. For shifts open at least 12 hours, **Review hours** selects the worker and the day the shift started. It leaves the shift open.
- In **Reports**, combine a worker, job and phase with a date range. Open **Daily attendance** for first in, last out and hours by person and day. Select a job or worker to download individual entries. The [interface guide](docs/interface.md) covers corrections, historical records and CSVs.

### Job rules and time review

Both rules start off. An admin can enable either one in **Jobs → Edit**.

| If a worker… | What the supervisor does |
| --- | --- |
| Forgets to clock out | In **Crew**, select the job and open **Daily cutoff**. Set a recurring time such as 6 p.m. or midnight in the organization’s time zone. It applies to future clock-ins. For a shift already open, use **Reports → Edit** to record the verified end. |
| Has an automatic clock-out | In **Reports**, find **Estimated clock-out** and choose **Check end**. Enter the actual date and time or confirm the estimate. Give a reason and select **Save verified times**. History keeps the original. |
| Has over eight hours on a flagged job | Check the day's entries in **Reports → Overtime**. Correct inaccurate times or select **Approve OT** when the hours are right. Resolve open shifts and estimated ends first. |

With a 6 p.m. cutoff, a 7 p.m. clock-in runs until the next day's 6 p.m. unless the worker clocks out earlier. A phase change on the same job keeps the original deadline. Leave the cutoff off for work that regularly spans it.

The eight-hour rule applies per person, job and local start date across all phases, including past reports. **Daily attendance** and its CSV show 10 recorded hours as 8 standard and 2 to review. Approval moves those 2 hours to approved OT. All 10 remain in job and phase totals. Supervisors can approve workers' time. Admins can approve another account's time. Changing the underlying entries reopens review. [See a complete example](docs/interface.md#review-a-day).

## Invite a team member

Sign in as an admin at the [HTTPS address](docs/deployment.md#production-behind-https) your crew can reach from their phones. Links to `localhost` or `127.0.0.1` only work on the installation computer.

1. In **Jobs**, make sure the job is active and has at least one allowed phase.
2. Open **Team** and find **Add a team member**. Enter the person's display name and username, choose their role and set a unique temporary password. Select **Create user**.
3. Select **Copy invitation** beside their name. This button appears for active accounts other than your own. If the browser blocks copying, select and copy the displayed message manually.
4. Paste the invitation into a text from your VoIP number, an email or a direct message. It includes the site's root URL and username, never the password. Check the recipient and send it yourself. Orenclocks sends nothing automatically.
5. **Share the temporary password separately and privately**, for example in person. The new team member must change it at first sign-in and sign back in before clocking in.

## Who can do what

- **Workers** use **Time clock** for their own shifts, phase changes and history.
- **Supervisors** see live shift counts in **Crew**. Select a job or use **Find job** to search by name. Use **Refresh** for the latest counts. Expand **Off the clock** to clock someone in, or use **Add phase** to attach or create a phase on an existing job.
- **Reports** shows the whole crew or one worker. Choose dates and optional filters, then **Run report**. Download totals by job and phase or [one worker’s completed entries](docs/screenshots/worker-report.png). Open shifts appear separately.
- **History** shows who changed time, when and why. Open **History** beside a report entry to follow every correction, or [find a voided entry](docs/screenshots/history.png) by the date it changed. Supervisors can review time changes for worker accounts. Admins can also review other staff and setup changes.
- **Time corrections** let supervisors add, correct or void time for workers only. An administrator handles adjustments for supervisors and administrators. Check the worker number, pick dates and times in the organization's zone and give a reason. The original entry stays in the audit history.
- **Admins** create jobs, manage assignments and accounts, and can clock other team members in or out. Close or correct any open shift before disabling an account.

**Upgrading?** This candidate requires [migration 008](docs/deployment.md#upgrade-and-rollback). Verify a backup before upgrading. If you are also applying migration 006, everyone will need to sign in again. The [request log guide](docs/deployment.md#request-logs) explains how to trace a server error. Refresh open tabs after the upgrade.

## What happens during a shift

Sam clocks in at 8 a.m., changes phase at 11 a.m. and clocks out at 4 p.m. The change ends one entry and starts the next at the same instant. The costing report keeps both rows.

| Job | Phase | Entries | Workers | Hours |
| --- | --- | ---: | ---: | ---: |
| Bridge House | Rough-in | 1 | 1 | 3 |
| Bridge House | Finishing | 1 | 1 | 5 |

## Backend design

Follow [one clock-in](docs/specification.md#one-clock-in) from the browser through Flask to PostgreSQL. Three failure cases explain the design.

| What can go wrong? | How the clock handles it |
| --- | --- |
| [Two devices clock in at once](tests/test_clock.py#L128-L150) | A PostgreSQL partial unique index permits only one open, nonvoided entry per worker. A [clock-out](tests/test_clock.py#L172-L178) names the exact entry so an old tab cannot close a later shift. |
| [A phone loses the morning reply](tests/test_clock.py#L66-L103) | After another device clocks out at 4 p.m., a 4:05 retry of the morning key returns the original receipt. The worker stays clocked out. A saved business rejection also survives a retry. |
| [An audit write fails mid-switch](tests/test_clock.py#L236-L251) | PostgreSQL rolls back both time changes, the audit events and the receipt together. The original entry remains open. |

The [engineering quick reference](docs/engineering-quick-reference.md) links to the [decision records](docs/decisions.md), including the trade-offs and conditions that would change them.

## Install with an agent

Give this prompt to a coding agent with terminal and Docker access on the computer that will keep running Orenclocks. An agent working in a temporary cloud workspace would install it there. The agent and manual paths use the same [operator commands](docs/deployment.md).

```text
Install tag v0.4.0-rc.5 of https://github.com/firatdem/Orenclocks locally.
Before running project code, verify the tag and HEAD against the full commit at
https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.5.txt
Stop if unavailable or different.
Follow AGENTS.md and docs/deployment.md. Keep it on loopback, preserve existing
data and let me enter my admin credentials privately. Verify it and give me the URL.
Show me how to use Copy invitation and share temporary passwords separately.
```

The agent handles the setup commands. You enter the first administrator details in a private terminal and confirm sign-in. For a different host or HTTPS, see the [operator prompts](docs/operator-prompt.md).

## Install manually

Start in a persistent directory on the computer that will run Orenclocks. Use Git, Python 3.10+, Docker with Linux containers, current BuildKit and the Compose plugin with `--wait` support. Use `python3` if your host has no `python` command. [Check the host](docs/deployment.md#inspect-before-changing-anything) first. Run `docker compose ls --all` to include stopped installations. For an existing installation, follow the [upgrade guide](docs/deployment.md#upgrade-and-rollback).

For a new installation, clone the candidate below. The last two commands must each print the [published commit for v0.4.0-rc.5](https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.5.txt). Stop if the reference is missing or either value differs.

```sh
git clone --no-checkout https://github.com/firatdem/Orenclocks.git
cd Orenclocks
git switch --detach v0.4.0-rc.5
git rev-parse 'refs/tags/v0.4.0-rc.5^{commit}'
git rev-parse HEAD
```

Initialize the configuration and database. If port 8000 is in use or assigned to a stopped project, append `--port N` with an available port number to the first command and use that port below.

```sh
python ops/clock.py init --local
python ops/clock.py config-check
python ops/clock.py db-up
python ops/clock.py migrate
```

Run this step on its own. Enter your organization, an IANA time zone such as `America/Denver`, your administrator username, display name and password in the terminal. Keep the generated `.env` private.

```sh
python ops/clock.py create-admin
```

After the administrator is created, start and verify the app.

```sh
python ops/clock.py up
python ops/clock.py verify
```

Look for these checks, then sign in at [http://127.0.0.1:8000](http://127.0.0.1:8000). Only this computer can reach the local installation. Remote phones require [production HTTPS setup](docs/deployment.md#production-behind-https).

```text
Database and migrations ready.
Verified the project binding and an active organization administrator.
GET /health/live returned 200 with the expected status.
GET /health/ready returned 200 with the expected status.
```

### Try a shift with fictional data

1. In **Jobs**, create a job and use **New phase** twice to add two phases to it. In **Team**, create a fictional worker.
2. In a separate browser profile, sign in as the worker. Replace the temporary password and sign back in. Choose the job and first phase, then clock in. As administrator, refresh **Crew** to see the assignment.
3. Change phase, then clock out. Spend at least a minute on each phase so the hours are visible when rounded to two decimals.
4. In **Reports**, include today by choosing tomorrow as the exclusive end. Confirm two rows. The summary CSV uses the same period.

To stop, run `python ops/clock.py stop`. Run `python ops/clock.py up` to restart with the same data. Keep the project ID and the database volume.

## Verify and maintain

- `python ops/clock.py test` builds disposable test and runtime containers, runs PostgreSQL integration tests and checks the runtime image on a private network. Use an authorized Docker host.
- `python ops/clock.py backup` creates a private dump. `python ops/clock.py restore-test backups/ARCHIVE.dump` tests a trusted archive separately.
- Schedule backups, off-host encrypted retention, recovery drills and `python ops/clock.py prune`. The app does not schedule these for you.

## Project guide

| Read | Purpose |
| --- | --- |
| [Specification](docs/specification.md) | Roles, routes, transaction boundaries, schema, reports and limits |
| [Interface guide](docs/interface.md) | Typography, layout, status, mobile controls and motion |
| [Engineering quick reference](docs/engineering-quick-reference.md) · [Printable PDF](docs/Orenclocks-engineering-decisions.pdf) | Why the clock works this way, with examples of failures it prevents |
| [Engineering decisions](docs/decisions.md) | Alternatives, trade-offs, code, tests and when to reconsider each choice |
| [Verification record](docs/verification.md) | What was checked and what still depends on an operator |
| [Deployment and recovery](docs/deployment.md) | Fresh install, TLS, backups, upgrades, rollback and troubleshooting |
| [Agent instructions](AGENTS.md) and [copyable prompt](docs/operator-prompt.md) | The same deployment path with an agent |

See [Contributing](CONTRIBUTING.md) to run the Docker and browser suites, [Security](SECURITY.md) for reporting and [Release preparation](docs/release.md) for maintainer checks.

The browser client lives in `orenclocks/templates` and `orenclocks/static`. HTTP handlers in `orenclocks/http` call business services in `orenclocks/services`. SQL access lives in `orenclocks/repositories` and `orenclocks/db.py`. Apply versioned SQL in `migrations` explicitly. The test suite uses real PostgreSQL.

## License

Orenclocks was created by [firatdem](https://github.com/firatdem). You can use, modify and distribute it for free under the [Apache License, Version 2.0](LICENSE), including for commercial use.

When redistributing Orenclocks, include the license. For derivative works you distribute, preserve the applicable credit in [NOTICE](NOTICE) and mark modified files as described in section 4. Running the clock for your crew does not require an on-screen credit.

The [bundled fonts](orenclocks/static/fonts/README.md) retain their own copyright notices and SIL Open Font License 1.1 terms.
