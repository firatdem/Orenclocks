"""Opaque revocable sessions, with all authority resolved against PostgreSQL."""

import hashlib
import hmac
import secrets
from functools import lru_cache

from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash

from orenclocks.db import audit, connect
from orenclocks.errors import Problem
from orenclocks.repositories import auth as repo
from orenclocks.validation import password_hash, username


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def keyed_digest(purpose, value):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, (purpose + ":" + value).encode(), "sha256").hexdigest()


def require_personal_password(actor):
    if actor["must_change_password"]:
        raise Problem(403, "password_change_required", "Change your temporary password to continue.")


def identify(conn, token_hash, lock_for=None, lock_with=None, *, allow_temporary=False):
    row = repo.actor(conn, token_hash, lock_for, lock_with)
    if not row:
        raise Problem(401, "unauthorized", "Sign in to continue.")
    if not allow_temporary:
        # Recheck even for callers performing a mutation after a lock wait.
        require_personal_password(row)
    return row


def record_activity(conn, actor, token_hash):
    if not repo.touch(conn, actor, token_hash):
        raise Problem(401, "unauthorized", "Sign in to continue.")


@lru_cache(maxsize=1)
def _dummy():
    return generate_password_hash(secrets.token_hex(32))


def _password_bucket(conn, name):
    # Share the same counter and lock order for both current-password checks.
    bucket = keyed_digest("login", name)
    if repo.attempt_count(conn, bucket) >= 10:
        raise Problem(429, "rate_limited", "Too many attempts. Try again in 15 minutes.")
    return bucket


def sign_in(data, old_token):
    name = username(data["username"])
    password = data["password"]
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise Problem(400, "invalid_credentials", "Enter a username and password.")
    with connect() as conn:
        bucket = _password_bucket(conn, name)
        user = repo.active_user(conn, name)
        ok = check_password_hash(user["password_hash"] if user else _dummy(), password)
        if not ok or not user:
            repo.failed(conn, bucket)
        else:
            token = secrets.token_urlsafe(32)
            repo.issue(conn, user, bucket, digest(old_token), digest(token))
            return identify(conn, digest(token), allow_temporary=True), token
    # Fail after committing the attempt counter.
    raise Problem(401, "invalid_credentials", "Username or password is incorrect.")


def sign_out(actor, token_hash):
    with connect() as conn:
        repo.revoke(conn, actor, token_hash)


def change_password(actor, token_hash, data):
    current, new = data["current_password"], data["new_password"]
    if not isinstance(current, str) or not 1 <= len(current) <= 128:
        raise Problem(400, "invalid_credentials", "Enter your current password.")
    with connect() as conn:
        bucket = _password_bucket(conn, actor["username"])
        active = identify(conn, token_hash, lock_for=actor, allow_temporary=True)
        if not check_password_hash(repo.current_hash(conn, active), current):
            repo.failed(conn, bucket)
        else:
            if current == new:
                raise Problem(422, "invalid_password", "Choose a different password.")
            repo.replace_password(conn, active, bucket, password_hash(new))
            audit(
                conn, active, "user.password_changed", "user", active["id"],
                after={"id": active["id"], "password_changed": True},
            )
            return
    # Commit failed attempts before returning an error, just as at sign-in.
    raise Problem(400, "invalid_credentials", "Your current password is incorrect.")
