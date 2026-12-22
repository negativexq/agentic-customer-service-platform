# Idempotency Incident Runbook

## Symptoms

- Duplicate-operation or receipt consistency alert.
- A write outcome is reported as unknown.
- `unknown_write_outcome_oldest_age_seconds` is above the alert threshold.

## Investigation

1. Stop replay attempts for the affected operation category.
2. Open **Unknown outcomes** in the console, or use the API: list the open outcomes with `GET /operator/unknown-outcomes` (oldest first) and take
   ownership with `POST /operator/unknown-outcomes/{id}/claim`. Claiming an outcome another
   operator owns takes it over.
3. Before ruling out a commit, wait until the earlier attempt can no longer commit. A missing
   receipt proves nothing while that transaction may still be open.
   - `statement_timeout` (`DATABASE_QUERY_TIMEOUT_SECONDS`, default 10 s) bounds every
     statement. It includes time spent waiting for a lock, so no separate `lock_timeout` is
     needed.
   - It does not bound a transaction that sits idle between statements. The reconcile endpoint
     therefore waits for the timeout plus a 20 s margin, and then also checks
     `pg_stat_activity` for transactions that started before that point. A long unrelated
     transaction by any client also holds it back; find it there if the refusal persists.
     The check needs a database role that can see the application's sessions (the application's
     own role can).
4. Query the tenant-scoped receipt using the server-owned actor, tenant,
   operation, and idempotency key.
5. Compare the bounded request fingerprint and result identity with the business rows; do not expose
   raw arguments or customer content in the incident record.
6. Check transaction commit errors and checkpoint state.

## Recovery

Record the proven result with **Record result** in the console, or with `POST /operator/unknown-outcomes/{id}/reconcile` and
`{"result": "committed"}` or `{"result": "not_committed"}`. This only records the result; it
never runs the write. The endpoint answers 409 when the receipt disagrees, when the earlier
attempt may still commit, or when another operator owns the outcome. Once recorded, the outcome
leaves the list and the metrics. If the write was not committed, the customer can ask again,
which creates a new action with its own confirmation.

An attempt with no recorded outcome at all, for example after a crash, appears in the same list
once the waiting period has passed.

Treat an unknown write outcome as non-replayable until reconciliation proves
the result. If a receipt exists, return the recorded result; if it does not,
route to the approved reconciliation path. Never fix the incident by disabling
idempotency or confirmation.
