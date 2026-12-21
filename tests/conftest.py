"""Randomly named PostgreSQL databases for the suite and isolated upgrade checks."""

import os
import secrets
from contextlib import contextmanager
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row

from orenclocks import create_app
from orenclocks.db import migrate
from orenclocks.validation import password_hash

PASSWORD = secrets.token_urlsafe(20)


@contextmanager
def isolated_app():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Provide a disposable TEST_DATABASE_URL or run python ops/clock.py test.")
    with psycopg.connect(url, autocommit=True) as admin:
        if admin.info.dbname != "orenclocks_test":
            pytest.fail("Use a dedicated database named orenclocks_test.")
        name = "pc_test_" + uuid4().hex
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            application = create_app(
                {
                    "DATABASE_URL": make_conninfo(url, dbname=name),
                    "TESTING": True,
                    "SECRET_KEY": secrets.token_hex(32),
                    "COOKIE_SECURE": False,
                }
            )
            yield application
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture(scope="session")
def app():
    with isolated_app() as application:
        with application.app_context():
            migrate()
            migrate()
        yield application


@pytest.fixture
def db(app):
    with psycopg.connect(
        app.config["DATABASE_URL"], autocommit=True, row_factory=dict_row, options="-c timezone=UTC"
    ) as conn:
        # Only touch the random database created above.
        assert conn.info.dbname.startswith("pc_test_")
        with conn.transaction():
            conn.execute("ALTER TABLE audit_events DISABLE TRIGGER audit_is_append_only")
            conn.execute("TRUNCATE organizations, login_attempts RESTART IDENTITY CASCADE")
            conn.execute("ALTER TABLE audit_events ENABLE TRIGGER audit_is_append_only")
        yield conn


@pytest.fixture(scope="session")
def hashed():
    return password_hash(PASSWORD)


@pytest.fixture
def seed(db, hashed):
    return seed_crew(db, hashed)


def seed_crew(db, hashed):
    ids = {"password": PASSWORD}
    org = db.execute("""INSERT INTO organizations(name,timezone)
                        VALUES ('Cedar Workshop','America/New_York') RETURNING id""").fetchone()["id"]
    ids["org_id"] = org
    for name, role in [
        ("admin", "admin"),
        ("manager", "manager"),
        ("worker", "worker"),
        ("worker2", "worker"),
    ]:
        ids[name + "_id"] = db.execute(
            """
            INSERT INTO users(org_id,username,display_name,password_hash,role)
            VALUES (%s,%s,%s,%s,%s) RETURNING id
        """,
            (org, name, name.title(), hashed, role),
        ).fetchone()["id"]
    job = db.execute(
        "INSERT INTO jobs(org_id,name) VALUES (%s,'Bridge House') RETURNING id", (org,)
    ).fetchone()["id"]
    ids["job_id"] = job
    for key, name in [("phase_id", "Rough-in"), ("phase2_id", "Finishing")]:
        phase = db.execute(
            "INSERT INTO phases(org_id,name) VALUES (%s,%s) RETURNING id", (org, name)
        ).fetchone()["id"]
        db.execute("INSERT INTO job_phases(org_id,job_id,phase_id) VALUES (%s,%s,%s)", (org, job, phase))
        ids[key] = phase
    return ids


def login(client, username="worker"):
    response = client.post("/api/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.json
    client.csrf = response.json["csrf_token"]
    client.generation = response.json["generation"]
    return client.csrf


def send(client, path, payload, key=None, method="POST"):
    headers = {
        "Idempotency-Key": str(key or uuid4()),
        "X-CSRF-Token": client.csrf,
        "X-Orenclocks-Generation": client.generation,
    }
    return client.open(path, method=method, json=payload, headers=headers)
