# Orenclocks installation and repository rules

Read [the operator guide](docs/deployment.md) first. The only supported single-host command path is `python ops/clock.py`. The manual operator and agent use the same entry point.

1. Confirm the intended target, trusted revision, deployment mode and authorization. Inspect the host, active Docker context, Compose availability, storage, occupied ports, existing projects, volumes and backup status read-only. Check for configuration by filename only. Never print environment dumps, resolved Compose configuration or container inspection with secrets.
2. Before changes, summarize missing inputs, resources, cost, downtime, data and exposure risks. Obtain explicit authorization for live deployment and any billable, public or destructive action. Publication of this repository needs its own approval. Stop if the target is ambiguous.
3. Preserve existing data. Never replace an existing config, change a project ID to bypass a problem, delete a production volume, prune Docker, or point tests at an installed database. For an existing system, verify the backup and recovery path before any upgrade. Use only trusted archives.
4. Use interactive setup on the owner's terminal for initial credentials and password resets. Never collect passwords, connection strings, cookies, backup contents or employee records in chat. Local mode binds loopback. Production needs a reviewed HTTPS endpoint.
5. Verify schema, both health probes, sign-in, restart persistence and an isolated restore. Use fictional records on a disposable system for workflow tests. Do not add test time to a real crew's records. Report exact commands and outcomes, intended URL, remaining unverified steps, rollback plan and any continuing costs.

Build changes independently. Use fictional fixtures and original copy only. Separate HTTP, business logic and database work. Do not edit applied migrations. Preserve scoped authorization, idempotency, audit atomicity and database constraints. Run the isolated test command after code changes. Keep release decisions with the owner.
