# Orenclocks

Orenclocks is a self-hosted time clock for small crews. It tracks hours by job and phase so the next estimate can draw on how much time the crew spent on rough-in, finishing and other work.

## Quick start

**Joining a crew?** Open the link from your administrator. Sign in, replace your temporary password and sign back in. In **Time clock**, choose your job and phase, then tap **Clock in**. Tap **Change phase** when the work changes and **Clock out** when you finish.

**Adding someone to your crew?** Create their account in **Setup → Team**, then [send an invitation](#invite-a-team-member) through your usual messaging service.

**Trying it on your own computer?** You'll need Git, Python 3.10+ and Docker with Compose. No subscription or AI service is required.

1. [Copy the agent prompt](#install-with-an-agent) or [follow the manual steps](#install-manually). Enter the first admin password privately in your terminal.
2. After verification, open [the local clock](http://127.0.0.1:8000/) on that computer. Use your chosen port if you changed it.
3. [Try a shift with fictional data](#try-a-shift-with-fictional-data). Check that **Reports** shows separate hours for each phase.

For crew access from phones, [set up HTTPS](docs/deployment.md#production-behind-https) on a host you control. The local trial is reachable only on the installation computer.

[Screenshots](docs/screenshots.md) · [Engineering decisions](docs/engineering-quick-reference.md) · [Test results](docs/verification.md)

<p align="center">
  <img src="docs/screenshots/crew.png" width="71%" alt="Crew board with five people clocked in, including Sam Lee working on wiring at Birch Library">
  <img src="docs/screenshots/mobile-clock.png" width="25%" alt="Sam's phone showing Wiring at Birch Library, the earlier Rough-in entry and the Change phase button">
</p>

*The same shift on the crew board and Sam’s phone. All records shown are fictional.*

Supervisors can see who's working where, correct entries with a reason and export hours by job, phase or worker. Each installation runs one organization on Flask and PostgreSQL with Docker Compose.

**[v0.4.0-rc.3](CHANGELOG.md) is a release candidate for evaluation.** Review the [deployment checks](docs/deployment.md#acceptance-checks) and [previous container findings](docs/verification.md#container-findings) before using real records or exposing a site to the internet. [Report security issues privately](SECURITY.md).

## Invite a team member

Sign in as an admin at the [HTTPS address](docs/deployment.md#production-behind-https) your crew can reach from their phones. Links to `localhost` or `127.0.0.1` only work on the installation computer.

1. In **Setup**, make sure the job is active and has at least one allowed phase.
2. Under **Team**, enter the person's display name and username, choose their role and set a unique temporary password. Select **Create user**.
3. Select **Copy invitation** beside their name. This button appears for active accounts other than your own. If the browser blocks copying, select and copy the displayed message manually.
4. Paste the invitation into a text from your VoIP number, an email or a direct message. It includes the site's root URL and username, never the password. Check the recipient and send it yourself. Orenclocks sends nothing automatically.
5. **Share the temporary password separately and privately**, for example in person. The new team member must change it at first sign-in and sign back in before clocking in.

## Who can do what

- **Workers** use **Time clock** for their own shifts, phase changes and history.
- **Supervisors** see live shift counts in **Crew**. Select a job or use **Find job** to search by name. Use **Refresh** for the latest counts. Expand **Off the clock** to clock someone in, or use **Add phase** to attach or create a phase on an existing job.
- **Reports** shows the whole crew or one worker. Choose the dates and worker, then **Run report**. Download totals by job and phase or [one worker’s completed entries](docs/screenshots/worker-report.png). Open shifts appear separately.
- **History** shows who changed time, when and why. Open **History** beside a report entry to follow every correction, or [find a voided entry](docs/screenshots/history.png) by the date it changed. Supervisors can review time changes for worker accounts. Admins can also review other staff and setup changes.
- **Time corrections** let supervisors add, correct or void time for workers only. An administrator handles adjustments for supervisors and administrators. Check the worker number, pick dates and times in the organization's zone and give a reason. The original entry stays in the audit history.
- **Admins** create jobs in **Setup**, manage assignments and accounts, and can clock other team members in or out. Close or correct any open shift before disabling an account.

**Upgrading to v0.4?** Read the [migration and recovery notes](docs/deployment.md#upgrade-and-rollback) before restarting. Migration 006 signs everyone out. Existing accounts keep their passwords. The [request log guide](docs/deployment.md#request-logs) explains how to trace a server error. Refresh open tabs after the upgrade.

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

The [engineering quick reference](docs/engineering-quick-reference.md) links to all [24 decisions](docs/decisions.md), including the trade-offs and conditions that would change them.

## Install with an agent

Give this prompt to a coding agent with terminal access on the computer where you want to run Orenclocks. The agent and manual paths use the same [operator commands](docs/deployment.md).

```text
Install tag v0.4.0-rc.3 of https://github.com/firatdem/Orenclocks locally.
Before running project code, verify the tag and HEAD against the full commit at
https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.3.txt
Stop if unavailable or different.
Follow AGENTS.md and docs/deployment.md. Keep it on loopback, preserve existing
data and let me enter my admin credentials privately. Verify it and give me the URL.
Show me how to use Copy invitation and share temporary passwords separately.
```

The agent handles the setup commands. You enter the first administrator details in a private terminal and confirm sign-in. For a different host or HTTPS, see the [operator prompts](docs/operator-prompt.md).

## Install manually

Start in a persistent directory on the computer that will run Orenclocks. Use Git, Python 3.10+, Docker with Linux containers, current BuildKit and the Compose plugin with `--wait` support. Use `python3` if your host has no `python` command. [Check the host](docs/deployment.md#inspect-before-changing-anything) first. Run `docker compose ls --all` to include stopped installations. For an existing installation, follow the [upgrade guide](docs/deployment.md#upgrade-and-rollback).

For a new installation, clone the candidate below. The last two commands must each print the [published commit for v0.4.0-rc.3](https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.3.txt). Stop if the reference is missing or either value differs.

```sh
git clone --no-checkout https://github.com/firatdem/Orenclocks.git
cd Orenclocks
git switch --detach v0.4.0-rc.3
git rev-parse 'refs/tags/v0.4.0-rc.3^{commit}'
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

1. In **Setup**, add a job, two phases and an account with the worker role. Allow both phases on the job.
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
