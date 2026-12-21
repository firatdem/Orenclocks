"""One PostgreSQL snapshot for the active roster and its current assignments."""


def roster(conn, actor):
    # Filter entries in the JOIN to retain workers who only have historical time.
    # A job archived mid-shift should still be visible until that shift closes.
    return conn.execute(
        """SELECT statement_timestamp() AS as_of, u.id AS worker_id, u.display_name AS worker_name,
                  u.role AS worker_role, viewer.role AS viewer_role, e.id AS entry_id,
                  e.job_id, j.name AS job_name, e.phase_id, p.name AS phase_name, e.started_at
           FROM users u
           JOIN users viewer ON viewer.org_id = u.org_id AND viewer.id = %s
           LEFT JOIN time_entries e ON e.org_id = u.org_id AND e.worker_id = u.id
                AND e.ended_at IS NULL AND e.voided_at IS NULL
           LEFT JOIN jobs j ON j.org_id = e.org_id AND j.id = e.job_id
           LEFT JOIN phases p ON p.org_id = e.org_id AND p.id = e.phase_id
           WHERE u.org_id = %s AND u.active AND viewer.active AND NOT viewer.must_change_password
                AND viewer.role IN ('admin', 'manager')
           ORDER BY e.id IS NULL, lower(u.display_name), u.id""",
        (actor["id"], actor["org_id"]),
    ).fetchall()
