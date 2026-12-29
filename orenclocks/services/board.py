"""Current crew status, without credentials or past assignments."""

from orenclocks.db import connect
from orenclocks.errors import Problem
from orenclocks.repositories import board
from orenclocks.repositories.management import begin_review, lock_user
from orenclocks.services.management import serialize_cutoff


def _can_clock(actor_id, role, worker_id, worker_role):
    return actor_id != worker_id and (role == "admin" or (role == "manager" and worker_role == "worker"))


def authorize_punch(conn, actor, worker_id):
    """Check the current relationship before returning even a saved receipt."""
    member = lock_user(conn, actor["org_id"], worker_id)
    if not member:
        raise Problem(404, "not_found", "Crew member not found.")
    if not _can_clock(actor["id"], actor["role"], member["id"], member["role"]):
        raise Problem(403, "forbidden", "You cannot clock this person in or out.")
    return member


def snapshot(actor):
    with connect() as conn:
        view = begin_review(conn, actor)
        if not view or actor["role"] not in ("admin", "manager"):
            raise Problem(403, "forbidden", "Your access changed. Sign in again.")
        crew = board.roster(conn, actor["org_id"])
        cutoffs = board.cutoffs(conn, actor["org_id"])
    on_clock = 0
    for member in crew:
        member["can_clock"] = _can_clock(
            actor["id"], actor["role"], member["worker_id"], member.pop("worker_role")
        )
        if member["started_at"] is not None:
            member["started_at"] = member["started_at"].isoformat()
            on_clock += 1
    return {
        "server_time": view["as_of"].isoformat(),
        "timezone": view["timezone"],
        "on_clock": on_clock,
        "off_clock": len(crew) - on_clock,
        "crew": crew,
        "cutoffs": [serialize_cutoff(row) for row in cutoffs],
    }
