"""One approval covers the completed entries for a worker, job and local start day."""

from orenclocks.repositories.management import _JOB_DAY_SCOPE, _PHASE_FILTER


def lock_rules(conn, org, job_id):
    # Approval authorization already locked the worker. A concurrent correction
    # may hold the organization while waiting for that worker. Retry instead of
    # waiting in the opposite order.
    zone = conn.execute(
        "SELECT timezone FROM organizations WHERE id=%s FOR SHARE NOWAIT", (org,)
    ).fetchone()
    job = conn.execute(
        "SELECT review_after_8h FROM jobs WHERE org_id=%s AND id=%s FOR SHARE", (org, job_id)
    ).fetchone()
    return zone["timezone"] if zone and job and job["review_after_8h"] else None


def days(conn, org, scope, timezone, *, max_ids, max_total):
    # Apply the phase selection only after grouping. Cap both the size of a
    # single signed-off snapshot and the number of IDs returned in one report.
    return conn.execute(
        """WITH daily AS (
               SELECT e.org_id, e.worker_id, e.job_id,
                      (e.started_at AT TIME ZONE %(timezone)s)::date AS day,
                      CASE WHEN COUNT(e.ended_at) <= %(max_ids)s THEN
                          ARRAY_AGG(e.id ORDER BY e.id) FILTER (WHERE e.ended_at IS NOT NULL)
                      END AS entry_ids,
                      SUM(EXTRACT(EPOCH FROM e.ended_at - e.started_at)) AS seconds,
                      COUNT(*) FILTER (WHERE e.ended_at IS NULL) AS open_count,
                      COUNT(*) FILTER (WHERE e.estimated_end) AS estimated_count
               FROM time_entries e
               JOIN jobs j ON j.org_id=e.org_id AND j.id=e.job_id AND j.review_after_8h"""
        + _JOB_DAY_SCOPE
        + """GROUP BY e.org_id, e.worker_id, e.job_id, day
             HAVING SUM(e.ended_at - e.started_at) > interval '8 hours' AND BOOL_OR("""
        + _PHASE_FILTER
        + """)
               ORDER BY day DESC, e.worker_id, e.job_id LIMIT %(limit)s
           ), bounded AS (
               SELECT daily.*, SUM(cardinality(entry_ids)) OVER (
                   ORDER BY day DESC, worker_id, job_id
               ) AS id_count FROM daily
           )
           SELECT d.worker_id, u.display_name AS worker_name, u.role AS worker_role,
                  d.job_id, j.name AS job_name, d.day,
                  CASE WHEN d.id_count <= %(max_total)s THEN d.entry_ids END AS entry_ids,
                  ROUND(d.seconds / 3600, 4)::double precision AS total_hours,
                  ROUND(d.seconds / 3600 - 8, 4)::double precision AS overtime_hours,
                  d.open_count, d.estimated_count, a.approved_by,
                  reviewer.display_name AS approved_by_name, a.approved_at
           FROM bounded d
           JOIN users u ON u.org_id=d.org_id AND u.id=d.worker_id
           JOIN jobs j ON j.org_id=d.org_id AND j.id=d.job_id
           LEFT JOIN overtime_approvals a ON a.org_id=d.org_id AND a.worker_id=d.worker_id
               AND a.job_id=d.job_id AND a.work_day=d.day AND a.timezone=%(timezone)s
               AND a.entry_ids=d.entry_ids
           LEFT JOIN users reviewer ON reviewer.org_id=a.org_id AND reviewer.id=a.approved_by
           ORDER BY d.day DESC, d.worker_id, d.job_id""",
        {**scope, "org": org, "timezone": timezone, "max_ids": max_ids, "max_total": max_total},
    ).fetchall()


def approve(conn, actor, payload):
    # The last worked entry can have a lower ID than an earlier, backfilled shift.
    return conn.execute(
        """WITH saved AS (
               INSERT INTO overtime_approvals
                   (org_id, worker_id, job_id, work_day, timezone, entry_ids, approved_by)
               VALUES (%(org)s, %(worker_id)s, %(job_id)s, %(day)s, %(timezone)s, %(entry_ids)s, %(actor)s)
               ON CONFLICT DO NOTHING RETURNING *
           )
           SELECT s.approved_at, e.id, e.phase_id
           FROM saved s JOIN time_entries e ON e.org_id=s.org_id AND e.worker_id=s.worker_id
               AND e.job_id=s.job_id AND e.id=ANY(s.entry_ids)
           ORDER BY e.started_at DESC, e.id DESC LIMIT 1""",
        {**payload, "org": actor["org_id"], "actor": actor["id"]},
    ).fetchone()
