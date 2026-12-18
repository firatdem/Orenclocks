from flask import Blueprint

from orenclocks.db import connect
from orenclocks.http.actions import execute
from orenclocks.http.auth import require
from orenclocks.services import clock, management
from orenclocks.validation import body, positive_id

bp = Blueprint("clock", __name__)


@bp.get("/api/status")
@require()
def status(actor):
    with connect() as conn:
        return {"entry": clock.current(conn, actor), "server_time": clock.instant(conn).isoformat()}


@bp.get("/api/catalog")
@require()
def catalog(actor):
    with connect() as conn:
        return {"jobs": clock.catalog(conn, actor)}


@bp.get("/api/entries")
@require()
def entries(actor):
    with connect() as conn:
        return {"entries": clock.history(conn, actor)}


def _action(actor, op, fields):
    payload = {k: positive_id(v) for k, v in body(fields).items()}
    return execute(actor, op, payload, lambda conn: clock.change(conn, actor, op, payload))


@bp.post("/api/clock-in")
@require()
def clock_in(actor):
    return _action(actor, "clock-in", ("job_id", "phase_id"))


@bp.post("/api/clock-out")
@require()
def clock_out(actor):
    return _action(actor, "clock-out", ("entry_id",))


@bp.post("/api/switch")
@require()
def switch(actor):
    return _action(actor, "switch", ("entry_id", "job_id", "phase_id"))


def _crew_action(actor, op, fields):
    payload = body(("worker_id", "reason", *fields))
    worker_id = positive_id(payload["worker_id"])
    reason = management.text(payload["reason"], "reason", 500)
    data = {field: positive_id(payload[field]) for field in fields}
    return execute(
        actor,
        "crew." + op,
        payload,
        lambda conn, member: clock.change(conn, actor, op, data, member=member, reason=reason),
        crew_member_id=worker_id,
    )


@bp.post("/api/management/clock-in")
@require("admin", "manager")
def crew_clock_in(actor):
    return _crew_action(actor, "clock-in", ("job_id", "phase_id"))


@bp.post("/api/management/clock-out")
@require("admin", "manager")
def crew_clock_out(actor):
    return _crew_action(actor, "clock-out", ("entry_id",))
