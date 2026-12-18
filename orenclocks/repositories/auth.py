"""Session and sign-in queries. Principal and organization are always read together."""

_LIVE = """s.expires_at > clock_timestamp()
           AND s.last_seen_at > clock_timestamp() - interval '15 minutes'"""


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
        f"""
        SELECT u.id, u.org_id, u.username, u.display_name, u.role, u.must_change_password,
               o.name AS organization, o.timezone, r.generation::text AS generation
        FROM sessions s
        JOIN users u ON (u.org_id,u.id) = (s.org_id,s.user_id)
        JOIN organizations o ON o.id = u.org_id
        JOIN recovery_state r ON r.singleton
        WHERE s.token_hash = %s AND {_LIVE} AND u.active
    """
        + (" FOR UPDATE OF s" if lock_for else ""),
        (token_hash,),
    ).fetchone()


def touch(conn, actor, token_hash):
    return conn.execute(
        f"""UPDATE sessions s SET last_seen_at = clock_timestamp()
            WHERE s.token_hash = %s AND s.org_id = %s AND s.user_id = %s AND {_LIVE}""",
        (token_hash, actor["org_id"], actor["id"]),
    ).rowcount == 1


def prune_sessions(conn):
    conn.execute(f"DELETE FROM sessions s WHERE NOT ({_LIVE})")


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
    prune_sessions(conn)
    conn.execute("DELETE FROM sessions WHERE token_hash=%s", (old_hash,))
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


def current_hash(conn, actor):
    # The caller holds the user's row lock. Keep the hash out of session data.
    return conn.execute(
        "SELECT password_hash FROM users WHERE org_id=%s AND id=%s",
        (actor["org_id"], actor["id"]),
    ).fetchone()["password_hash"]


def replace_password(conn, actor, bucket, hashed):
    identity = (actor["org_id"], actor["id"])
    conn.execute(
        """UPDATE users SET password_hash=%s, must_change_password=false
           WHERE org_id=%s AND id=%s""",
        (hashed, *identity),
    )
    conn.execute("DELETE FROM sessions WHERE org_id=%s AND user_id=%s", identity)
    conn.execute("DELETE FROM login_attempts WHERE bucket=%s", (bucket,))
