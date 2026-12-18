"""Create and assign a phase together, or attach an existing active phase."""

from orenclocks.db import audit, connect
from orenclocks.errors import Problem
from orenclocks.repositories import management as catalog
from orenclocks.repositories import phases


def options(actor):
    with connect() as conn:
        choices = phases.options(conn, actor)
    if choices is None:
        raise Problem(403, "forbidden", "Your access changed. Sign in again.")
    return choices


def _active(conn, org, kind, item_id):
    item = catalog.lock_item(conn, org, kind, item_id)
    if item is None:
        raise Problem(404, "not_found", "Record not found.")
    if not item["active"]:
        raise Problem(409, "inactive_pair", "This job or phase is no longer available.")


def add(conn, actor, job_id, phase_id, name):
    org = actor["org_id"]
    # The admin assignment path locks the same job, even for a first-time link.
    _active(conn, org, "jobs", job_id)
    if phase_id is None:
        phase = catalog.insert_item(conn, org, "phases", name)
        if phase is None:
            raise Problem(
                409,
                "name_taken",
                "That phase exists. Choose it from the list or ask an admin to enable it.",
            )
        phase_id = phase["id"]
        audit(conn, actor, "phases.create", "phase", phase_id, after=phase)
    else:
        _active(conn, org, "phases", phase_id)

    before = catalog.job_phase(conn, org, job_id, phase_id)
    if before and before["active"]:
        raise Problem(409, "already_assigned", "This job already allows that phase.")
    after = catalog.upsert_job_phase(conn, org, job_id, phase_id, True)
    audit(conn, actor, "job_phase.set", "job_phase", job_id, before, after)
    return after, 201
