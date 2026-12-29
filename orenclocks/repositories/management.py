"""Organization-scoped PostgreSQL queries. Callers own the transaction."""

from psycopg import sql
from psycopg.errors import UniqueViolation


def organization(conn, org, *, lock=False):
    return conn.execute(
        "SELECT id, name, timezone FROM organizations WHERE id = %s"
        + (" FOR NO KEY UPDATE" if lock else ""),
        (org,),
    ).fetchone()


def update_organization(conn, org, fields):
    conn.execute(
        "UPDATE organizations SET name = %s, timezone = %s WHERE id = %s",
        (fields["name"], fields["timezone"], org),
    )


def users(conn, org):
    return conn.execute(
        """SELECT u.id, u.username, u.display_name, u.email, u.role, u.active, u.must_change_password,
                  EXISTS (SELECT FROM time_entries e
                          WHERE e.org_id = u.org_id AND e.worker_id = u.id
                            AND e.ended_at IS NULL AND e.voided_at IS NULL) AS open_shift,
                  EXISTS (SELECT FROM time_entries e
                          WHERE e.org_id = u.org_id AND e.worker_id = u.id) AS has_entries
             FROM users u WHERE u.org_id = %s ORDER BY u.username""",
        (org,),
    ).fetchall()


def insert_user(conn, org, fields):
    return conn.execute(
        """INSERT INTO users (org_id, username, display_name, email, role, password_hash, must_change_password)
           VALUES (%(org_id)s, %(username)s, %(display_name)s, %(email)s, %(role)s, %(password_hash)s, true)
           ON CONFLICT (org_id, username) DO NOTHING
           RETURNING id, username, display_name, role, active""",
        {"email": None, **fields, "org_id": org},
    ).fetchone()


def lock_user(conn, org, user_id):
    return conn.execute(
        """SELECT id, username, display_name, role, active FROM users
           WHERE org_id = %s AND id = %s FOR UPDATE""",
        (org, user_id),
    ).fetchone()


def has_other_admin(conn, org, user_id):
    return (
        conn.execute(
            """SELECT id FROM users WHERE org_id = %s AND id <> %s
           AND active AND role = 'admin' LIMIT 1""",
            (org, user_id),
        ).fetchone()
        is not None
    )


def update_user(conn, org, user_id, fields):
    return conn.execute(
        """UPDATE users SET display_name = %(display_name)s, role = %(role)s,
                  active = %(active)s, password_hash = COALESCE(%(password_hash)s, password_hash),
                  must_change_password = must_change_password OR (%(password_hash)s::text IS NOT NULL)
            WHERE org_id = %(org_id)s AND id = %(id)s
            RETURNING id, username, display_name, role, active""",
        {"password_hash": None, **fields, "org_id": org, "id": user_id},
    ).fetchone()


def update_email(conn, org, user_id, email):
    # The caller holds the user lock. Only a changed flag leaves this query,
    # keeping contact details out of shared user snapshots and receipt bodies.
    return conn.execute(
        """UPDATE users SET email = %s
           WHERE org_id = %s AND id = %s AND email IS DISTINCT FROM %s""",
        (email, org, user_id, email),
    ).rowcount == 1


def revoke_sessions(conn, org, user_id):
    conn.execute("DELETE FROM sessions WHERE org_id = %s AND user_id = %s", (org, user_id))


# Directory columns and defaults for new records, including copies and imports.
_DETAILS = {
    "jobs": {"job_number": None, "site_address": None, "review_after_8h": False, "auto_close_time": None},
    "phases": {"code": None},
}


def _catalog_query(template, kind, *, details=True):
    # The table and columns always come from the fixed catalog, never a request.
    columns = _DETAILS[kind]
    extra = sql.SQL(", ").join(map(sql.Identifier, columns)) if details else None
    return sql.SQL(template).format(
        table=sql.Identifier(kind),
        details=sql.SQL(", {}").format(extra) if details else sql.SQL(""),
        values=sql.SQL(", %s" * len(columns)),
        assignments=sql.SQL("").join(sql.SQL(", {} = %s").format(sql.Identifier(c)) for c in columns),
    )


def catalog(conn, org, kind, *, item_id=None, details=False):
    return conn.execute(
        _catalog_query(
            """SELECT id, name, active{details} FROM {table}
               WHERE org_id = %s AND (%s::bigint IS NULL OR id = %s) ORDER BY name""",
            kind, details=details,
        ),
        (org, item_id, item_id),
    ).fetchall()


def insert_item(conn, org, kind, name, metadata=None):
    values = [(metadata or {}).get(field, default) for field, default in _DETAILS[kind].items()]
    return conn.execute(
        _catalog_query(
            """INSERT INTO {table} (org_id, name{details}) VALUES (%s, %s{values})
               ON CONFLICT DO NOTHING RETURNING id, name, active{details}""",
            kind,
        ),
        (org, name, *values),
    ).fetchone()


def lock_item(conn, org, kind, item_id):
    return conn.execute(
        _catalog_query(
            "SELECT id, name, active{details} FROM {table} WHERE org_id = %s AND id = %s FOR UPDATE", kind
        ),
        (org, item_id),
    ).fetchone()


def update_item(conn, org, kind, item_id, fields):
    values = [fields[column] for column in _DETAILS[kind]]
    try:
        return conn.execute(
            _catalog_query(
                """UPDATE {table} SET name = %s, active = %s{assignments} WHERE org_id = %s AND id = %s
                   RETURNING id, name, active{details}""",
                kind,
            ),
            (fields["name"], fields["active"], *values, org, item_id),
        ).fetchone()
    except UniqueViolation as exc:
        if exc.diag.constraint_name not in (f"{kind}_org_id_name_key", "jobs_number_per_org", "phases_code_per_org"):
            raise
        # The caller rejects the action and rolls back its savepoint.
        return None


def lock_cutoff(conn, org, job_id):
    # Lock the same job as admin edits, without reading its private site details.
    return conn.execute(
        "SELECT id, name, active, auto_close_time FROM jobs WHERE org_id=%s AND id=%s FOR UPDATE",
        (org, job_id),
    ).fetchone()


def update_cutoff(conn, org, job_id, cutoff):
    return conn.execute(
        """UPDATE jobs SET auto_close_time=%s WHERE org_id=%s AND id=%s AND active
           RETURNING id, name, active, auto_close_time""",
        (cutoff, org, job_id),
    ).fetchone()


def job_phases(conn, org):
    return conn.execute(
        """SELECT job_id, phase_id, active FROM job_phases
           WHERE org_id = %s ORDER BY job_id, phase_id""",
        (org,),
    ).fetchall()


def lock_pair(conn, org, job_id, phase_id):
    # Lock the job to serialize even two first-time assignments of the same pair.
    return conn.execute(
        """SELECT j.id, j.active AND p.active AS available FROM jobs j JOIN phases p ON p.org_id = j.org_id
           WHERE j.org_id = %s AND j.id = %s AND p.id = %s
           FOR NO KEY UPDATE OF j FOR SHARE OF p""",
        (org, job_id, phase_id),
    ).fetchone()


def job_phase(conn, org, job_id, phase_id):
    return conn.execute(
        """SELECT job_id, phase_id, active FROM job_phases
           WHERE org_id = %s AND job_id = %s AND phase_id = %s""",
        (org, job_id, phase_id),
    ).fetchone()


def upsert_job_phase(conn, org, job_id, phase_id, active):
    return conn.execute(
        """INSERT INTO job_phases (org_id, job_id, phase_id, active)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (org_id, job_id, phase_id) DO UPDATE SET active = EXCLUDED.active
           RETURNING job_id, phase_id, active""",
        (org, job_id, phase_id, active),
    ).fetchone()


def begin_review(conn, actor):
    # All reads below, including the organization zone, see the same committed
    # state even if another session closes or corrects an entry between them.
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    return conn.execute(
        """SELECT statement_timestamp() AS as_of, o.timezone
           FROM organizations o JOIN users u ON u.org_id = o.id
           WHERE o.id = %s AND u.id = %s AND u.active AND NOT u.must_change_password AND u.role = %s""",
        (actor["org_id"], actor["id"], actor["role"]),
    ).fetchone()


def report_workers(conn, org, worker_id=None):
    return conn.execute(
        """SELECT u.id AS worker_id, u.display_name AS worker_name, u.active, u.role
           FROM users u
           WHERE u.org_id = %s AND (%s::bigint IS NULL OR u.id = %s)
             AND (u.active OR EXISTS (
                  SELECT FROM time_entries e WHERE e.org_id = u.org_id AND e.worker_id = u.id
             ))
           ORDER BY u.display_name, u.id""",
        (org, worker_id, worker_id),
    ).fetchall()


# Attendance must allocate hours across the job's phases before filtering by phase.
_JOB_DAY_SCOPE = """
    WHERE e.org_id = %(org)s AND e.voided_at IS NULL
      AND e.started_at >= %(start)s AND e.started_at < %(end)s
      AND (%(worker_id)s::bigint IS NULL OR e.worker_id = %(worker_id)s)
      AND (%(job_id)s::bigint IS NULL OR e.job_id = %(job_id)s)
"""
_PHASE_FILTER = "(%(phase_id)s::bigint IS NULL OR e.phase_id = %(phase_id)s)"
_REPORT_SCOPE = _JOB_DAY_SCOPE + " AND " + _PHASE_FILTER + "\n"


def _report_fields(row):
    # Keep the original response for ordinary rows. Zero hours on an enabled
    # job is meaningful, so only omit the split when no matched job uses it.
    for field in ("estimated_count", "estimated_end"):
        if field in row and not row[field]:
            del row[field]
    if "review_hours" in row and row["review_hours"] is None:
        del row["review_hours"], row["standard_hours"], row["approved_hours"]
    return row


def report_summary(conn, org, scope):
    # Sum elapsed seconds before rounding. A worker can appear in multiple groups.
    summary = conn.execute(
        """SELECT COUNT(e.ended_at) AS entry_count,
                  COUNT(DISTINCT e.worker_id) FILTER (WHERE e.ended_at IS NOT NULL) AS distinct_workers,
                  COUNT(*) FILTER (WHERE e.ended_at IS NULL) AS open_count,
                  COUNT(e.ended_at) FILTER (WHERE e.estimated_end) AS estimated_count,
                  ROUND(COALESCE(SUM(EXTRACT(EPOCH FROM e.ended_at - e.started_at)), 0) / 3600, 4)
                      ::double precision AS total_hours
           FROM time_entries e"""
        + _REPORT_SCOPE,
        {**scope, "org": org},
    ).fetchone()
    return _report_fields(summary)


def report(conn, org, scope):
    rows = conn.execute(
        """SELECT e.job_id, e.phase_id, j.name AS job_name, p.name AS phase_name,
                  COUNT(*) AS entry_count, COUNT(DISTINCT e.worker_id) AS distinct_workers,
                  COUNT(*) FILTER (WHERE e.estimated_end) AS estimated_count,
                  ROUND(SUM(EXTRACT(EPOCH FROM e.ended_at - e.started_at)) / 3600, 4)
                      ::double precision AS total_hours
           FROM time_entries e
           JOIN jobs j ON j.org_id = e.org_id AND j.id = e.job_id
           JOIN phases p ON p.org_id = e.org_id AND p.id = e.phase_id"""
        + _REPORT_SCOPE
        + """AND e.ended_at IS NOT NULL
           GROUP BY e.job_id, e.phase_id, j.name, p.name
           ORDER BY j.name, p.name LIMIT %(limit)s""",
        {**scope, "org": org},
    ).fetchall()
    return [_report_fields(row) for row in rows]


def attendance(conn, org, scope, timezone):
    # Each entry contributes at most its own duration to the running excess
    # over eight hours. Breaks and open entries use none of the allowance.
    # Subtract approvals from rounded excess so the displayed split adds up.
    rows = conn.execute(
        """WITH shifts AS (
               SELECT e.org_id, e.worker_id, e.job_id, e.phase_id, e.id,
                      (e.started_at AT TIME ZONE %(timezone)s)::date AS day,
                      e.started_at, e.ended_at, e.estimated_end, j.review_after_8h,
                      COALESCE(EXTRACT(EPOCH FROM e.ended_at - e.started_at), 0) AS seconds
               FROM time_entries e JOIN jobs j ON j.org_id = e.org_id AND j.id = e.job_id"""
        + _JOB_DAY_SCOPE
        + """), allocated AS (
               SELECT shifts.*,
                      CASE WHEN review_after_8h THEN
                          LEAST(seconds, GREATEST(0, SUM(seconds) OVER (
                              PARTITION BY org_id, worker_id, job_id, day
                              ORDER BY started_at, id ROWS UNBOUNDED PRECEDING
                          ) - 8 * 3600))
                      ELSE 0 END AS excess_seconds
               FROM shifts
           ), daily AS (
               SELECT e.org_id, e.worker_id, e.day, MIN(started_at) AS first_in,
                      CASE WHEN BOOL_AND(ended_at IS NOT NULL) THEN MAX(ended_at) END AS last_out,
                      COUNT(*) AS entry_count, COUNT(*) FILTER (WHERE ended_at IS NULL) AS open_count,
                      COUNT(ended_at) FILTER (WHERE estimated_end) AS estimated_count,
                      ROUND(SUM(seconds) / 3600, 4) AS total_hours,
                      CASE WHEN BOOL_OR(review_after_8h)
                           THEN ROUND(SUM(excess_seconds) / 3600, 4) END AS excess_hours,
                      ROUND(SUM(CASE WHEN a.org_id IS NOT NULL THEN excess_seconds ELSE 0 END)
                            / 3600, 4) AS approved_hours
               FROM allocated e
               LEFT JOIN overtime_approvals a ON a.org_id = e.org_id
                    AND a.worker_id = e.worker_id AND a.job_id = e.job_id
                    AND a.work_day = e.day AND a.timezone = %(timezone)s
               WHERE """
        + _PHASE_FILTER
        + """
               GROUP BY e.org_id, e.worker_id, e.day
           )
           SELECT d.day, d.worker_id, u.display_name AS worker_name, d.first_in, d.last_out,
                  d.entry_count, d.open_count, d.estimated_count, d.total_hours::double precision,
                  (d.total_hours - d.excess_hours)::double precision AS standard_hours,
                  (d.excess_hours - d.approved_hours)::double precision AS review_hours,
                  d.approved_hours::double precision
           FROM daily d JOIN users u ON u.org_id = d.org_id AND u.id = d.worker_id
           ORDER BY d.day DESC, u.display_name, d.worker_id LIMIT %(limit)s""",
        {**scope, "org": org, "timezone": timezone},
    ).fetchall()
    return [_report_fields(row) for row in rows]


def entry_cursor(conn, org, scope, before):
    # Resolve the anchor in the same snapshot and visibility scope as the page.
    return conn.execute(
        "SELECT e.started_at, e.id FROM time_entries e" + _REPORT_SCOPE + "AND e.id = %(before)s",
        {**scope, "org": org, "before": before},
    ).fetchone()


def entries(conn, org, scope, *, cursor=None, completed_only=False):
    boundary = ""
    params = {**scope, "org": org}
    if cursor is not None:
        # Different workers can have identical start times, even down to the microsecond.
        boundary = " AND (e.started_at, e.id) < (%(cursor_time)s, %(cursor_id)s)"
        params.update(cursor_time=cursor["started_at"], cursor_id=cursor["id"])
    rows = conn.execute(
        """SELECT e.id, e.worker_id, u.display_name AS worker_name, u.role AS worker_role,
                  e.job_id, j.name AS job_name, e.phase_id, p.name AS phase_name,
                  e.started_at, e.ended_at, e.replaces_id, e.estimated_end,
                  ROUND(EXTRACT(EPOCH FROM e.ended_at - e.started_at) / 3600, 4)
                      ::double precision AS elapsed_hours
           FROM time_entries e
           JOIN users u ON u.org_id = e.org_id AND u.id = e.worker_id
           JOIN jobs j ON j.org_id = e.org_id AND j.id = e.job_id
           JOIN phases p ON p.org_id = e.org_id AND p.id = e.phase_id"""
        + _REPORT_SCOPE
        + boundary
        + (" AND e.ended_at IS NOT NULL" if completed_only else "")
        + " ORDER BY e.started_at DESC, e.id DESC LIMIT %(limit)s",
        params,
    ).fetchall()
    return [_report_fields(row) for row in rows]


def lock_entry(conn, org, entry_id):
    # Serialize with punches on the same worker. Re-read the entry after obtaining the lock.
    worker = conn.execute(
        """SELECT u.id, u.role FROM users u JOIN time_entries e
             ON u.id = e.worker_id AND u.org_id = e.org_id
           WHERE e.org_id = %s AND e.id = %s FOR UPDATE OF u""",
        (org, entry_id),
    ).fetchone()
    if worker is None:
        return None
    entry = conn.execute(
        """SELECT id, worker_id, job_id, phase_id, started_at, ended_at, voided_at, replaces_id, estimated_end
           FROM time_entries WHERE org_id = %s AND id = %s FOR UPDATE""",
        (org, entry_id),
    ).fetchone()
    if entry:
        entry["worker_role"] = worker["role"]
        if not entry["estimated_end"]:
            del entry["estimated_end"]
    return entry


def void_entry(conn, org, entry_id, now):
    conn.execute(
        "UPDATE time_entries SET voided_at = %s WHERE org_id = %s AND id = %s AND voided_at IS NULL",
        (now, org, entry_id),
    )


def insert_entry(conn, org, fields, *, replaces_id=None):
    return conn.execute(
        """INSERT INTO time_entries
                  (org_id, worker_id, job_id, phase_id, started_at, ended_at, replaces_id)
           VALUES (%(org_id)s, %(worker_id)s, %(job_id)s, %(phase_id)s,
                   %(started_at)s, %(ended_at)s, %(replaces_id)s)
           RETURNING id, worker_id, job_id, phase_id, started_at, ended_at, voided_at, replaces_id""",
        {**fields, "org_id": org, "replaces_id": replaces_id},
    ).fetchone()
