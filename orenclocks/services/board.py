"""Current crew status, without credentials or past assignments."""

from orenclocks.db import connect
from orenclocks.errors import Problem
from orenclocks.repositories import board


def snapshot(actor):
    with connect() as conn:
        crew = board.roster(conn, actor)
    if not crew:
        # An authorized viewer is always part of the active roster.
        raise Problem(403, "forbidden", "Your access changed. Sign in again.")
    server_time = crew[0]["as_of"].isoformat()
    on_clock = 0
    for member in crew:
        del member["as_of"]
        if member["started_at"] is not None:
            member["started_at"] = member["started_at"].isoformat()
            on_clock += 1
    return {
        "server_time": server_time,
        "timezone": actor["timezone"],
        "on_clock": on_clock,
        "off_clock": len(crew) - on_clock,
        "crew": crew,
    }
