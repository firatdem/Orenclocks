"""Host-local maintenance. Passwords are read only from an interactive terminal."""

import argparse
import getpass
import sys

import psycopg

from orenclocks import create_app, db
from orenclocks.errors import Problem
from orenclocks.repositories.auth import prune_sessions
from orenclocks.services.auth import keyed_digest
from orenclocks.services.management import check_timezone, text
from orenclocks.validation import password_hash, username


def _password():
    password = getpass.getpass("New password (12–128 characters): ")
    if password != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords did not match.")
    return password_hash(password)


def create_admin():
    with db.connect() as conn:
        if conn.execute("SELECT id FROM organizations").fetchone():
            raise SystemExit("Already initialized. Use reset-password if needed.")
    name = text(input("Organization name: "))
    timezone = input("IANA time zone (e.g. America/New_York): ").strip()
    check_timezone(timezone)
    login = username(input("First administrator username: "))
    display = text(input("Display name: "))
    hashed = _password()
    with db.connect() as conn:
        org = conn.execute(
            """
            INSERT INTO organizations(name,timezone) VALUES (%s,%s) RETURNING id
        """,
            (name, timezone),
        ).fetchone()
        actor = conn.execute(
            """
            INSERT INTO users(org_id,username,display_name,password_hash,role)
            VALUES (%s,%s,%s,%s,'admin') RETURNING org_id,id
        """,
            (org["id"], login, display, hashed),
        ).fetchone()
        db.audit(
            conn,
            actor,
            "organization.bootstrap",
            "organization",
            org["id"],
            after={"name": name, "timezone": timezone},
        )
    print("Organization and first administrator created.")


def reset_password():
    login = username(input("Username to reset: "))
    hashed = _password()
    with db.connect() as conn:
        # Keep the same counter -> user -> session lock order as sign-in.
        conn.execute("DELETE FROM login_attempts WHERE bucket=%s", (keyed_digest("login", login),))
        actor = conn.execute(
            """
            UPDATE users SET password_hash=%s, must_change_password=true
            WHERE org_id=(SELECT id FROM organizations) AND username=%s AND active
            RETURNING org_id,id
        """,
            (hashed, login),
        ).fetchone()
        if not actor:
            raise SystemExit("No active account found.")
        conn.execute(
            "DELETE FROM sessions WHERE org_id=%s AND user_id=%s", (actor["org_id"], actor["id"])
        )
        db.audit(
            conn,
            {"org_id": actor["org_id"], "id": None},
            "operator.password_reset",
            "user",
            actor["id"],
            reason="Host-local recovery by installation operator",
        )
    print("Temporary password set. Previous sessions revoked. Change it at the next sign-in.")


def prune():
    with db.connect() as conn:
        conn.execute("""UPDATE action_receipts SET response=NULL
                        WHERE response IS NOT NULL AND expires_at <= clock_timestamp()""")
        prune_sessions(conn)
        conn.execute("DELETE FROM login_attempts WHERE expires_at <= clock_timestamp()")
    print("Expired receipt bodies, sessions and login counters pruned.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=("migrate", "check", "create-admin", "reset-password", "prune")
    )
    command = parser.parse_args().command
    if command in ("create-admin", "reset-password") and not sys.stdin.isatty():
        raise SystemExit("Run from an interactive terminal. Never pipe passwords.")
    with create_app().app_context():
        if command == "migrate":
            db.migrate()
            print("Migrations applied.")
        elif not db.ready():
            raise SystemExit("Schema version mismatch. Check the deployment guide.")
        elif command == "check":
            print("Database and migrations ready.")
        elif command == "create-admin":
            create_admin()
        elif command == "reset-password":
            reset_password()
        else:
            prune()


if __name__ == "__main__":
    try:
        main()
    except Problem as exc:
        raise SystemExit(exc.message) from None
    except psycopg.Error as exc:
        if exc.diag.constraint_name == "open_shift_active_worker":
            raise SystemExit(
                "An inactive account has open time. Resolve the open entry on the previous "
                "revision before migrating. See the upgrade guide."
            ) from None
        raise SystemExit(
            f"Database operation failed ({exc.sqlstate or 'connection'}). Check configuration and schema."
        ) from None
    except (RuntimeError, KeyboardInterrupt, EOFError):
        raise SystemExit(
            "Operation cancelled or configuration invalid. See the deployment guide."
        ) from None
