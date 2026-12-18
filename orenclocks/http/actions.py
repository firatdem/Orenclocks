"""HTTP boundary for authenticated mutations."""

from uuid import UUID

from flask import g, jsonify, request

from orenclocks.errors import Problem
from orenclocks.observability import classify_error
from orenclocks.services.actions import perform


def execute(actor, operation, payload, change, *, crew_member_id=None):
    try:
        key = UUID(request.headers.get("Idempotency-Key", ""))
        if key.version != 4:
            raise ValueError
    except ValueError:
        raise Problem(400, "invalid_key", "Send a UUID v4 Idempotency-Key.") from None
    result, status, replayed = perform(
        actor, g.token_hash, key, operation, payload, change,
        generation=request.headers.get("X-Orenclocks-Generation"),
        crew_member_id=crew_member_id,
    )
    if status >= 400:
        classify_error(result.get("error") if isinstance(result, dict) else None)
    response = jsonify(result)
    response.status_code = status
    response.headers["Idempotency-Replayed"] = "true" if replayed else "false"
    return response
