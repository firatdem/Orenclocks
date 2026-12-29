"""One PostgreSQL snapshot for the active roster and its current assignments."""


def roster(conn, org):
    # Filter entries in the JOIN to retain workers who only have historical time.
    # A job archived mid-shift should still be visible until that shift closes.
    return conn.execute(
        """SELECT u.id AS worker_id, u.display_name AS worker_name,
                  u.role AS worker_role, e.id AS entry_id,
                  e.job_id, j.name AS job_name, e.phase_id, p.name AS phase_name, e.started_at
           FROM users u
           LEFT JOIN time_entries e ON e.org_id = u.org_id AND e.worker_id = u.id
                AND e.ended_at IS NULL AND e.voided_at IS NULL
           LEFT JOIN jobs j ON j.org_id = e.org_id AND j.id = e.job_id
           LEFT JOIN phases p ON p.org_id = e.org_id AND p.id = e.phase_id
           WHERE u.org_id = %s AND u.active
           ORDER BY e.id IS NULL, lower(u.display_name), u.id""",
        (org,),
    ).fetchall()


def cutoffs(conn, org):
    # A newly created job can have a cutoff before its first phase is assigned.
    return conn.execute(
        "SELECT id AS job_id, auto_close_time FROM jobs WHERE org_id=%s AND active ORDER BY id",
        (org,),
    ).fetchall()
