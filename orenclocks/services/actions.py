"""One transaction owns the action, audit work and immutable HTTP result."""

import hmac
import json
from functools import partial

from psycopg.errors import ExclusionViolation, UniqueViolation

from orenclocks.db import connect
from orenclocks.errors import Problem
from orenclocks.repositories import receipts
from orenclocks.services import management, overtime
from orenclocks.services.auth import identify, keyed_digest
from orenclocks.services.board import authorize_punch


def _replay(saved, operation, fingerprint):
    if saved["operation"] == "cancelled":
        raise Problem(409, "cancelled_key", "This request was cancelled before it was recorded.")
    if saved["expired"] or saved["response"] is None:
        raise Problem(410, "expired_key", "This action has expired. Check your current status.")
    if saved["operation"] != operation or not hmac.compare_digest(saved["fingerprint"], fingerprint):
        raise Problem(409, "key_mismatch", "This key belongs to a different request.")
    return saved["response"], saved["status"]


def reconcile(actor, token_hash, key):
    """Resolve uncertainty without executing a business request or disclosing its body.

    This is a terminal decision. Claiming the key in the same order as perform()
    closes the race between a read-only status check and a delayed original.
    A cancellation can never be used as a receipt for a different operation.
    """
    with connect() as conn:
        current = identify(conn, token_hash, lock_for=actor)
        if any(current[k] != actor[k] for k in ("org_id", "id", "role")):
            raise Problem(403, "forbidden", "Your permissions changed. Sign in again.")
        identity = (current["org_id"], current["id"], key)
        saved = receipts.claim(conn, identity, "cancelled", keyed_digest("cancel", str(key)))
        if saved is None:
            receipts.finish(conn, identity, {"error": "cancelled_key"}, 409)
            return "cancelled"
        if saved["operation"] == "cancelled":
            return "cancelled"
        if saved["expired"] or saved["response"] is None:
            return "expired"
        # Only the signed-in actor can resolve their own key. Never return a
        # target, receipt, error detail or resource after a permission change.
        return "applied" if saved["status"] in (200, 201) else "rejected"


def _apply(conn, change):
    try:
        # The outer transaction already owns the key. A failed switch, correction,
        # or constraint violation rolls back *all* business writes to this savepoint.
        with conn.transaction():
            return change(conn)
    except Problem as exc:
        if exc.status != 409:
            raise
        return exc.body, 409
    except (UniqueViolation, ExclusionViolation) as exc:
        errors = {
            "one_open_shift": ("already_clocked_in", "You already have an open shift."),
            "time_entries_no_overlap": ("overlap", "This time overlaps another entry."),
        }
        if exc.diag.constraint_name not in errors:
            raise
        return Problem(409, *errors[exc.diag.constraint_name]).body, 409


def perform(actor, token_hash, key, operation, payload, change, *, generation, crew_member_id=None):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    fingerprint = keyed_digest("action", canonical)
    identity = (actor["org_id"], actor["id"], key)
    with connect() as conn:
        # Order requests for this worker and re-check permission before any replay.
        target = payload["worker_id"] if operation == "overtime.approve" else crew_member_id
        current = identify(conn, token_hash, lock_for=actor, lock_with=target)
        if any(current[k] != actor[k] for k in ("org_id", "id", "role")):
            raise Problem(403, "forbidden", "Your permissions changed. Sign in again.")
        if crew_member_id is not None:
            member = authorize_punch(conn, current, crew_member_id)
            change = partial(change, member=member)
        saved = receipts.claim(conn, identity, operation, fingerprint)
        if saved is None:
            # A known receipt is safe to replay across recovery. An unknown key
            # could refer to a discarded shift whose numeric ID has been reused.
            # Abort the claim itself, leaving no receipt for an untrusted target.
            if generation != current["generation"]:
                raise Problem(
                    409,
                    "generation_changed",
                    "This request predates the current installation or is missing its recovery "
                    "identifier. Check the records with an administrator before continuing.",
                )
            result, status = _apply(conn, change)
            receipts.finish(conn, identity, result, status)
        else:
            if operation in ("entry.record", "entry.correct", "entry.void"):
                management.authorize_review(conn, current, operation, payload)
            elif operation == "overtime.approve":
                overtime.authorize(conn, current, payload)
            result, status = _replay(saved, operation, fingerprint)
    # Never send a success or a definitive rejection until COMMIT succeeds.
    return result, status, saved is not None
