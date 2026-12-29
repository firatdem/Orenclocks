"""Use the same worker lock as a normal punch or a manual correction."""


def due(conn, now, limit):
    return conn.execute(
        """SELECT e.org_id, e.worker_id, e.id
           FROM time_entries e
           JOIN users u ON (u.org_id, u.id) = (e.org_id, e.worker_id)
           WHERE e.ended_at IS NULL AND e.voided_at IS NULL AND e.auto_close_at <= %s
           ORDER BY e.org_id, e.worker_id
           LIMIT %s FOR UPDATE OF u SKIP LOCKED""",
        (now, limit),
    ).fetchall()


def close(conn, org, worker, entry, now):
    # Recheck after the worker lock. A concurrent correction or clock-out wins.
    return conn.execute(
        """UPDATE time_entries SET ended_at = auto_close_at, estimated_end = true
           WHERE org_id = %s AND worker_id = %s AND id = %s
             AND ended_at IS NULL AND voided_at IS NULL AND auto_close_at <= %s
           RETURNING id, worker_id, job_id, phase_id, started_at, ended_at,
                     voided_at, replaces_id, auto_close_at, estimated_end""",
        (org, worker, entry, now),
    ).fetchone()


def next_check(conn):
    # Sleep until the nearest deadline, with a bounded wait for new punches.
    return conn.execute(
        """SELECT LEAST(60, EXTRACT(EPOCH FROM MIN(auto_close_at) - clock_timestamp())) AS seconds
           FROM time_entries
           WHERE ended_at IS NULL AND voided_at IS NULL AND auto_close_at IS NOT NULL"""
    ).fetchone()["seconds"]
