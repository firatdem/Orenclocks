"""Active choices for assigning phases, including jobs with no assignments yet."""


def options(conn, actor):
    # Use a single snapshot so every displayed link has two visible endpoints.
    return conn.execute(
        """WITH active_jobs AS (
               SELECT id, name FROM jobs WHERE org_id = %(org_id)s AND active
           ), active_phases AS (
               SELECT id, name FROM phases WHERE org_id = %(org_id)s AND active
           )
           SELECT ARRAY(SELECT to_jsonb(j) FROM active_jobs j ORDER BY j.name) AS jobs,
                  ARRAY(SELECT to_jsonb(p) FROM active_phases p ORDER BY p.name) AS phases,
                  ARRAY(SELECT jsonb_build_object('job_id', a.job_id, 'phase_id', a.phase_id)
                        FROM job_phases a
                        JOIN active_jobs j ON j.id = a.job_id
                        JOIN active_phases p ON p.id = a.phase_id
                        WHERE a.org_id = %(org_id)s AND a.active
                        ORDER BY a.job_id, a.phase_id) AS job_phases
           FROM users
           WHERE org_id = %(org_id)s AND id = %(id)s AND active
             AND NOT must_change_password AND role IN ('admin','manager')""",
        actor,
    ).fetchone()
