"""Read append-only events and their subjects in the caller's review snapshot."""

# Only an actual entry in this organization establishes the subject of a punch.
# Actor and subject can differ, and operator recovery events have no actor.
_EVENTS = """
    SELECT a.id, a.action, a.occurred_at, a.entity_type, a.entity_id, a.reason,
           a.actor_id, actor.display_name AS actor_name,
           e.worker_id, worker.display_name AS worker_name, a.before_data, a.after_data
    FROM audit_events a
    LEFT JOIN users actor ON actor.org_id = a.org_id AND actor.id = a.actor_id
    LEFT JOIN time_entries e ON a.entity_type = 'time_entry'
      AND e.org_id = a.org_id AND e.id::text = a.entity_id
    LEFT JOIN users worker ON worker.org_id = e.org_id AND worker.id = e.worker_id
"""


def page(conn, org, bounds, kind, worker_id, workers_only, before, limit):
    # Resolve the cursor inside the same permission and date filters. The event
    # identity breaks ties when two actions have the same timestamp.
    return conn.execute(
        "WITH visible AS NOT MATERIALIZED ("
        + _EVENTS
        + """
            WHERE a.org_id = %(org)s
              AND a.occurred_at >= %(start)s AND a.occurred_at < %(end)s
              AND (%(kind)s = 'all' OR (a.entity_type = 'time_entry') = (%(kind)s = 'time'))
              AND (%(worker)s::bigint IS NULL OR e.worker_id = %(worker)s)
              AND (NOT %(workers_only)s OR worker.role = 'worker')
        )
        SELECT * FROM visible
        WHERE %(before)s::bigint IS NULL OR (occurred_at, id) <
            (SELECT occurred_at, id FROM visible WHERE id = %(before)s)
        ORDER BY occurred_at DESC, id DESC LIMIT %(limit)s""",
        {
            "org": org,
            "start": bounds[0],
            "end": bounds[1],
            "kind": kind,
            "worker": worker_id,
            "workers_only": workers_only,
            "before": before,
            "limit": limit,
        },
    ).fetchall()


def entry_subject(conn, org, entry_id):
    return conn.execute(
        """SELECT e.worker_id, u.role
           FROM time_entries e JOIN users u ON u.org_id = e.org_id AND u.id = e.worker_id
           WHERE e.org_id = %s AND e.id = %s""",
        (org, entry_id),
    ).fetchone()


def history(conn, org, worker_id, entry_id):
    # A correction is stored against the superseded ID. Walk both directions
    # from any version. UNION discards revisits, even in a malformed cycle.
    return conn.execute(
        """WITH RECURSIVE chain AS (
               SELECT id, replaces_id FROM time_entries
               WHERE org_id = %(org)s AND worker_id = %(worker)s AND id = %(entry)s
               UNION
               SELECT e.id, e.replaces_id FROM chain c JOIN time_entries e
                 ON e.id = c.replaces_id OR e.replaces_id = c.id
               WHERE e.org_id = %(org)s AND e.worker_id = %(worker)s
           )"""
        + _EVENTS
        + """
           JOIN chain c ON a.entity_id = c.id::text
             OR (a.action = 'overtime.approve' AND a.after_data->'entry_ids' @> jsonb_build_array(c.id))
           WHERE a.org_id = %(org)s AND a.entity_type = 'time_entry' AND e.worker_id = %(worker)s
           ORDER BY a.occurred_at, a.id""",
        {"org": org, "worker": worker_id, "entry": entry_id},
    ).fetchall()


def pair_names(conn, org, pairs):
    """Resolve only pairs on this page, including archived jobs and phases."""
    if not pairs:
        return {}
    jobs, phases = zip(*pairs, strict=True)
    rows = conn.execute(
        """SELECT j.id AS job_id, p.id AS phase_id, j.name AS job_name, p.name AS phase_name
           FROM unnest(%s::bigint[], %s::bigint[]) AS pair(job_id, phase_id)
           JOIN jobs j ON j.org_id = %s AND j.id = pair.job_id
           JOIN phases p ON p.org_id = j.org_id AND p.id = pair.phase_id""",
        (list(jobs), list(phases), org),
    )
    return {(row["job_id"], row["phase_id"]): row for row in rows}
