"""Organization administration, phase costing and immutable time corrections."""

import re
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
    # System tzdata can include host-local files and placeholders that have no
    # portable meaning on another server or in a browser.
    if (
        not isinstance(value, str)
        or value in {"localtime", "posixrules", "Factory"}
        or value.startswith(("posix/", "right/"))
        or value not in available_timezones()
    ):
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


def update_organization(conn, actor, data):
    # Require a precondition on new writes only. Older committed requests
    # can still replay a receipt without changing the organization again.
    changes = {}
    if "name" in data:
        changes["name"] = text(data["name"])
    if "timezone" in data:
        check_timezone(data["timezone"])
        changes["timezone"] = data["timezone"]
    if not changes:
        raise Problem(400, "empty_update", "Supply a name or time zone to change.")
    if "expected" not in data:
        raise Problem(400, "missing_expected_settings", "Refresh Settings before changing the organization.")
    expected = data["expected"]
    if (
        not isinstance(expected, dict)
        or expected.keys() != changes.keys()
        or any(not isinstance(value, str) or not value.strip() for value in expected.values())
    ):
        raise Problem(400, "invalid_expected_settings", "Include the original value for each changed field.")
    org = actor["org_id"]
    before = _found(repo.organization(conn, org, lock=True))
    if any(before[field] != original for field, original in expected.items()):
        raise Problem(409, "stale_settings", "Organization settings changed. Review the latest values in Settings.")
    after = {**before, **changes}
    repo.update_organization(conn, org, after)
    audit(conn, actor, "organization.update", "organization", org, before, after)
    return after, 200


def users(actor):
    with connect() as conn:
        if actor["role"] != "admin" or not repo.begin_review(conn, actor):
            raise Problem(403, "forbidden", "Your permissions changed. Sign in again.")
        return repo.users(conn, actor["org_id"])


def contact_email(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip(" ")
        if not value:
            return None
        local, _, domain = value.partition("@")
        if (
            len(value) <= 254
            and len(local) <= 64
            and not local.startswith(".")
            and not local.endswith(".")
            and ".." not in local
            and re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
            and all(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                for label in domain.split(".")
            )
        ):
            return value
    raise Problem(422, "invalid_email", "Enter one valid email address or leave it blank.")


def user_fields(data):
    changes = data.copy()
    if "email" in data:
        changes["email"] = contact_email(data["email"])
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
    audit(conn, actor, "user.create", "user", row["id"],
          after={**row, "email_changed": fields.get("email") is not None})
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
    after = before if changes.keys() == {"email"} else repo.update_user(conn, org, user_id, updated)
    email_changed = "email" in changes and repo.update_email(conn, org, user_id, changes["email"])
    if password_changed or any(before[k] != after[k] for k in ("role", "active")):
        repo.revoke_sessions(conn, org, user_id)
    audit(
        conn,
        actor,
        "user.update",
        "user",
        user_id,
        before,
        {**after, "password_changed": password_changed, "email_changed": email_changed},
    )
    return after, 200


def catalog(actor, kind):
    with connect() as conn:
        if actor["role"] != "admin" or not repo.begin_review(conn, actor):
            raise Problem(403, "forbidden", "Your permissions changed. Sign in again.")
        return [serialize_cutoff(row) for row in repo.catalog(conn, actor["org_id"], kind, details=True)]


_TEXT_LIMITS = {"jobs": {"job_number": 40, "site_address": 250}, "phases": {"code": 40}}
_CUTOFF_FIELDS = ("auto_close_time", "expected_auto_close_time")


def item_fields(kind, *, patch=False):
    fields = tuple(_TEXT_LIMITS[kind])
    if kind == "jobs":
        fields += ("review_after_8h", "auto_close_time")
        if patch:
            fields += ("expected_auto_close_time",)
    return fields


def item_metadata(kind, data, *, patch=False):
    if patch and ("auto_close_time" in data) != ("expected_auto_close_time" in data):
        raise Problem(400, "invalid_body", "Include both the original and the new cutoff.")
    fields = {}
    for field in item_fields(kind, patch=patch):
        if field not in data:
            continue
        value = data[field]
        if field in _CUTOFF_FIELDS:
            if value is not None and (
                not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value)
            ):
                raise Problem(400, "invalid_body", "Use HH:MM in 24-hour time or null for no cutoff.")
            fields[field] = time.fromisoformat(value) if value is not None else None
            continue
        if field == "review_after_8h":
            if not isinstance(value, bool):
                raise Problem(400, "invalid_body", "Job rules must be true or false.")
            fields[field] = value
            continue
        limit = _TEXT_LIMITS[kind][field]
        if value is not None:
            if not isinstance(value, str) or len(value.strip()) > limit or not value.isprintable():
                raise Problem(400, "invalid_body", f"Use a single line of up to {limit} characters for {field.replace('_', ' ')}.")
            value = value.strip() or None
        fields[field] = value
    return fields


def serialize_cutoff(row):
    if row.get("auto_close_time") is None:
        return row
    return {**row, "auto_close_time": row["auto_close_time"].isoformat(timespec="minutes")}


def _check_cutoff(before, changes):
    if "auto_close_time" in changes and before["auto_close_time"] != changes["expected_auto_close_time"]:
        raise Problem(409, "stale_settings", "The cutoff changed. Review the current time and try again.")


def set_cutoff(conn, actor, job_id, changes):
    org = actor["org_id"]
    before = _found(repo.lock_cutoff(conn, org, job_id))
    if not before["active"]:
        raise Problem(409, "inactive_pair", "Restore this job before changing its cutoff.")
    _check_cutoff(before, changes)
    after = serialize_cutoff(_found(repo.update_cutoff(conn, org, job_id, changes["auto_close_time"])))
    audit(conn, actor, "jobs.update", "job", job_id, serialize_cutoff(before), after)
    return {"job_id": job_id, "auto_close_time": after["auto_close_time"]}, 200


def _catalog_result(row, kind):
    if row is None:
        label = "job number" if kind == "jobs" else "phase code"
        raise Problem(409, "name_taken", f"This name or {label} is already in use. Check archived items too.")
    # Site details belong in the admin directory, not historical receipts.
    return serialize_cutoff({k: v for k, v in row.items() if k != "site_address" or v is None})


def create_item(conn, actor, kind, name, metadata=None):
    row = _catalog_result(repo.insert_item(conn, actor["org_id"], kind, name, metadata), kind)
    audit(conn, actor, f"{kind}.create", kind[:-1], row["id"], after=row)
    return row, 201


def update_item(conn, actor, kind, item_id, changes):
    org = actor["org_id"]
    before = _found(repo.lock_item(conn, org, kind, item_id))
    _check_cutoff(before, changes)
    result = repo.update_item(conn, org, kind, item_id, {**before, **changes})
    after = _catalog_result(result, kind)
    event = after.copy()
    if before.get("site_address") != result.get("site_address"):
        event["address_changed"] = True
    audit(conn, actor, f"{kind}.update", kind[:-1], item_id, _catalog_result(before, kind), event)
    return after, 200


def job_phases(actor):
    with connect() as conn:
        if actor["role"] != "admin" or not repo.begin_review(conn, actor):
            raise Problem(403, "forbidden", "Your permissions changed. Sign in again.")
        return repo.job_phases(conn, actor["org_id"])


def set_job_phase(conn, actor, data):
    org, job, phase = actor["org_id"], data["job_id"], data["phase_id"]
    pair = _found(repo.lock_pair(conn, org, job, phase))
    if not pair["available"]:
        raise Problem(409, "inactive_pair", "Restore the job and phase before changing this assignment.")
    before = repo.job_phase(conn, org, job, phase)
    after = repo.upsert_job_phase(conn, org, job, phase, data["active"])
    audit(conn, actor, "job_phase.set", "job_phase", job, before, after)
    return after, 200


REPORT_DAYS = 366
REPORT_PAGE = 50
REPORT_ROW_LIMIT = 10_000


def period(start, end, timezone, *, max_days=None):
    """Map each local calendar boundary separately, including 23/25 hour days."""
    zone = ZoneInfo(timezone)
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first.isoformat() != start or last.isoformat() != end or first >= last:
            raise ValueError
        if max_days is not None and (last - first).days > max_days:
            raise Problem(400, "invalid_period", f"Choose a report period of {max_days} days or less.")
        return tuple(datetime.combine(day, time.min, zone).astimezone(UTC) for day in (first, last))
    except (TypeError, ValueError, OverflowError) as exc:
        raise Problem(400, "invalid_period", "Use YYYY-MM-DD dates with start before end.") from exc


def _entry_json(row):
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in row.items()}


def _can_revise(actor, worker_role):
    return actor["role"] == "admin" or (actor["role"] == "manager" and worker_role == "worker")


def _report_context(conn, actor, start, end, worker_id, job_id, phase_id, *, roster=False):
    snapshot = repo.begin_review(conn, actor)
    if not snapshot or actor["role"] not in ("admin", "manager"):
        raise Problem(403, "forbidden", "Your permissions changed. Sign in again.")
    first, last = period(start, end, snapshot["timezone"], max_days=REPORT_DAYS)
    scope = {
        "start": first,
        "end": last,
        "worker_id": worker_id,
        "job_id": job_id,
        "phase_id": phase_id,
        "limit": REPORT_ROW_LIMIT + 1,
    }
    result = {
        "start": start,
        "end": end,
        "timezone": snapshot["timezone"],
        "as_of": snapshot["as_of"].isoformat(),
    }
    selected = None
    if roster or worker_id is not None:
        workers = repo.report_workers(conn, actor["org_id"], None if roster else worker_id)
        for worker in workers:
            worker["can_audit"] = _can_revise(actor, worker.pop("role"))
            if worker["worker_id"] == worker_id:
                selected = worker
        if worker_id is not None:
            _found(selected)
        if roster:
            result["workers"] = workers
    # Historical time remains reportable after a job, phase or assignment is disabled.
    # CSV and totals need only the selected IDs, not the full lists for the pickers.
    for kind, item_id in (("jobs", job_id), ("phases", phase_id)):
        if roster or item_id is not None:
            items = repo.catalog(conn, actor["org_id"], kind, item_id=None if roster else item_id)
            if item_id is not None:
                _found(next((item for item in items if item["id"] == item_id), None))
            if roster:
                result[kind] = items
    return result, scope, selected


def _bounded(rows):
    # Fetch one extra row to reject an oversized result before any CSV headers
    # or partial totals reach the browser.
    if len(rows) > REPORT_ROW_LIMIT:
        raise Problem(400, "report_too_large", "Too many rows. Narrow the dates or add a report filter.")
    return rows


def review(actor, start, end, worker_id=None, *, job_id=None, phase_id=None, include_entries=True, before=None):
    from orenclocks.services import overtime

    org = actor["org_id"]
    with connect() as conn:
        result, scope, worker = _report_context(
            conn, actor, start, end, worker_id, job_id, phase_id, roster=include_entries
        )
        cursor = None
        if before is not None:
            cursor = repo.entry_cursor(conn, org, scope, before)
            if cursor is None:
                raise Problem(400, "invalid_before", "The page no longer matches. Run the report again.")
        result["rows"] = _bounded(repo.report(conn, org, scope))
        result["summary"] = {**repo.report_summary(conn, org, scope), "worker": worker}
        if not include_entries:
            return result
        overtime.add_to_review(conn, actor, scope, result)
        page = {**scope, "limit": REPORT_PAGE + 1}
        entries = repo.entries(conn, org, page, cursor=cursor)
    result["next_before"] = entries[REPORT_PAGE - 1]["id"] if len(entries) > REPORT_PAGE else None
    entries = entries[:REPORT_PAGE]
    zone = ZoneInfo(result["timezone"])
    for row in entries:
        row["can_revise"] = _can_revise(actor, row.pop("worker_role"))
        row["local_times"] = {key: local_times.picker(row[key], zone) for key in local_times.ENDPOINTS}
    result["entries"] = [_entry_json(row) for row in entries]
    return result


def attendance(actor, start, end, worker_id=None, *, job_id=None, phase_id=None):
    with connect() as conn:
        result, scope, _ = _report_context(conn, actor, start, end, worker_id, job_id, phase_id)
        result["rows"] = _bounded(repo.attendance(conn, actor["org_id"], scope, result["timezone"]))
    return result


def completed_entries(actor, start, end, worker_id=None, *, job_id=None, phase_id=None):
    if worker_id is None and job_id is None:
        raise Problem(400, "invalid_worker_id", "Choose a worker or job to download entries.")
    with connect() as conn:
        result, scope, _ = _report_context(conn, actor, start, end, worker_id, job_id, phase_id)
        result["entries"] = _bounded(repo.entries(conn, actor["org_id"], scope, completed_only=True))
    return result


def _review_target(conn, actor, *, worker_id=None, entry_id=None):
    if worker_id is not None:
        target = _found(repo.lock_user(conn, actor["org_id"], worker_id))
        role = target["role"]
    else:
        target = _found(repo.lock_entry(conn, actor["org_id"], entry_id))
        role = target.pop("worker_role")
    if not _can_revise(actor, role):
        raise Problem(403, "forbidden", "Only an administrator can adjust this person's time.")
    return target


def authorize_review(conn, actor, operation, payload):
    """Recheck authority before replay, even if the entry has since been voided."""
    if operation == "entry.record":
        _review_target(conn, actor, worker_id=payload["worker_id"])
    else:
        _review_target(conn, actor, entry_id=payload["id"])


def _entry_zone(conn, org, fields):
    # Acquire the organization lock before the worker, as in account changes.
    if fields and "timezone" in fields:
        return _found(repo.organization(conn, org, lock=True))["timezone"]
    return None


def _validate_interval(fields, now):
    if fields["ended_at"] is None or fields["ended_at"] <= fields["started_at"]:
        raise Problem(400, "invalid_interval", "The end time must be later than the start.")
    if fields["ended_at"] > now:
        raise Problem(409, "future_entry", "A completed entry cannot end in the future.")


def record_entry(conn, actor, fields, reason):
    """Record a missed complete shift. The manager remains the actor in the audit trail."""
    org = actor["org_id"]
    zone = _entry_zone(conn, org, fields)
    worker = _review_target(conn, actor, worker_id=fields["worker_id"])
    fields = local_times.resolve(fields, zone)
    if not worker["active"]:
        raise Problem(409, "inactive_worker", "Choose an active crew member.")
    _validate_interval(fields, clock.instant(conn))
    clock.authorize_pair(conn, actor, fields)
    entry = repo.insert_entry(conn, org, fields)
    audit(conn, actor, "entry.record", "time_entry", entry["id"], after=entry, reason=reason)
    return _entry_json(entry), 201


def _validate_replacement(conn, actor, original, updated, now):
    if original == updated and not original.get("estimated_end"):
        raise Problem(400, "unchanged_entry", "Change at least one field.")
    _validate_interval(updated, now)
    # Historical pairs remain valid for time-only corrections, even after archival.
    if any(original[k] != updated[k] for k in ("job_id", "phase_id")):
        clock.authorize_pair(conn, actor, updated)


def expected_end(data):
    # Only new actions require the precondition. Existing receipts created
    # before it was introduced can still replay the original request.
    if "expected_ended_at" not in data:
        raise Problem(400, "missing_expected_end", "Refresh Reports before editing this entry.")
    value = data["expected_ended_at"]
    if value is None:
        return None
    try:
        expected = datetime.fromisoformat(value)
        if expected.tzinfo is None:
            raise ValueError
        return expected.astimezone(UTC)
    except (TypeError, ValueError, OverflowError) as exc:
        raise Problem(400, "invalid_expected_end", "Use the original end returned by Reports.") from exc


def revise_entry(conn, actor, entry_id, reason, expected_ended_at, changes=None):
    """Void or atomically void-and-replace. The action savepoint covers both writes."""
    org = actor["org_id"]
    zone = _entry_zone(conn, org, changes)
    original = _review_target(conn, actor, entry_id=entry_id)
    if original["voided_at"] is not None:
        raise Problem(409, "already_voided", "This entry has already been voided or replaced.")
    # A clock-out or phase switch sets the end without changing the entry ID.
    if original["ended_at"] != expected_ended_at:
        raise Problem(409, "stale_entry", "This shift changed. Review its latest end time before editing.")
    now = clock.instant(conn)
    if changes is not None:
        if original.get("estimated_end") and "ended_at" not in changes:
            raise Problem(400, "invalid_body", "Confirm or correct the estimated end time before saving.")
        changes = local_times.resolve(changes, zone)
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
