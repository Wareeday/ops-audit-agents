from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import httpx

from app.audit_log import MemoryAuditStore, PgAuditStore
from app.config import get_settings
from app.main import app


async def test_audit_endpoint_filters_by_actor_and_chain_stays_valid(monkeypatch):
    store = MemoryAuditStore()
    await store.append("r1", "run_created", "olivia", {})
    await store.append("r1", "human_decision", "alice", {})
    await store.append("r2", "human_decision", "alice", {})
    monkeypatch.setattr(app.state, "audit", store, raising=False)
    headers = {"x-api-key": get_settings().operator_api_key, "x-user": "olivia"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        filtered = (await http.get("/runs/r1/audit", params={"actor": "alice"}, headers=headers)).json()
        unknown = (await http.get("/runs/r1/audit", params={"actor": "nobody"}, headers=headers)).json()
        everything = (await http.get("/runs/r1/audit", headers=headers)).json()

    assert [(e["run_id"], e["actor"]) for e in filtered] == [("r1", "alice")]
    assert unknown == []
    assert len(everything) == 2
    assert await store.verify() == {"valid": True, "checked": 3}


async def test_pg_store_passes_actor_as_a_query_parameter():
    cursor = MagicMock(execute=AsyncMock(), fetchall=AsyncMock(return_value=[]))
    pool = MagicMock()

    @asynccontextmanager
    async def connection():
        yield MagicMock(cursor=MagicMock(return_value=cursor))

    pool.connection = connection
    await PgAuditStore(pool).list("r1", "x' OR '1'='1")

    query, args = cursor.execute.await_args.args
    assert query.endswith("WHERE run_id = %s AND actor = %s ORDER BY id")
    assert list(args) == ["r1", "x' OR '1'='1"]
