"""Organization administration, phase costing and immutable time corrections."""

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo, available_timezones

from orenclocks.db import audit, connect
from orenclocks.errors import Problem
from orenclocks.repositories import management as repo
from orenclocks.services import clock, local_times
from orenclocks.validation import password_hash, username


def text(value, field="name", limit=100):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or "\x00" in value:
        raise Problem(400, f"invalid_{field}", f"Provide a {field} of 1 to {limit} characters.")
    return value.strip()


def check_timezone(value):
    if not isinstance(value, str) or value not in available_timezones():
        raise Problem(400, "invalid_timezone", "Use an IANA time zone such as America/New_York.")


def check_active(value):
    if not isinstance(value, bool):
        raise Problem(400, "invalid_active", "Active must be true or false.")


def _found(row):
    if row is None:
        raise Problem(404, "not_found", "Record not found.")
    return row


def organization(actor):
    with connect() as conn:
        return _found(repo.organization(conn, actor["org_id"]))


def update_organization(conn, actor, changes):
    org = actor["org_id"]
    before = _found(repo.organization(conn, org, lock=True))
    after = {**before, **changes}
    repo.update_organization(conn, org, after)
    audit(conn, actor, "organization.update", "organization", org, before, after)
    return after, 200


def users(actor):
    with connect() as conn:
        return repo.users(conn, actor["org_id"])


def user_fields(data):
    changes = data.copy()
    if "display_name" in data:
        changes["display_name"] = text(data["display_name"])
    if "role" in data and data["role"] not in ("admin", "manager", "worker"):
        raise Problem(400, "invalid_role", "Choose admin, manager or worker.")
    if "active" in data:
        check_active(data["active"])
    if "username" in data:
        changes["username"] = username(data["username"])
    if "password" in data:
        changes["password_hash"] = password_hash(changes.pop("password"))
    return changes


def create_user(conn, actor, fields):
    row = repo.insert_user(conn, actor["org_id"], fields)
    if row is None:
        raise Problem(409, "username_taken", "This username is already in use.")
    audit(conn, actor, "user.create", "user", row["id"], after=row)
    return row, 201


def update_user(conn, actor, user_id, changes):
    org = actor["org_id"]
    if "role" in changes or "active" in changes:
        # Serialize administrator removals even when two different users are targeted.
        _found(repo.organization(conn, org, lock=True))
    before = _found(repo.lock_user(conn, org, user_id))
    updated = {**before, **changes}
    if not updated["active"] or updated["role"] != "admin":
        if actor["id"] == user_id:
            raise Problem(409, "self_lockout", "You cannot remove your own admin access.")
        if (
            before["role"] == "admin"
            and before["active"]
            and not repo.has_other_admin(conn, org, user_id)
        ):
            raise Problem(409, "last_admin", "Keep at least one active administrator.")
    if before["active"] and not updated["active"] and clock.current(conn, {"org_id": org, "id": user_id}):
        raise Problem(
            409,
            "open_shift",
            "This person is still clocked in. Clock them out in Crew or correct the open entry "
            "in Reports, then disable the account again.",
        )
    password_changed = "password_hash" in changes
    after = repo.update_user(conn, org, user_id, updated)
    if password_changed or any(before[k] != after[k] for k in ("role", "active")):
        repo.revoke_sessions(conn, org, user_id)
    audit(
        conn,
        actor,
        "user.update",
        "user",
        user_id,
        before,
        {**after, "password_changed": password_changed},
    )
    return after, 200


def catalog(actor, kind):
    with connect() as conn:
        return repo.catalog(conn, actor["org_id"], kind)


def create_item(conn, actor, kind, name):
    row = repo.insert_item(conn, actor["org_id"], kind, name)
    if row is None:
        raise Problem(409, "name_taken", "This name is already in use.")
    audit(conn, actor, f"{kind}.create", kind[:-1], row["id"], after=row)
    return row, 201


def update_item(conn, actor, kind, item_id, changes):
    org = actor["org_id"]
    before = _found(repo.lock_item(conn, org, kind, item_id))
    after = repo.update_item(conn, org, kind, item_id, {**before, **changes})
    if after is None:
        raise Problem(409, "name_taken", "This name is already in use.")
    audit(conn, actor, f"{kind}.update", kind[:-1], item_id, before, after)
    return after, 200


def job_phases(actor):
    with connect() as conn:
        return repo.job_phases(conn, actor["org_id"])


def set_job_phase(conn, actor, data):
    org, job, phase = actor["org_id"], data["job_id"], data["phase_id"]
    _found(repo.lock_pair(conn, org, job, phase))
    before = repo.job_phase(conn, org, job, phase)
    after = repo.upsert_job_phase(conn, org, job, phase, data["active"])
    audit(conn, actor, "job_phase.set", "job_phase", job, before, after)
    return after, 200


def period(start, end, timezone):
    """Map each local calendar boundary separately, including 23/25 hour days."""
    zone = ZoneInfo(timezone)
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first.isoformat() != start or last.isoformat() != end or first >= last:
            raise ValueError
        return tuple(datetime.combine(day, time.min, zone).astimezone(UTC) for day in (first, last))
    except (TypeError, ValueError, OverflowError) as exc:
        raise Problem(400, "invalid_period", "Use YYYY-MM-DD dates with start before end.") from exc


def report(actor, bounds):
    with connect() as conn:
        return repo.report(conn, actor["org_id"], bounds)


def _entry_json(row):
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


def _can_revise(actor, entry, worker_role):
    # Correcting or voiding an open entry also ends a live shift.
    return (
        entry["ended_at"] is not None
        or actor["role"] == "admin"
        or entry["worker_id"] == actor["id"]
        or worker_role == "worker"
    )


def entries(actor, bounds):
    with connect() as conn:
        rows = repo.entries(conn, actor["org_id"], bounds)
    zone = ZoneInfo(actor["timezone"])
    for row in rows:
        row["can_revise"] = _can_revise(actor, row, row.pop("worker_role"))
        row["local_times"] = {key: local_times.picker(row[key], zone) for key in local_times.ENDPOINTS}
    return [_entry_json(row) for row in rows]


def _resolve_times(conn, org, fields):
    # Only evaluate an unconfirmed action. A replay keeps its original result
    # even if an administrator has changed the organization zone since then.
    zone = None
    if "timezone" in fields:
        zone = _found(repo.organization(conn, org, lock=True))["timezone"]
    return local_times.resolve(fields, zone)


def _validate_interval(fields, now):
    if fields["ended_at"] is None or fields["ended_at"] <= fields["started_at"]:
        raise Problem(400, "invalid_interval", "The end time must be later than the start.")
    if fields["ended_at"] > now:
        raise Problem(409, "future_entry", "A completed entry cannot end in the future.")


def record_entry(conn, actor, fields, reason):
    """Record a missed complete shift. The manager remains the actor in the audit trail."""
    org = actor["org_id"]
    fields = _resolve_times(conn, org, fields)
    worker = _found(repo.lock_user(conn, org, fields["worker_id"]))
    if not worker["active"]:
        raise Problem(409, "inactive_worker", "Choose an active crew member.")
    _validate_interval(fields, clock.instant(conn))
    clock.authorize_pair(conn, actor, fields)
    entry = repo.insert_entry(conn, org, fields)
    audit(conn, actor, "entry.record", "time_entry", entry["id"], after=entry, reason=reason)
    return _entry_json(entry), 201


def _validate_replacement(conn, actor, original, updated, now):
    if original == updated:
        raise Problem(400, "unchanged_entry", "Change at least one field.")
    _validate_interval(updated, now)
    # Historical pairs remain valid for time-only corrections, even after archival.
    if any(original[k] != updated[k] for k in ("job_id", "phase_id")):
        clock.authorize_pair(conn, actor, updated)


def revise_entry(conn, actor, entry_id, reason, changes=None):
    """Void or atomically void-and-replace. The action savepoint covers both writes."""
    org = actor["org_id"]
    if changes is not None:
        changes = _resolve_times(conn, org, changes)
    original = _found(repo.lock_entry(conn, org, entry_id))
    if not _can_revise(actor, original, original.pop("worker_role")):
        raise Problem(403, "forbidden", "Only an administrator can end this person's shift.")
    if original["voided_at"] is not None:
        raise Problem(409, "already_voided", "This entry has already been voided or replaced.")
    now = clock.instant(conn)
    if changes is not None:
        updated = {**original, **changes}
        _validate_replacement(conn, actor, original, updated, now)
    repo.void_entry(conn, org, entry_id, now)
    if changes is None:
        after = {**original, "voided_at": now}
        audit(conn, actor, "entry.void", "time_entry", entry_id, original, after, reason)
        return _entry_json(after), 200
    replacement = repo.insert_entry(conn, org, updated, replaces_id=entry_id)
    audit(conn, actor, "entry.correct", "time_entry", entry_id, original, replacement, reason)
    return _entry_json(replacement), 201
