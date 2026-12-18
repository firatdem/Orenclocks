# Contributing to Orenclocks

For security issues follow the [private reporting policy](SECURITY.md). For other issues give the revision, expected result, observed result and a small fictional example. Never include customer or employee records, secrets or live logs.

Start with the [specification](docs/specification.md), [engineering decisions](docs/decisions.md) and [operator guide](docs/deployment.md). Use a branch from the latest main commit. A local development checkout needs no installation or admin account to run the isolated suite.

## Run the checks

Use Python 3.10 or later, Docker Engine with the Compose plugin, Node.js 24 and npm. In a development virtual environment run the following from the repository root.

```sh
python -m pip install ruff==0.17.8
ruff check --target-version py310 ops
ruff check --target-version py312 orenclocks tests
python ops/clock.py test
npm ci --ignore-scripts
npm run browser:install
npm test
```

On Linux, Playwright may need operating system packages. Review the host change before using `npx --no-install playwright install --with-deps chromium` on a disposable runner. To use an installed Chrome instead, set `CHROME_PATH` to its executable and skip the browser download. Browser tests intercept fictional HTTP responses locally. The Docker suite uses a new temporary PostgreSQL project and exercises the runtime image. Never substitute an installation database.

## Submit a change

- Use original code and fictional records. Keep HTTP parsing, business rules and SQL separate. Preserve authorization on every request, including receipt replay.
- Add a regression test for each fix. Never edit an applied migration. Add a numbered SQL file, test the previous schema and describe recovery.
- Keep passwords, cookies, receipts, screenshots of real data and dumps out of commits and build logs.
- For significant changes record the alternatives, trade-offs, tests and revisit criteria in the engineering decisions. Update the operator and agent instructions together.
- Open a focused pull request with the commands run, outcomes, limitations and any impact on existing installations. Contributions use the project’s [Apache-2.0 license](LICENSE).
