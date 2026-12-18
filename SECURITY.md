# Security policy

## Reporting a problem privately

Use [Report a vulnerability](https://github.com/firatdem/Orenclocks/security/advisories/new) when private reporting is available. During private testing, contact the maintainer through the private channel used to grant repository access. If neither route is available, ask the maintainer for a private contact without including any details of the issue.

Keep security findings out of public issues and pull requests. Include the affected release or commit, deployment mode, expected behavior, observed impact and a minimal example with fictional data. A request ID can help a local operator correlate an error. Never send real employee data, raw logs, session values, environment files, passwords, dumps or screenshots of a live crew.

The maintainer will review the report privately, coordinate validation and schedule disclosure with the reporter. Operators should review advisories before upgrading.

## Supported versions

The current 0.4 release candidate is the supported preview for testing. Earlier previews do not receive backports. Review [migration and rollback instructions](docs/deployment.md#upgrade-and-rollback) before upgrading. Use a current supported Docker installation. Maintain encrypted backups and test recovery before trusting real records to an installation.

## Boundaries

The default installation binds to loopback. Remote access requires the [HTTPS setup](docs/deployment.md#production-behind-https), a reviewed proxy and host access controls. Keep configuration, backups and application logs private. The application database role owns the schema. Host and database administrators are trusted. Use a separate browser profile per person. The UI can lock while disconnected, but an offline device cannot confirm server revocation.
