"""Resolve manual clock readings in the organization's zone, including DST transitions."""

import re
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from orenclocks.errors import Problem

ENDPOINTS = {"started_at": "started_fold", "ended_at": "ended_fold"}


def instants_for_minute(minute, zone):
    # Attaching tzinfo alone accepts skipped minutes. Round-trip both possible
    # readings through UTC to distinguish gaps, ordinary times and repeats.
    valid = []
    for fold in (0, 1):
        instant = minute.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        local = instant.astimezone(zone)
        if local.replace(tzinfo=None) == minute and local.fold == fold:
            valid.append(instant)
    return valid


def _choices(instants, zone):
    choices = []
    for instant in instants:
        local = instant.astimezone(zone)
        order = "Second" if local.fold else "First"
        offset = local.strftime("%z")
        label = f"{order} occurrence · {local.tzname()} (UTC{offset[:3]}:{offset[3:]})"
        choices.append({"fold": local.fold, "label": label})
    return choices


def picker(instant, zone):
    if instant is None:
        return None
    local = instant.astimezone(zone)
    minute = local.replace(tzinfo=None, second=0, microsecond=0)
    result = {"local": minute.isoformat(timespec="minutes")}
    # Avoid the more expensive round trips on ordinary dates.
    if local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset():
        result.update(fold=local.fold, choices=_choices(instants_for_minute(minute, zone), zone))
    return result


def _absolute(value):
    # Preserve explicit-offset API clients and pending actions from older versions.
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(UTC)
    except (TypeError, ValueError, OverflowError) as exc:
        raise Problem(400, "invalid_time", "Supply an ISO timestamp with a UTC offset.") from exc


def _parse(value, zone, field):
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", value):
            raise ValueError
        instants = instants_for_minute(datetime.fromisoformat(value), zone)
    except (TypeError, ValueError, OverflowError) as exc:
        raise Problem(400, "invalid_time", "Select a valid local date and time.") from exc
    if not instants:
        which = "start" if field == "started_at" else "end"
        raise Problem(
            400,
            "nonexistent_time",
            f"The clocks skip this {which} time in {zone.key}. Choose another time.",
        )
    return instants


def resolve(fields, timezone):
    """Return only the changed columns. Never interpret the client's zone as an override."""
    changes = fields.copy()
    zone = None
    if "timezone" in changes:
        expected = changes.pop("timezone")
        if not isinstance(expected, str) or not expected or not ENDPOINTS.keys() & changes.keys():
            raise Problem(
                400,
                "invalid_timezone",
                "Supply the organization time zone with local times.",
            )
        if expected != timezone:
            raise Problem(
                409,
                "timezone_changed",
                "The organization time zone changed. Review the times again.",
            )
        zone = ZoneInfo(timezone)

    choices = {}
    for field, fold_key in ENDPOINTS.items():
        if fold_key in fields and (zone is None or field not in fields):
            raise Problem(400, "invalid_fold", "An occurrence requires its local date and time.")
        if field not in fields:
            continue
        if zone is None:
            changes[field] = _absolute(fields[field])
            continue
        instants = _parse(fields[field], zone, field)
        if len(instants) == 2 and fold_key not in fields:
            choices[field] = _choices(instants, zone)
            continue
        fold = changes.pop(fold_key, 0)
        if type(fold) is not int or fold not in (0, 1) or (fold_key in fields and len(instants) != 2):
            raise Problem(400, "invalid_fold", "Choose an occurrence only for a repeated time.")
        changes[field] = instants[fold]
    if choices:
        raise Problem(
            400,
            "ambiguous_time",
            "The clock repeats this hour. Choose which time you mean.",
            choices=choices,
        )
    return changes
