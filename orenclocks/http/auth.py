import hmac
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request

from orenclocks.db import connect
from orenclocks.errors import Problem
from orenclocks.services.auth import digest, identify, keyed_digest, sign_in, sign_out
from orenclocks.validation import body

bp = Blueprint("auth", __name__)
COOKIE = "orenclocks"


def require(*roles):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            token = request.cookies.get(COOKIE, "")
            if not token:
                raise Problem(401, "unauthorized", "Sign in to continue.")
            g.token_hash = digest(token)
            with connect() as conn:
                actor = identify(conn, g.token_hash)
            if roles and actor["role"] not in roles:
                raise Problem(403, "forbidden", "Your account does not have permission.")
            if request.method not in ("GET", "HEAD"):
                supplied = request.headers.get("X-CSRF-Token", "").encode()
                if not hmac.compare_digest(supplied, keyed_digest("csrf", token).encode()):
                    raise Problem(403, "csrf", "Refresh this page and try again.")
            return view(actor, *args, **kwargs)

        return wrapped

    return decorate


@bp.post("/api/login")
def login():
    actor, token = sign_in(body(("username", "password")), request.cookies.get(COOKIE, ""))
    response = jsonify(user=actor, csrf_token=keyed_digest("csrf", token))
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
@require()
def session(actor):
    return {"user": actor, "csrf_token": keyed_digest("csrf", request.cookies[COOKIE])}


@bp.post("/api/logout")
@require()
def logout(actor):
    body(())
    sign_out(actor, g.token_hash)
    response = jsonify(signed_out=True)
    response.delete_cookie(
        COOKIE, path="/", secure=current_app.config["COOKIE_SECURE"], httponly=True, samesite="Strict"
    )
    return response
