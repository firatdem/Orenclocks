"""Opaque revocable sessions, with all authority resolved against PostgreSQL."""

import hashlib
import hmac
import secrets
from functools import lru_cache

from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash

from orenclocks.db import connect
from orenclocks.errors import Problem
from orenclocks.repositories import auth as repo
from orenclocks.validation import username


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def keyed_digest(purpose, value):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, (purpose + ":" + value).encode(), "sha256").hexdigest()


def identify(conn, token_hash, lock_for=None, lock_with=None):
    row = repo.actor(conn, token_hash, lock_for, lock_with)
    if not row:
        raise Problem(401, "unauthorized", "Sign in to continue.")
    return row


@lru_cache(maxsize=1)
def _dummy():
    return generate_password_hash(secrets.token_hex(32))


def sign_in(data, old_token):
    name = username(data["username"])
    password = data["password"]
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise Problem(400, "invalid_credentials", "Enter a username and password.")
    bucket = keyed_digest("login", name)
    with connect() as conn:
        if repo.attempt_count(conn, bucket) >= 10:
            raise Problem(429, "rate_limited", "Too many attempts. Try again in 15 minutes.")
        user = repo.active_user(conn, name)
        ok = check_password_hash(user["password_hash"] if user else _dummy(), password)
        if not ok or not user:
            repo.failed(conn, bucket)
        else:
            token = secrets.token_urlsafe(32)
            repo.issue(conn, user, bucket, digest(old_token), digest(token))
            return identify(conn, digest(token)), token
    # Fail after committing the attempt counter.
    raise Problem(401, "invalid_credentials", "Username or password is incorrect.")


def sign_out(actor, token_hash):
    with connect() as conn:
        repo.revoke(conn, actor, token_hash)
