"""Read the phase selection after acquiring the same job lock as single-link changes."""


def lock_phases(conn, org, job_id, requested):
    # Lock even archived phases with enabled links, so concurrent reactivation
    # cannot change the selection between the comparison and the write.
    return conn.execute(
        """SELECT p.id, p.active, a.active AS assigned
           FROM phases p
           LEFT JOIN job_phases a ON a.org_id = p.org_id AND a.phase_id = p.id AND a.job_id = %s
           WHERE p.org_id = %s AND (a.active OR p.id = ANY(%s::bigint[]))
           ORDER BY p.id FOR SHARE OF p""",
        (job_id, org, sorted(requested)),
    ).fetchall()
