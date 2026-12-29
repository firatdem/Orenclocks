"""Automatic ends are estimates. Never claim that a person punched out."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from orenclocks.db import audit, connect
from orenclocks.repositories import auto_close as repo
from orenclocks.repositories.clock import instant
from orenclocks.services.local_times import instants_for_minute


def deadline(at, timezone, cutoff):
    """Resolve the next occurrence, even during a skipped or repeated local hour."""
    if cutoff is None:
        return None
    zone = ZoneInfo(timezone)
    today = at.astimezone(zone).date()
    for day in (today, today + timedelta(days=1)):
        minute = datetime.combine(day, cutoff)
        # A skipped cutoff moves to the first valid minute after the gap.
        # In a repeated hour choose the first occurrence still in the future.
        while not (choices := instants_for_minute(minute, zone)):
            minute += timedelta(minutes=1)
        for candidate in choices:
            if candidate > at:
                return candidate
    raise ValueError("Could not resolve a future clock-out.")


def close(conn, org, worker, entry, now):
    after = repo.close(conn, org, worker, entry, now)
    if after is None:
        return False
    audit(
        conn, {"org_id": org, "id": None}, "system.auto_close", "time_entry", entry,
        before={**after, "ended_at": None, "estimated_end": False}, after=after,
        reason="Automatic clock-out. The end time is an estimate.",
    )
    return True


def process_due():
    """One bounded transaction. An interrupted or failed batch is safe to retry."""
    with connect() as conn:
        now = instant(conn)
        rows = repo.due(conn, now, 50)
        for row in rows:
            close(conn, row["org_id"], row["worker_id"], row["id"], now)
        # Other workers may have a lock. Avoid a busy loop while they finish.
        return max(1, float(repo.next_check(conn)))
