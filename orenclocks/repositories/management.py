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
        """SELECT id, username, display_name, role, active
             FROM users WHERE org_id = %s ORDER BY username""",
        (org,),
    ).fetchall()


def insert_user(conn, org, fields):
    return conn.execute(
        """INSERT INTO users (org_id, username, display_name, role, password_hash, must_change_password)
           VALUES (%(org_id)s, %(username)s, %(display_name)s, %(role)s, %(password_hash)s, true)
           ON CONFLICT (org_id, username) DO NOTHING
           RETURNING id, username, display_name, role, active""",
        {**fields, "org_id": org},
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


def revoke_sessions(conn, org, user_id):
    conn.execute("DELETE FROM sessions WHERE org_id = %s AND user_id = %s", (org, user_id))


def _catalog_query(template, kind):
    if kind not in ("jobs", "phases"):
        raise ValueError("Expected jobs or phases")
    return sql.SQL(template).format(sql.Identifier(kind))


def catalog(conn, org, kind):
    return conn.execute(
        _catalog_query("SELECT id, name, active FROM {} WHERE org_id = %s ORDER BY name", kind),
        (org,),
    ).fetchall()


def insert_item(conn, org, kind, name):
    return conn.execute(
        _catalog_query(
            """INSERT INTO {} (org_id, name) VALUES (%s, %s)
               ON CONFLICT (org_id, name) DO NOTHING RETURNING id, name, active""",
            kind,
        ),
        (org, name),
    ).fetchone()


def lock_item(conn, org, kind, item_id):
    return conn.execute(
        _catalog_query("SELECT id, name, active FROM {} WHERE org_id = %s AND id = %s FOR UPDATE", kind),
        (org, item_id),
    ).fetchone()


def update_item(conn, org, kind, item_id, fields):
    try:
        return conn.execute(
            _catalog_query(
                """UPDATE {} SET name = %s, active = %s WHERE org_id = %s AND id = %s
                   RETURNING id, name, active""",
                kind,
            ),
            (fields["name"], fields["active"], org, item_id),
        ).fetchone()
    except UniqueViolation as exc:
        if exc.diag.constraint_name != f"{kind}_org_id_name_key":
            raise
        # The caller rejects the action and rolls back its savepoint.
        return None


def job_phases(conn, org):
    return conn.execute(
        """SELECT job_id, phase_id, active FROM job_phases
           WHERE org_id = %s ORDER BY job_id, phase_id""",
        (org,),
    ).fetchall()


def lock_pair(conn, org, job_id, phase_id):
    # Lock the job to serialize even two first-time assignments of the same pair.
    return conn.execute(
        """SELECT j.id FROM jobs j JOIN phases p ON p.org_id = j.org_id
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


# A worker selection narrows every query before grouping, counting or exporting.
_REPORT_SCOPE = """
    WHERE e.org_id = %(org)s AND e.voided_at IS NULL
      AND e.started_at >= %(start)s AND e.started_at < %(end)s
      AND (%(worker_id)s::bigint IS NULL OR e.worker_id = %(worker_id)s)
"""


def report_summary(conn, org, scope):
    # Sum elapsed seconds before rounding. A worker can appear in multiple groups.
    return conn.execute(
        """SELECT COUNT(e.ended_at) AS entry_count,
                  COUNT(DISTINCT e.worker_id) FILTER (WHERE e.ended_at IS NOT NULL) AS distinct_workers,
                  COUNT(*) FILTER (WHERE e.ended_at IS NULL) AS open_count,
                  ROUND(COALESCE(SUM(EXTRACT(EPOCH FROM e.ended_at - e.started_at)), 0) / 3600, 4)
                      ::double precision AS total_hours
           FROM time_entries e"""
        + _REPORT_SCOPE,
        {**scope, "org": org},
    ).fetchone()


def report(conn, org, scope):
    return conn.execute(
        """SELECT e.job_id, e.phase_id, j.name AS job_name, p.name AS phase_name,
                  COUNT(*) AS entry_count, COUNT(DISTINCT e.worker_id) AS distinct_workers,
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
    return conn.execute(
        """SELECT e.id, e.worker_id, u.display_name AS worker_name, u.role AS worker_role,
                  e.job_id, j.name AS job_name, e.phase_id, p.name AS phase_name,
                  e.started_at, e.ended_at, e.replaces_id,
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
        """SELECT id, worker_id, job_id, phase_id, started_at, ended_at, voided_at, replaces_id
           FROM time_entries WHERE org_id = %s AND id = %s FOR UPDATE""",
        (org, entry_id),
    ).fetchone()
    if entry:
        entry["worker_role"] = worker["role"]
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
