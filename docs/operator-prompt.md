# Install Orenclocks with a coding agent

## On this computer

Give this prompt to a coding agent with terminal access on the target computer. A public clone requires no GitHub credentials. Keep tokens and passwords out of chat.

```text
Install tag v0.4.0-rc.3 of https://github.com/firatdem/Orenclocks locally.
Before running project code, verify the tag and HEAD against the full commit at
https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.3.txt
Stop if unavailable or different.
Follow AGENTS.md and docs/deployment.md. Keep it on loopback, preserve existing
data and let me enter my admin credentials privately. Verify it and give me the URL.
Show me how to use Copy invitation and share temporary passwords separately.
```

The agent should inspect the machine and explain the plan first. During setup, enter your organization, time zone and administrator details in the private terminal. Tell the agent when that step succeeds. Open the URL it provides and confirm you can sign in. The final report should include the revision, URL, health checks, restart and backup recovery results, and any outstanding work.

After sign-in the agent should walk you through [inviting a team member](../README.md#invite-a-team-member). You choose who receives the invitation and give them their temporary password separately. A local trial link only works on the installation computer.

## On another host

Replace the three bracketed values. Use a machine you control. For access from other devices, plan the [HTTPS endpoint](deployment.md#production-behind-https) first.

> Install Orenclocks from [repository URL and trusted revision] on [target] in [local or production] mode. Inspect the target read-only first. Follow AGENTS.md and docs/deployment.md. Before acting, list missing inputs, changes, downtime and costs. Preserve existing data. Get my explicit approval before live deployment or any public, billable or destructive change. Keep credentials and employee data out of chat, logs and Git. Let me enter secrets locally. Run the documented commands and report the URL, checks passed, failures and anything unverified. Show me how to use Copy invitation and share temporary passwords separately. Do not publish the repository.

The local checkout works without an agent. The [manual installation](deployment.md) uses the same commands.
