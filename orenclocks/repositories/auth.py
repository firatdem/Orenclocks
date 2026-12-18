"""Session and sign-in queries. Principal and organization are always read together."""


def actor(conn, token_hash, lock_for=None, lock_with=None):
    if lock_for:
        # Keep the same user -> session order used by password resets. The next
        # statement then sees session revocations committed while we waited.
        # Two administrators may target one another. Lock both in stable ID order.
        conn.execute(
            "SELECT id FROM users WHERE org_id=%s AND id IN (%s,%s) ORDER BY id FOR UPDATE",
            (lock_for["org_id"], lock_for["id"], lock_with),
        )
    return conn.execute(
        """
        SELECT u.id, u.org_id, u.username, u.display_name, u.role,
               o.name AS organization, o.timezone, r.generation::text AS generation
        FROM sessions s
        JOIN users u ON (u.org_id,u.id) = (s.org_id,s.user_id)
        JOIN organizations o ON o.id = u.org_id
        JOIN recovery_state r ON r.singleton
        WHERE s.token_hash = %s AND s.expires_at > clock_timestamp() AND u.active
    """
        + (" FOR UPDATE OF s" if lock_for else ""),
        (token_hash,),
    ).fetchone()


def attempt_count(conn, bucket):
    conn.execute("DELETE FROM login_attempts WHERE expires_at <= clock_timestamp()")
    return conn.execute(
        """
        INSERT INTO login_attempts(bucket,expires_at)
        VALUES (%s,clock_timestamp() + interval '15 minutes')
        ON CONFLICT (bucket) DO UPDATE SET failures = login_attempts.failures
        RETURNING failures
    """,
        (bucket,),
    ).fetchone()["failures"]


def active_user(conn, name):
    # A unique singleton constraint enforces one organization per installation.
    return conn.execute(
        """
        SELECT u.id, u.org_id, u.password_hash FROM users u
        JOIN organizations o ON o.id = u.org_id
        WHERE u.username = %s AND u.active FOR SHARE OF u
    """,
        (name,),
    ).fetchone()


def failed(conn, bucket):
    conn.execute("UPDATE login_attempts SET failures=failures+1 WHERE bucket=%s", (bucket,))


def issue(conn, user, bucket, old_hash, new_hash):
    conn.execute("DELETE FROM login_attempts WHERE bucket=%s", (bucket,))
    conn.execute(
        "DELETE FROM sessions WHERE expires_at <= clock_timestamp() OR token_hash=%s", (old_hash,)
    )
    conn.execute(
        """
        INSERT INTO sessions(token_hash,org_id,user_id,expires_at)
        VALUES (%s,%s,%s,clock_timestamp() + interval '14 days')
    """,
        (new_hash, user["org_id"], user["id"]),
    )


def revoke(conn, actor, token_hash):
    conn.execute(
        "DELETE FROM sessions WHERE token_hash=%s AND org_id=%s AND user_id=%s",
        (token_hash, actor["org_id"], actor["id"]),
    )
