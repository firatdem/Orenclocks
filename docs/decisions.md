# Engineering decisions

Each decision records the failure it addresses, the alternative, its cost and a test or release check. All paths refer to this source tree.

## 1. Installation boundary

Shared tenancy would spread hosting costs over several teams, but a single authorization error could cross customer boundaries. Use one organization per database and installation. A generated singleton column enforces that limit. Every business query also uses the organization from the active session. The owner runs separate stacks for separate organizations. Revisit only if an operator needs to manage many installations.

[Schema](../migrations/001_initial.sql) · [Session lookup](../orenclocks/repositories/auth.py) · [Isolation and singleton tests](../tests/test_clock.py)

## 2. Deployment and routing

A managed-only service would require provider accounts. A stateless Flask app plus PostgreSQL supports a private Compose installation and an optional managed service. Keep the HTML shell, assets, JSON endpoints and health checks on one origin. Preserve Host through the edge and select the outside scheme explicitly. Trusting a fixed count of forwarded headers would couple security to one proxy topology.

This requires root-path hosting and separate TLS configuration. Revisit when an operator needs a subpath, rewritten public host or multiple trusted proxies. Test secure cookie flags, origin rejection, session revocation, direct navigation, wrong methods and unknown routes. A live provider test still requires its own authorization.

[Application](../orenclocks/__init__.py) · [Production image](../Dockerfile) · [Compose](../compose.yaml) · [Routing tests](../tests/test_routing.py)

## 3. Local accounts and authority

Long-lived role claims can survive permission changes. Use random opaque cookies with hashed database tokens, active-account checks, CSRF protection and server-side revocation. For a mutation, lock the actor first, then re-read and lock the session before claiming a key. This prevents a queued action from replaying after a concurrent revocation.

Each request needs a database lookup. Concurrent writes for one actor queue. Review connection pooling or an identity provider if authentication load or account provisioning becomes a burden.

[Authentication](../orenclocks/services/auth.py) · [Session queries](../orenclocks/repositories/auth.py) · [Revocation race test](../tests/test_routing.py) · [Demotion test](../tests/test_management.py)

## 4. Phase-level time and stale actions

A daily job total hides how the work was divided. Store a continuous interval per assignment. An explicit switch closes and opens at the same database instant. Selecting whichever shift is open during clock-out could close a later shift from a stale tab. Require the expected entry ID and condition the update on organization, worker, open state and validity.

The browser must refresh status and carry the ID. A partial unique index protects open shifts. A second exclusion constraint prevents overlapping historical edits and requires `btree_gist`. Review only if the team intentionally splits simultaneous time across activities.

[Clock rules](../orenclocks/services/clock.py) · [Conditional update](../orenclocks/repositories/clock.py) · [Three-plus-five, stale tab and concurrency tests](../tests/test_clock.py)

## 5. Durable business rejections

Retrying an earlier conflict after conditions change can create unintended paid time. Persist successful responses and definitive 409 business conflicts. Bind an actor-scoped UUID to an operation and keyed fingerprint. Use a savepoint for business changes so a known conflict can roll back a failed insert and still commit the rejection. Invalid input and permission failures do not reserve the key. Unexpected failures abort everything.

A new action after a conflict needs a new key. Full responses expire after 90 days. Keep tombstones indefinitely, which requires capacity monitoring and the original signing key during recovery. Review retention with operators as usage grows. Recovery from a backup cannot restore keys committed after the backup point. Reconcile those actions before allowing manual retries.

[Action service](../orenclocks/services/actions.py) · [Receipt queries](../orenclocks/repositories/receipts.py) · [Retry UI](../orenclocks/static/app.js) · [Duplicate, expiry, lost-response and commit tests](../tests/test_clock.py)

## 6. Corrections and audit integrity

An in-place edit would erase what the worker recorded. Void the previous row, link a replacement, and require an explanation and audit event in the same transaction. An entirely missed interval has its own audited manager operation. A time-only correction may keep a historical assignment. A reassignment must be valid now. Terminal password recovery uses the affected user as the audit target with no signed-in actor.

This grows history and requires explicit exclusion of voids. The trigger prevents ordinary modification of audit rows. An operator with ownership rights can alter the database. Consider independent retention or a separate migration role if stronger tamper resistance becomes necessary.

[Correction rules](../orenclocks/services/management.py) · [Operator attribution](../migrations/002_operator_audit.sql) · [Correction tests](../tests/test_management.py) · [Audit failure test](../tests/test_clock.py)

## 7. Reporting boundaries

Splitting time by overlap is useful for daily allocation. Costing uses the full duration of a completed, valid entry in the period where it started. Convert both local date boundaries separately, then compare UTC instants. Group by stable job and phase IDs and sum elapsed durations before rounding. CSV uses the same query.

Overnight work stays in the starting period. A time zone change can move prior work between reports. Revisit with a separate, explicitly labeled overlap report if daily allocation becomes a requirement. Review the period size if the unpaginated crew list becomes large.

[Report service](../orenclocks/services/management.py) · [Report SQL](../orenclocks/repositories/management.py) · [Export](../orenclocks/http/exports.py) · [Boundary tests](../tests/test_management.py)

## 8. Installation and recovery

Automatic schema upgrades during web startup risk races and make rollbacks harder. The operator runs ordered, checksummed SQL explicitly behind a migration lock. Direct SQL keeps this small schema easy to inspect and avoids an ORM migration dependency. The trade-off is manual migration authoring and forward recovery. An incompatible rollback uses an isolated restore.

A generated project name prevents accidental reuse of a volume. Operator secrets and dumps live outside version control. Startup is more involved than a single container. Review the migration runner when an upgrade needs long-running backfills or nontransactional DDL.

[Database runner](../orenclocks/db.py) · [Operator commands](../ops/clock.py) · [Wrapper tests](../ops/test_operator.py) · [Recovery drill](verification.md)
