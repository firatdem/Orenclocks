import os

import psycopg
from flask import Flask, render_template, request
from werkzeug.exceptions import HTTPException

from orenclocks import db, observability
from orenclocks.errors import Problem


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE_URL=os.getenv("DATABASE_URL"),
        SECRET_KEY=os.getenv("SECRET_KEY"),
        COOKIE_SECURE=os.getenv("COOKIE_SECURE") != "0",
        MAX_CONTENT_LENGTH=32768,
    )
    if config:
        app.config.update(config)
    if not app.config["DATABASE_URL"] or len(app.config["SECRET_KEY"] or "") < 32:
        raise RuntimeError("Configure DATABASE_URL and a random SECRET_KEY of at least 32 characters.")

    from orenclocks.http import (
        actions,
        audit,
        auth,
        board,
        clock,
        exports,
        job_admin,
        management,
        overtime,
        phases,
    )

    for module in (actions, audit, auth, board, clock, exports, job_admin, management, overtime, phases):
        app.register_blueprint(module.bp)

    observability.init_app(app)

    @app.before_request
    def check_origin():
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return
        origin = request.headers.get("Origin")
        scheme = "https" if app.config["COOKIE_SECURE"] else "http"
        if origin is not None and origin.lower() != f"{scheme}://{request.host}".lower():
            raise Problem(403, "origin", "Request origin does not match this installation.")
        if not request.is_json:
            raise Problem(415, "json_required", "Use application/json.")

    @app.after_request
    def headers(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; base-uri 'none'; form-action 'self'; "
                "frame-ancestors 'none'; object-src 'none'",
            }
        )
        return response

    @app.errorhandler(Problem)
    def expected(error):
        observability.classify_error(error.code)
        return error.body, error.status

    @app.errorhandler(psycopg.Error)
    def unavailable(error):
        observability.classify_error("database_unavailable")
        return (
            {"error": "database_unavailable", "message": "Outcome uncertain. Retry this same action."},
            503,
            {"Retry-After": "3"},
        )

    @app.errorhandler(HTTPException)
    def protocol(error):
        observability.classify_error("http_error")
        return {"error": "http_error", "message": error.name}, error.code

    @app.errorhandler(Exception)
    def internal(error):
        if app.testing:
            raise error
        observability.classify_error("internal_error")
        return {"error": "internal_error", "message": "Outcome uncertain. Retry this same action."}, 500

    @app.get("/audit")
    @app.get("/board")
    @app.get("/reports")
    @app.get("/jobs")
    @app.get("/team")
    @app.get("/setup")
    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/health/live")
    def live():
        return {"status": "live"}

    @app.get("/health/ready")
    def ready():
        if db.ready():
            return {"status": "ready"}
        observability.classify_error("not_ready")
        return {"status": "not_ready"}, 503

    return app
