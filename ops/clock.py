"""Run from a trusted checkout on the Docker host. Requires only Python's stdlib."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".env"
SECRET_FIELDS = ("ORENCLOCKS_DB_ADMIN_PASSWORD", "ORENCLOCKS_DB_PASSWORD", "ORENCLOCKS_SECRET_KEY")
CONFIG_FIELDS = {"ORENCLOCKS_PROJECT", "ORENCLOCKS_PORT", "ORENCLOCKS_COOKIE_SECURE", *SECRET_FIELDS}
TABLES = (
    "schema_migrations", "organizations", "users", "sessions", "login_attempts",
    "jobs", "phases", "job_phases", "time_entries", "audit_events", "action_receipts",
)
GENERATION_MIGRATION = "004_recovery_generation.sql"
RULES_MIGRATION = "008_job_time_rules.sql"


def private_file(path):
    return os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb")


def settings_from(path):
    # Read the same unambiguous subset of dotenv that init writes. Refuse
    # overrides before Compose can interpret a different project or secret.
    settings = {}
    for number, line in enumerate(path.read_text(encoding="ascii").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in CONFIG_FIELDS:
            raise SystemExit(f"Invalid configuration on line {number}. Check the original generated file.")
        if key in settings:
            raise SystemExit(f"Duplicate configuration setting on line {number}.")
        settings[key] = value
    return settings


def init(args):
    if not 1 <= args.port <= 65535:
        raise SystemExit("Port must be between 1 and 65535.")
    project = "orenclocks_" + secrets.token_hex(6)
    signing_key = secrets.token_hex(32)
    if args.recover_config:
        # Preserve the original HMAC identity of stored idempotency requests.
        # This is a different installation, so never reuse its DB or project ID.
        signing_key = settings_from(args.recover_config).get("ORENCLOCKS_SECRET_KEY", "")
        if not re.fullmatch(r"[0-9a-f]{64}", signing_key):
            raise SystemExit("Missing or invalid original signing key. Check your protected backup.")
    try:
        with private_file(CONFIG) as handle:
            handle.write((
                f"ORENCLOCKS_PROJECT={project}\n"
                f"ORENCLOCKS_PORT={args.port}\n"
                f"ORENCLOCKS_COOKIE_SECURE={int(args.production)}\n"
                f"ORENCLOCKS_DB_ADMIN_PASSWORD={secrets.token_hex(32)}\n"
                f"ORENCLOCKS_DB_PASSWORD={secrets.token_hex(32)}\n"
                f"ORENCLOCKS_SECRET_KEY={signing_key}\n"
            ).encode("ascii"))
    except FileExistsError:
        raise SystemExit("An existing .env was left untouched. See docs/deployment.md.")
    print(f"Initialized {project}. Keep .env private and back it up securely.")


class Stack:
    def __init__(self, project, manifest, env_file, **variables):
        self.command = [
            "docker", "compose", "--project-directory", str(ROOT),
            "--project-name", project, "--file", str(ROOT / manifest),
            "--env-file", str(ROOT / env_file),
        ]
        # Never let inherited Compose settings select another file, project or DB.
        self.env = {k: v for k, v in os.environ.items()
                    if not k.upper().startswith(("COMPOSE_", "ORENCLOCKS_", "CHECK_"))}
        self.env.update(variables)

    def __call__(self, *args, **kwargs):
        return subprocess.run([*self.command, *args], cwd=ROOT, env=self.env,
                              check=True, **kwargs)

    def db_up(self):
        self("up", "-d", "--build", "--wait", "db")

    def sql(self, query):
        return self(
            "exec", "-T", "db", "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
            "-U", "orenclocks", "-d", "orenclocks", "-c", query,
            stdout=subprocess.PIPE, text=True,
        ).stdout.strip()

    def app(self, action, service="app"):
        flags = [] if action in {"create-admin", "reset-password"} else ["-T"]
        self("run", "--rm", "--no-deps", *flags, service, "python", "-m", "orenclocks", action)


def installed():
    if not CONFIG.is_file():
        raise SystemExit("Missing .env. For an existing install restore its original config.")
    settings = settings_from(CONFIG)
    project = settings.get("ORENCLOCKS_PROJECT", "")
    port = settings.get("ORENCLOCKS_PORT", "")
    if (not re.fullmatch(r"orenclocks_[a-f0-9]{12}", project)
            or not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535
            or settings.get("ORENCLOCKS_COOKIE_SECURE") not in {"0", "1"}):
        raise SystemExit("Invalid project, port or cookie setting in .env.")
    credentials = [settings.get(name, "") for name in SECRET_FIELDS]
    if (any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in credentials)
            or len(set(credentials)) != len(credentials)):
        raise SystemExit("Missing, malformed or repeated secret in .env. Check the protected original.")
    print(f"Installation {project} on 127.0.0.1:{port}", flush=True)
    return Stack(project, "compose.yaml", ".env"), int(port)


@contextmanager
def sandbox():
    project = "orenclocks_check_" + secrets.token_hex(10)
    stack = Stack(project, "ops/compose.check.yaml", ".env.example",
                  CHECK_DB_ADMIN_PASSWORD=secrets.token_hex(32),
                  CHECK_DB_PASSWORD=secrets.token_hex(32),
                  CHECK_SECRET_KEY=secrets.token_hex(32))
    print(f"Disposable project {project}", flush=True)
    try:
        stack.db_up()
        yield stack
    finally:
        # Only the randomly named test project has this cleanup path.
        stack("down", "--volumes", "--rmi", "local")


def check_health(port, endpoint):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", f"/health/{endpoint}")
        response = conn.getresponse()
        if response.status != 200:
            raise SystemExit(f"Health check {endpoint} returned {response.status}.")
        # A different listener can return 200 too. Never print a response body.
        mime = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
        body = response.read(1025)
        if (mime != "application/json" or len(body) > 1024
                or json.loads(body.decode("utf-8")) != {"status": endpoint}):
            raise ValueError
    except (HTTPException, ValueError):
        raise SystemExit(f"Unexpected Orenclocks response at /health/{endpoint}. Check the listener.") from None
    finally:
        conn.close()
    print(f"GET /health/{endpoint} returned 200 with the expected status.")


def verify(stack, port):
    # Both queries are scoped to the configured project. A healthy installation
    # on another port must not satisfy verification for a stopped app.
    running = stack("ps", "--quiet", "--status", "running", "app",
                    stdout=subprocess.PIPE, text=True).stdout.split()
    if len(running) != 1:
        raise SystemExit("Expected one running app in this Compose project. Check startup.")
    binding = stack("port", "app", "8000", stdout=subprocess.PIPE, text=True).stdout.strip()
    if binding != f"127.0.0.1:{port}":
        raise SystemExit("The running app does not own the configured loopback port.")
    stack.app("check")
    # Migrations and isolated restores can legitimately precede create-admin.
    # Only the installed, post-bootstrap verification requires an active admin.
    if stack.sql("""
        SELECT EXISTS (
            SELECT FROM public.organizations o JOIN public.users u ON u.org_id = o.id
            WHERE u.active AND u.role = 'admin'
        )
    """) != "t":
        raise SystemExit("No active administrator. Complete create-admin on a new installation "
                         "or review the recovery guide for an existing one.")
    print("Verified the project binding and an active organization administrator.")
    for endpoint in ("live", "ready"):
        check_health(port, endpoint)


def backup(stack):
    folder = ROOT / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = folder / f"orenclocks-{stamp}.dump"
    with private_file(path) as handle:
        try:
            # A recovered database must never serve requests with the old
            # generation, even if recovery stops before the rotation step.
            stack("exec", "-T", "db", "pg_dump", "-Fc", "-U", "orenclocks",
                  "--exclude-table-data=public.sessions", "--exclude-table-data=public.recovery_state",
                  "-d", "orenclocks", stdout=handle)
            if handle.tell() == 0:
                raise SystemExit("Empty archive. Do not use it.")
        except BaseException:
            handle.close()
            path.unlink()
            raise
    print(f"Created {path}. Run restore-test before relying on it.")


def restore(stack, archive):
    # No --clean, drop or overwrite. Stop on the first error and roll back.
    if stack.sql("SELECT count(*) FROM pg_tables WHERE schemaname='public'") != "0":
        raise SystemExit("Destination contains tables. Restore requires a fresh database.")
    with archive.open("rb") as source:
        stack("exec", "-T", "db", "pg_restore", "--no-owner", "--no-privileges", "--no-comments",
              "--exit-on-error", "--single-transaction", "-U", "orenclocks",
              "-d", "orenclocks", stdin=source)
    # An older or externally prepared dump might still have sessions. An
    # archive with migration 004 must have the table even if its row is absent.
    stack.sql("DELETE FROM public.sessions")
    has_generation = stack.sql(
        f"SELECT EXISTS (SELECT FROM public.schema_migrations WHERE name='{GENERATION_MIGRATION}')"
    ) == "t"
    if has_generation:
        stack.sql("""
            INSERT INTO public.recovery_state (singleton, generation) VALUES (true, gen_random_uuid())
            ON CONFLICT (singleton) DO UPDATE SET generation = excluded.generation
        """)
    tables = TABLES + ("recovery_state",) if has_generation else TABLES
    if stack.sql(f"SELECT EXISTS (SELECT FROM public.schema_migrations WHERE name='{RULES_MIGRATION}')") == "t":
        tables += ("overtime_approvals",)
    for table in tables:
        print(f"{table} rows = {stack.sql(f'SELECT count(*) FROM public.{table}')}")
    return has_generation


def has_pending_migrations(stack):
    # A recovery generation does not imply all later migrations are present.
    # Keep migrations explicit on a persistent target and rehearse them in isolation.
    applied = stack.sql("SELECT name FROM public.schema_migrations ORDER BY name").splitlines()
    expected = sorted(path.name for path in (ROOT / "migrations").glob("[0-9][0-9][0-9]_*.sql"))
    if not applied or applied != expected[:len(applied)]:
        raise SystemExit("Archive migration history does not match this checkout. Keep ingress closed.")
    return len(applied) < len(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("init")
    mode = start.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", action="store_true")
    mode.add_argument("--production", action="store_true")
    start.add_argument("--port", type=int, default=8000)
    start.add_argument("--recover-config", type=Path, metavar="ORIGINAL_ENV_FILE",
                       help="Copy only the original signing key into a fresh installation")
    for name in ("db-up", "migrate", "create-admin", "reset-password", "up", "verify",
                 "backup", "test", "stop", "logs", "config-check", "prune"):
        commands.add_parser(name)
    commands.add_parser("restore-test").add_argument("archive", type=Path)
    recover = commands.add_parser("restore-new")
    recover.add_argument("archive", type=Path)
    recover.add_argument("--confirm-empty", action="store_true", required=True)
    args = parser.parse_args()
    action = args.action

    if action == "init":
        return init(args)
    if action in {"test", "restore-test"}:
        with sandbox() as stack:
            if action == "test":
                stack("exec", "-T", "db", "createdb", "-U", "postgres", "orenclocks_test")
                stack("exec", "-T", "db", "psql", "-U", "postgres", "-d", "orenclocks_test",
                      "-c", "CREATE EXTENSION IF NOT EXISTS btree_gist")
                stack("build", "test", "verify")
                stack("run", "--rm", "--no-deps", "-T", "test")
                # Exercise the actual non-root Gunicorn image, separate from pytest.
                stack.app("migrate", service="verify")
                stack.sql((ROOT / "tests" / "runtime_cutoff.sql").read_text(encoding="utf-8"))
                stack("up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "verify")
                print("Gunicorn runtime image passed both HTTP health checks.")
                for _ in range(12):
                    result = stack.sql("""
                        SELECT count(*) = 2 AND count(DISTINCT e.id) = 2
                        FROM time_entries e JOIN audit_events a
                          ON a.org_id = e.org_id AND a.entity_id = e.id::text
                        WHERE e.estimated_end AND e.ended_at = e.auto_close_at
                          AND e.ended_at <= clock_timestamp() AND a.action = 'system.auto_close'
                    """)
                    if result == "t":
                        break
                    time.sleep(1)
                else:
                    raise SystemExit("Runtime scheduled clock-out verification failed.")
                print("Gunicorn closed and audited both disposable shifts at their saved cutoffs.")
            else:
                restore(stack, args.archive)
                stack("build", "verify")
                if has_pending_migrations(stack):
                    print("Testing an older archive. Applying migrations only in the disposable project.")
                    stack.app("migrate", service="verify")
                stack.app("check", service="verify")
        return

    stack, port = installed()
    if action == "db-up":
        stack.db_up()
    elif action == "migrate":
        stack("build", "app")
        stack.app("migrate")
        stack.app("check")
    elif action in {"create-admin", "reset-password"}:
        if not sys.stdin.isatty():
            raise SystemExit("Use an owner-operated interactive terminal.")
        stack.app(action)
    elif action == "prune":
        stack.app("prune")
    elif action == "up":
        stack("up", "-d", "--wait", "--no-build", "app")
    elif action == "verify":
        verify(stack, port)
    elif action == "backup":
        backup(stack)
    elif action == "restore-new":
        restore(stack, args.archive)
        if not has_pending_migrations(stack):
            stack("build", "app")
            stack.app("check")
        else:
            print("Older archive restored. Keep ingress closed and run the migrate command before startup.")
    elif action == "stop":
        stack("stop")
    elif action == "logs":
        stack("logs", "--tail", "100", "app")
    elif action == "config-check":
        stack("config", "--quiet")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"Docker command failed with exit code {error.returncode}. See docs/deployment.md.")
    except (OSError, UnicodeError) as error:
        sys.exit(f"Operation failed ({type(error).__name__}). Check Docker, files and permissions.")
