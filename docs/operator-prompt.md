# Install Orenclocks with a coding agent

## On this computer

Give this prompt to a coding agent with terminal access on the target computer. A public clone requires no GitHub credentials. Keep tokens and passwords out of chat.

```text
Install tag v0.4.0-rc.5 of https://github.com/firatdem/Orenclocks locally.
Before running project code, verify the tag and HEAD against the full commit at
https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.5.txt
Stop if unavailable or different.
Follow AGENTS.md and docs/deployment.md. Keep it on loopback, preserve existing
data and let me enter my admin credentials privately. Verify it and give me the URL.
Show me how to use Copy invitation and share temporary passwords separately.
```

The agent should inspect the machine and explain the plan first. During setup, enter your organization, time zone and administrator details in the private terminal. Tell the agent when that step succeeds. Open the URL it provides and confirm you can sign in. The final report should include the revision, URL, health checks, restart and backup recovery results, and any outstanding work.

After sign-in the agent should walk you through [inviting a team member](../README.md#invite-a-team-member). You choose who receives the invitation and give them their temporary password separately. A local trial link only works on the installation computer.

## Crew installation

Use this prompt with an agent that can work on the intended server. Decide [how phones will connect](deployment.md#choose-how-the-crew-connects) and who will maintain the host, certificates and backups. An office server can work without a cloud account.

```text
Help me set up Orenclocks for my crew from https://github.com/firatdem/Orenclocks.
Use tag v0.4.0-rc.5. Before running project code, verify the tag and HEAD against
https://raw.githubusercontent.com/firatdem/Orenclocks/main/docs/revisions/v0.4.0-rc.5.txt
Stop if unavailable or different. Follow AGENTS.md and docs/deployment.md.
Confirm the host and whether phones use office Wi-Fi, a VPN or public HTTPS.
Inspect first. Explain missing inputs, costs, downtime and exposure. Wait for
my approval before deployment or public, paid or destructive actions.
Preserve existing data. Let me enter credentials privately. Verify the backup,
restore, restart and phone access. Report the URL and any untested steps.
Show me how to use Copy invitation and share temporary passwords separately.
```

The agent should stop at a plan if it lacks host access or a trusted HTTPS endpoint. A successful loopback check alone does not establish crew access. Sign in from an actual crew phone before sharing the link.

The local checkout works without an agent. The [manual installation](deployment.md) uses the same commands.
