from psycopg.types.json import Jsonb


def claim(conn, identity, operation, fingerprint):
    claimed = conn.execute(
        """
        INSERT INTO action_receipts(org_id,actor_id,action_key,operation,fingerprint)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (org_id,actor_id,action_key) DO NOTHING RETURNING action_key
    """,
        (*identity, operation, fingerprint),
    ).fetchone()
    if claimed:
        return None
    # READ COMMITTED gives this separate statement a fresh snapshot after waiting.
    return conn.execute(
        """
        SELECT operation,fingerprint,status,response,expires_at <= clock_timestamp() AS expired
        FROM action_receipts WHERE org_id=%s AND actor_id=%s AND action_key=%s
    """,
        identity,
    ).fetchone()


def finish(conn, identity, result, status):
    conn.execute(
        """
        UPDATE action_receipts SET status=%s,response=%s
        WHERE org_id=%s AND actor_id=%s AND action_key=%s
    """,
        (status, Jsonb(result), *identity),
    )
