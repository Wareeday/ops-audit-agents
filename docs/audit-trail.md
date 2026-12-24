# Reading and Verifying the Audit Trail

Every step of a run is appended to `audit_log` with a SHA-256 hash committing to
the previous row (`prev_hash` -> `hash`, starting from 64 zero characters for
the genesis row). The exact row schema is produced by `app/audit_log.py` and
served by `app/main.py`.

Both endpoints accept either the `operator` or `approver` role via `x-api-key`
and `x-user`.

## `GET /runs/{run_id}/audit`

Returns the ordered list of audit entries for one run (`ORDER BY id`).

Add `?actor=<name>` to see only the entries recorded for one actor, for example
`/runs/000000000000/audit?actor=alice`. The match is exact. A filtered list skips
rows, so its `prev_hash` values do not form a chain; use `GET /audit/verify`,
which always checks every row.

```bash
curl -s http://localhost:8080/runs/000000000000/audit \
  -H "x-api-key: ${OPERATOR_API_KEY:-dev-operator-key}" \
  -H "x-user: operator-example"
```

Synthetic redacted response (fields match `PgAuditStore.list` in `app/audit_log.py`
and the event sequence verified in `tests/test_api_pg.py`):

```json
[
  {
    "id": 1,
    "ts": "2026-01-01T00:00:00+00:00",
    "run_id": "000000000000",
    "event": "run_created",
    "actor": "operator-example",
    "payload": {
      "task": "<redacted task description>"
    },
    "prev_hash": "0000000000000000000000000000000000000000000000000000000000000000",
    "hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  },
  {
    "id": 2,
    "ts": "2026-01-01T00:00:01+00:00",
    "run_id": "000000000000",
    "event": "human_decision",
    "actor": "approver-example",
    "payload": {
      "approved": ["a1"],
      "rejected": [],
      "comment": "<redacted comment>",
      "final": {"a1": "approved"}
    },
    "prev_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "hash": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  },
  {
    "id": 3,
    "ts": "2026-01-01T00:00:02+00:00",
    "run_id": "000000000000",
    "event": "action_executed",
    "actor": "executor",
    "payload": {
      "action_id": "a1",
      "tool": "restart_service",
      "approved_by": "approver-example"
    },
    "prev_hash": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "hash": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  }
]
```

> Note: A full approved run in `tests/test_api_pg.py` records the sequence
> `run_created`, `triage`, `tool_call`, `plan_proposed`, `risk_assessed`,
> `human_decision`, `action_executed`, `final_report`. The example above is
> shortened to three entries with synthetic IDs, timestamps, actors, and hashes.

## `GET /audit/verify`

Recomputes the SHA-256 hash chain across all rows in `audit_log` via
`verify_entries` in `app/audit_log.py`.

```bash
curl -s http://localhost:8080/audit/verify \
  -H "x-api-key: ${OPERATOR_API_KEY:-dev-operator-key}" \
  -H "x-user: operator-example"
```

When intact:

```json
{
  "valid": true,
  "checked": 8
}
```

When a row's `prev_hash` or recomputed SHA-256 `hash` does not match:

```json
{
  "valid": false,
  "broken_at_id": 4,
  "checked": 3
}
```

## What verification covers (and what it does not)

- **Covered:** Detects modification, reordering, insertion, or deletion of any
  row's `ts`, `run_id`, `event`, `actor`, `payload`, `prev_hash`, or `hash`
  relative to the genesis sentinel (`"0" * 64`). At the database layer,
  PostgreSQL triggers in `sql/init.sql` also reject `UPDATE` and `DELETE` on
  `audit_log`.
- **Not covered:** Hash chaining alone does not prove external non-repudiation
  if an attacker can drop/rewrite the entire table and recompute every hash from
  genesis, nor does it verify the accuracy of the LLM's report text. For
  production use, ship chain heads to external immutable storage.
