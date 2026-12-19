# Maintainer release checklist

The Git tag `v0.4.0-rc.1` identifies the [tested source](https://github.com/firatdem/Orenclocks/commit/9620139821035ae4e39b53a923a37599cc27a781). A GitHub release, billing changes and deployment each require separate owner approval.

## Verify the candidate

1. Start with a clean tree. Review every branch, tag, prior commit, issue, pull request, attachment and Actions log that would become public. Confirm that author details may be public. Scan the full history with a trusted local scanner such as `gitleaks git --log-opts="--all" --redact=100`. Inspect screenshots visually. A secret match requires private review and rotation if genuine.
2. Run [all contributor checks](../CONTRIBUTING.md) on a clean archive. Verify that the archive contains the expected project files, license, font notices, guide and lockfile. Never include generated settings or backups.
3. Use the [operator guide](deployment.md) for a fictional, isolated fresh installation. Exercise all roles, temporary passwords, both CSV downloads, lost replies and restart persistence. Rehearse an upgrade and rollback from trusted backups on isolated storage. Preserve the installed project.
4. Inspect the exact runtime and database images. Run a current vulnerability scanner against the local image IDs. For example, use `trivy image --scanners vuln --severity HIGH,CRITICAL IMAGE_ID` with approved database downloads. Review all results, including packages lacking an upstream fix. Refresh image digests deliberately, rebuild without a stale package cache and run the suite again. Keep PostgreSQL major and locale compatibility under review.
5. Record the tested SHA, tag, dependency versions, limitations and rollback procedure. Verify `git rev-parse HEAD` equals `git rev-parse 'v0.4.0-rc.1^{commit}'`. Never move a reviewed candidate tag. Use another candidate for changes.

## Repository controls

- The [checks workflow](../.github/workflows/checks.yml) runs on public main pushes and pull requests. On private repositories it requires a manual dispatch after authorizing runner usage. A skipped job is not evidence of verification. Keep workflow permissions read-only and avoid putting deployment credentials in test jobs.
- Review [weekly dependency updates](../.github/dependabot.yml), vulnerability alerts and security update pull requests. Check Docker and GitHub Actions digests, the pinned gosu source and npm lockfile. Test major database updates separately.
- When the repository plan supports [branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches), protect `main`. Require a pull request and the successful `verify` check, disallow force pushes and deletion, and confirm with a test pull request. Require an independent approval when another maintainer is available. Run the job successfully before selecting it as a required check.
- Review [GitHub’s visibility consequences](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility) with the owner. After an authorized visibility change, enable [private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/working-with-repository-security-advisories/configuring-private-vulnerability-reporting-for-a-repository) and confirm that the [security policy](../SECURITY.md) leads to a working private channel. Verify secret scanning, protections and repository access.
- Before announcing availability, repeat an unauthenticated clone of the exact tag and verify the documented setup. Publish only the approved source and release notes. The project does not deploy from CI.
