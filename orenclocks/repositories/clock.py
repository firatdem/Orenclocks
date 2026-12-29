"""All personal-entry queries bind the authenticated organization and worker."""

ENTRY = """
    SELECT e.id,e.worker_id,e.job_id,e.phase_id,j.name AS job_name,p.name AS phase_name,
           e.started_at,e.ended_at,e.voided_at,e.replaces_id,e.auto_close_at,e.estimated_end
    FROM time_entries e
    JOIN jobs j ON (j.org_id,j.id)=(e.org_id,e.job_id)
    JOIN phases p ON (p.org_id,p.id)=(e.org_id,e.phase_id)
    WHERE e.org_id=%s AND e.worker_id=%s
"""


def instant(conn):
    return conn.execute("SELECT clock_timestamp() AS ts").fetchone()["ts"]


def current(conn, actor):
    return conn.execute(
        ENTRY + " AND e.ended_at IS NULL AND e.voided_at IS NULL",
        (actor["org_id"], actor["id"]),
    ).fetchone()


def history(conn, actor):
    return conn.execute(
        ENTRY + " ORDER BY e.started_at DESC, e.id DESC LIMIT 100", (actor["org_id"], actor["id"])
    )


def catalog(conn, actor):
    return conn.execute(
        """
        SELECT j.id,j.name,p.id AS phase_id,p.name AS phase_name
        FROM job_phases a JOIN jobs j ON (a.org_id,a.job_id)=(j.org_id,j.id)
        JOIN phases p ON (a.org_id,a.phase_id)=(p.org_id,p.id)
        WHERE a.org_id=%s AND j.active AND p.active AND a.active ORDER BY j.name,p.name
    """,
        (actor["org_id"],),
    )


def lock_pair(conn, actor, data):
    # Assignment editors lock the job first. A punch waiting for that lock
    # must not hold the link they are changing, even if the planner joins it first.
    job = conn.execute(
        "SELECT active, auto_close_time FROM jobs WHERE org_id=%s AND id=%s FOR SHARE",
        (actor["org_id"], data["job_id"]),
    ).fetchone()
    if job is None:
        return None
    return conn.execute(
        """
        SELECT %s AND a.active AND p.active AS enabled, %s::time AS auto_close_time
        FROM job_phases a
        JOIN phases p ON (a.org_id,a.phase_id)=(p.org_id,p.id)
        WHERE a.org_id=%s AND a.job_id=%s AND a.phase_id=%s FOR SHARE OF a,p
    """,
        (job["active"], job["auto_close_time"], actor["org_id"], data["job_id"], data["phase_id"]),
    ).fetchone()


def lock_zone(conn, org):
    # A settings change locks the organization before users. Avoid waiting in
    # reverse order and choose the zone before reading the clock.
    return conn.execute(
        "SELECT timezone FROM organizations WHERE id=%s FOR SHARE NOWAIT", (org,)
    ).fetchone()["timezone"]


def entry(conn, actor, entry_id):
    return conn.execute(ENTRY + " AND e.id=%s", (actor["org_id"], actor["id"], entry_id)).fetchone()


def close_entry(conn, actor, data, at):
    return conn.execute(
        """
        UPDATE time_entries SET ended_at=%s
        WHERE org_id=%s AND worker_id=%s AND id=%s AND ended_at IS NULL
          AND voided_at IS NULL AND started_at < %s RETURNING id
    """,
        (at, actor["org_id"], actor["id"], data["entry_id"], at),
    ).fetchone()


def open_entry(conn, actor, data, at, deadline):
    return conn.execute(
        """
        INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at,auto_close_at)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING id
    """,
        (actor["org_id"], actor["id"], data["job_id"], data["phase_id"], at, deadline),
    ).fetchone()
