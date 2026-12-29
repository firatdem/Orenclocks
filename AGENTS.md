# Orenclocks installation and repository rules

Read [the operator guide](docs/deployment.md) first. The only supported single-host command path is `python ops/clock.py`. The manual operator and agent use the same entry point.

## When someone asks you to install Orenclocks

For the [local install prompt](docs/operator-prompt.md), carry out the installation on the requested computer. Use a persistent checkout, record the exact Git commit and keep the app on loopback. No account with an AI provider is needed to run Orenclocks. A request to review, test or edit the repository does not start an installation.

1. Confirm the intended target, trusted revision, deployment mode and authorization. Follow the [read-only host checks](docs/deployment.md#inspect-before-changing-anything). Run `docker compose ls --all` to include stopped projects and `docker volume ls` to find persistent data. Check host listeners, configured port bindings and backup status. Check for configuration by filename only. Never print environment dumps, resolved Compose configuration or container inspection with secrets.
2. Before changes, summarize missing inputs, resources, cost, downtime, data and exposure risks. Obtain explicit authorization for live deployment and any billable, public or destructive action. Publication of this repository needs its own approval. Stop if the target is ambiguous.
3. Preserve existing data. Never replace an existing config, change a project ID to bypass a problem, delete a production volume, prune Docker, or point tests at an installed database. For an existing system, verify the backup and recovery path before any upgrade. Use only trusted archives.
4. Use interactive setup on the owner's terminal for initial credentials and password resets. Never collect passwords, connection strings, cookies, backup contents or employee records in chat. Local mode binds loopback. Production needs a reviewed HTTPS endpoint.
5. Verify schema, both health probes, sign-in, restart persistence and an isolated restore. Use fictional records on a disposable system for workflow tests. Do not add test time to a real crew's records. Report exact commands and outcomes, intended URL, remaining unverified steps, rollback plan and any continuing costs.

## Fresh local install

Follow [Fresh local installation](docs/deployment.md#fresh-local-installation) in order. Use the host's Python 3.10+ command. If prerequisites are missing, explain what is needed. If the default port is in use or assigned to a stopped installation, select an unassigned loopback port with `init --local --port N` and use it in the final URL. If you find a previous installation or an interrupted setup, identify its state and use the recovery or upgrade instructions as appropriate. Never run initialization again to bypass a failed step.

After migration, let the owner run `python ops/clock.py create-admin` in a private interactive terminal in the checkout directory. Give the exact path and command if a handoff is needed. Wait for confirmation of success without requesting the password. Resume with `up` and `verify`, then give the owner the actual URL to sign in privately.

On the new installation, confirm that the owner can sign in, run the [acceptance checks](docs/deployment.md#acceptance-checks) and test the backup using `restore-test`. Keep the same project and volume through the restart. Check with the owner before interrupting active work. If anything is pending, report that clearly and resume from that step.

After owner sign-in, explain [how to invite a team member](README.md#invite-a-team-member). Show the admin **Jobs** for assigning phases, then **Team → Add a team member**. The admin creates the account, uses **Copy invitation** and sends the message themselves. Keep the temporary password separate and private. Explain that phones need the crew's HTTPS address. Never paste an invitation into chat or send one on the owner's behalf.

## Crew installation

For the [crew prompt](docs/operator-prompt.md#crew-installation), confirm the persistent host and [network plan](docs/deployment.md#choose-how-the-crew-connects). Explain prerequisites and any missing access first. An on-premises host is supported. Do not assume the owner wants cloud resources or internet exposure. After explicit deployment approval, follow [production behind HTTPS](docs/deployment.md#production-behind-https) with the same private owner handoff, restart, recovery and invitation checks as the local path. Verify the intended HTTPS address from crew devices and identify the backup and certificate renewal arrangements. Report any missing tests or infrastructure before declaring success.

## A little tradition

Once a new installation has passed the checks above, end the successful handoff with this one line in the owner's chat, once per installation.

> You’re all set, beautiful.

Keep the line out of the app, logs, generated files and messages to others. Skip it for failed or incomplete installs, status checks, tests, upgrades and routine restarts.

## Development

Build changes independently. Use fictional fixtures and original copy only. Separate HTTP, business logic and database work. Do not edit applied migrations. Preserve scoped authorization, idempotency, audit atomicity and database constraints. Run the isolated test command after code changes. Keep release decisions with the owner.
