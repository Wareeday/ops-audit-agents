"""Tamper-evident audit trail: every row's hash commits to the previous row's hash.

PgAuditStore is used in production (PostgreSQL, append-only trigger in sql/init.sql).
MemoryAuditStore is used in tests.
"""
import asyncio
import hashlib
import json
from datetime import datetime, timezone
from typing import Any

GENESIS = "0" * 64


def _hash(prev: str, ts: str, run_id: str, event: str, actor: str, payload: dict) -> str:
    body = json.dumps(
        [prev, ts, run_id, event, actor, payload], sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(body.encode()).hexdigest()


def _norm(payload: dict) -> dict:
    """Round-trip through JSON so what we hash == what JSONB returns."""
    return json.loads(json.dumps(payload, default=str))


def verify_entries(entries: list[dict]) -> dict[str, Any]:
    prev = GENESIS
    for idx, e in enumerate(entries):
        expected = _hash(prev, e["ts"], e["run_id"], e["event"], e["actor"], e["payload"])
        if e["prev_hash"] != prev or e["hash"] != expected:
            return {"valid": False, "broken_at_id": e["id"], "checked": idx}
        prev = e["hash"]
    return {"valid": True, "checked": len(entries)}


class MemoryAuditStore:
    def __init__(self):
        self.rows: list[dict] = []
        self._lock = asyncio.Lock()

    async def append(self, run_id: str, event: str, actor: str, payload: dict) -> dict:
        async with self._lock:
            prev = self.rows[-1]["hash"] if self.rows else GENESIS
            ts = datetime.now(timezone.utc).isoformat()
            payload = _norm(payload)
            row = dict(id=len(self.rows) + 1, ts=ts, run_id=run_id, event=event, actor=actor,
                       payload=payload, prev_hash=prev, hash=_hash(prev, ts, run_id, event, actor, payload))
            self.rows.append(row)
            return row

    async def list(self, run_id: str | None = None, actor: str | None = None) -> list[dict]:
        return [r for r in self.rows
                if (run_id is None or r["run_id"] == run_id) and (actor is None or r["actor"] == actor)]

    async def verify(self) -> dict:
        return verify_entries(self.rows)


class PgAuditStore:
    def __init__(self, pool):
        self.pool = pool

    async def append(self, run_id: str, event: str, actor: str, payload: dict) -> dict:
        from psycopg.types.json import Jsonb

        payload = _norm(payload)
        async with self.pool.connection() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock(727001)")  # serialise the chain
                cur = await conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1")
                row = await cur.fetchone()
                prev = row[0] if row else GENESIS
                ts = datetime.now(timezone.utc).isoformat()
                h = _hash(prev, ts, run_id, event, actor, payload)
                await conn.execute(
                    "INSERT INTO audit_log (ts, run_id, event, actor, payload, prev_hash, hash) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (ts, run_id, event, actor, Jsonb(payload), prev, h),
                )
        return dict(ts=ts, run_id=run_id, event=event, actor=actor, payload=payload, hash=h)

    async def list(self, run_id: str | None = None, actor: str | None = None) -> list[dict]:
        from psycopg.rows import dict_row

        q = "SELECT id, ts, run_id, event, actor, payload, prev_hash, hash FROM audit_log"
        where, args = [], []
        if run_id:
            where.append("run_id = %s")
            args.append(run_id)
        if actor is not None:
            where.append("actor = %s")
            args.append(actor)
        if where:
            q += " WHERE " + " AND ".join(where)
        async with self.pool.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(q + " ORDER BY id", args)
            return await cur.fetchall()

    async def verify(self) -> dict:
        return verify_entries(await self.list())
