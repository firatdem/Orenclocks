# Orenclocks

Orenclocks is a self-hosted time clock for small crews. Workers choose a job and phase on their phone. Managers can see who's working where, correct missed punches and export hours by job and phase.

One installation serves one organization. The Flask application and PostgreSQL run without a hosted account, AI service or external runtime API. This pre-release has been tested locally with Docker Compose. See the [verification record](docs/verification.md) for coverage and remaining checks.

## What happens during a shift

Sam clocks in at 8 a.m., changes phase at 11 a.m. and clocks out at 4 p.m. The change ends one entry and starts the next at the same instant. The costing report keeps both rows.

| Job | Phase | Entries | Workers | Hours |
| --- | --- | ---: | ---: | ---: |
| Bridge House | Rough-in | 1 | 1 | 3 |
| Bridge House | Finishing | 1 | 1 | 5 |

If Sam's phone lost the 8 a.m. response and retries that action at 4:05 p.m., the server returns the original clock-in receipt. Sam stays clocked out. The [clock tests](tests/test_clock.py) reproduce this case with two sessions, and the [engineering decisions](docs/decisions.md) explain how PostgreSQL protects each action.

## Try it on one host

Use a trusted checkout or unpack the source archive into a persistent directory. From the directory containing `compose.yaml`, use Python 3.10+ on the host, Docker with Linux containers and the Docker Compose plugin. Use `python3` if your host has no `python` command. Review [the operator guide](docs/deployment.md) before touching existing data.

```sh
python ops/clock.py init --local
python ops/clock.py config-check
python ops/clock.py db-up
python ops/clock.py migrate
python ops/clock.py create-admin
python ops/clock.py up
python ops/clock.py verify
```

The owner types the first administrator password privately at the terminal. Keep the generated `.env` safe. Open [Orenclocks on this host](http://127.0.0.1:8000). This local configuration is reachable only on that host. Remote phones require [production HTTPS setup](docs/deployment.md#production-behind-https).

1. In **Setup**, add a job, two phases and an account with the worker role. Allow both phases on the job.
2. Sign in as the worker. Select the job and first phase, clock in, change phase and clock out.
3. In a separate browser profile, open **Crew** as the administrator to check current status. In **Reports**, include today's date by choosing tomorrow as the exclusive end. Confirm two rows. The summary CSV uses the same period.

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
| [Engineering decisions](docs/decisions.md) | Trade-offs with code and test references |
| [Verification record](docs/verification.md) | What was checked and what still depends on an operator |
| [Deployment and recovery](docs/deployment.md) | Fresh install, TLS, backups, upgrades, rollback and troubleshooting |
| [Agent instructions](AGENTS.md) and [copyable prompt](docs/operator-prompt.md) | The same deployment path with an agent |

The browser client lives in `orenclocks/templates` and `orenclocks/static`. HTTP handlers in `orenclocks/http` call business services in `orenclocks/services`. SQL access lives in `orenclocks/repositories` and `orenclocks/db.py`. Apply versioned SQL in `migrations` explicitly. The test suite uses real PostgreSQL.

## License

Orenclocks is licensed under the [Apache License, Version 2.0](LICENSE). The [bundled fonts](orenclocks/static/fonts/README.md) retain their own copyright notices and SIL Open Font License 1.1 terms.
