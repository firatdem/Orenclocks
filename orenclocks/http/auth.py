import hmac
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request

from orenclocks.db import connect
from orenclocks.errors import Problem
from orenclocks.observability import authenticated
from orenclocks.services import auth
from orenclocks.validation import body

bp = Blueprint("auth", __name__)
COOKIE = "orenclocks"


def require(*roles, allow_temporary=False):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            token = request.cookies.get(COOKIE, "")
            if not token:
                raise Problem(401, "unauthorized", "Sign in to continue.")
            g.token_hash = auth.digest(token)
            with connect() as conn:
                actor = auth.identify(conn, g.token_hash, allow_temporary=True)
                authenticated(actor)
                if not allow_temporary:
                    auth.require_personal_password(actor)
                if roles and actor["role"] not in roles:
                    raise Problem(403, "forbidden", "Your account does not have permission.")
                # A tab can still hold the prior identity after another tab signs
                # in. Bind its reads to the same session when it supplies a token.
                if request.method not in ("GET", "HEAD") or "X-CSRF-Token" in request.headers:
                    supplied = request.headers.get("X-CSRF-Token", "").encode()
                    if not hmac.compare_digest(supplied, auth.keyed_digest("csrf", token).encode()):
                        raise Problem(403, "csrf", "Refresh this page and try again.")
                auth.record_activity(conn, actor, g.token_hash)
            return view(actor, *args, **kwargs)

        return wrapped

    return decorate


def _session_data(actor, token):
    generation = actor.pop("generation")
    return {"user": actor, "generation": generation, "csrf_token": auth.keyed_digest("csrf", token)}


@bp.post("/api/login")
def login():
    actor, token = auth.sign_in(body(("username", "password")), request.cookies.get(COOKIE, ""))
    authenticated(actor)
    response = jsonify(_session_data(actor, token))
    response.set_cookie(
        COOKIE,
        token,
        max_age=14 * 86400,
        secure=current_app.config["COOKIE_SECURE"],
        httponly=True,
        samesite="Strict",
        path="/",
    )
    return response


@bp.get("/api/session")
@require(allow_temporary=True)
def session(actor):
    return _session_data(actor, request.cookies[COOKIE])


def _signed_out():
    response = jsonify(signed_out=True)
    response.delete_cookie(
        COOKIE, path="/", secure=current_app.config["COOKIE_SECURE"], httponly=True, samesite="Strict"
    )
    return response


@bp.post("/api/logout")
@require(allow_temporary=True)
def logout(actor):
    body(())
    auth.sign_out(actor, g.token_hash)
    return _signed_out()


@bp.post("/api/change-password")
@require(allow_temporary=True)
def change_password(actor):
    auth.change_password(actor, g.token_hash, body(("current_password", "new_password")))
    return _signed_out()
