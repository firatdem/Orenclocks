"""Bounded, one-line request logs. Business history belongs in audit_events."""

import json
import sys
from datetime import UTC, datetime
from time import perf_counter_ns
from uuid import uuid4

from flask import g, request

_METHODS = {"GET", "HEAD", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"}
_QUIET = {"live", "ready", "static"}

# Include only known classifications, even for old receipts from a restored database.
_ERRORS = {
    "cancelled_key",
    "password_change_required",
    "self_password_reset",
    "missing_expected_settings",
    "invalid_expected_settings",
    "stale_settings",
    "stale_job_phases",
    "report_too_large",
    "already_assigned",
    "already_clocked_in",
    "already_voided",
    "ambiguous_time",
    "csrf",
    "database_unavailable",
    "empty_update",
    "expired_key",
    "forbidden",
    "future_entry",
    "generation_changed",
    "http_error",
    "inactive_pair",
    "inactive_worker",
    "internal_error",
    "invalid_active",
    "invalid_before",
    "invalid_body",
    "invalid_credentials",
    "invalid_email",
    "invalid_expected_end",
    "invalid_filter",
    "invalid_fold",
    "invalid_id",
    "invalid_interval",
    "invalid_job_id",
    "invalid_key",
    "invalid_kind",
    "invalid_name",
    "invalid_pair",
    "invalid_password",
    "invalid_period",
    "invalid_phase_id",
    "invalid_query",
    "invalid_reason",
    "invalid_role",
    "invalid_time",
    "invalid_timezone",
    "invalid_username",
    "invalid_worker_id",
    "json_required",
    "key_mismatch",
    "last_admin",
    "missing_expected_end",
    "name_taken",
    "nonexistent_time",
    "not_found",
    "not_ready",
    "open_shift",
    "origin",
    "overlap",
    "rate_limited",
    "self_lockout",
    "stale_entry",
    "stale_overtime",
    "timezone_changed",
    "unauthorized",
    "unchanged_entry",
    "unchanged_phase",
    "username_taken",
}


def authenticated(actor):
    # Never record the session, display name, or the worker targeted by a supervisor.
    g.actor_id, g.org_id = actor["id"], actor["org_id"]


def classify_error(code):
    g.error_code = code if isinstance(code, str) and code in _ERRORS else "other"


def init_app(app):
    # Register first so even a rejection by another before_request hook gets an ID.
    @app.before_request
    def start_request():
        g.started_ns = perf_counter_ns()
        g.request_id = uuid4().hex
        g.actor_id = g.org_id = g.error_code = None

    @app.after_request
    def finish_request(response):
        response.headers["X-Request-ID"] = g.request_id
        status = response.status_code
        if status < 400 and request.endpoint in _QUIET:
            return response

        if status >= 500:
            level, outcome = "error", "failed"
        elif status >= 400:
            level, outcome = "warning", "rejected"
        else:
            level, outcome = "info", "success"
        event = {
            "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": level,
            "request_id": g.request_id,
            "method": request.method if request.method in _METHODS else "OTHER",
            "route": request.url_rule.rule if request.url_rule else None,
            "endpoint": request.endpoint,
            "status": status,
            "duration_ms": round((perf_counter_ns() - g.started_ns) / 1_000_000, 3),
            "outcome": outcome,
            "error": g.error_code,
            "replayed": response.headers.get("Idempotency-Replayed") == "true",
            "org_id": g.org_id,
            "actor_id": g.actor_id,
        }
        try:
            # A single write avoids interleaved lines from multiple Gunicorn workers.
            sys.stderr.write(json.dumps(event, separators=(",", ":")) + "\n")
        except (OSError, ValueError):
            # A closed log stream must not change the response to a committed action.
            pass
        return response
