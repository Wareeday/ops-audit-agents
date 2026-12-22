"""Integration test: FastAPI + real PostgreSQL (runs, audit_log, LangGraph checkpoints)
+ real MCP server. LLM is scripted. Skipped unless TEST_DATABASE_URL is set."""
import json
import os
from pathlib import Path

import httpx
import psycopg
import pytest
from langchain_core.messages import AIMessage

os.environ.setdefault("MCP_SERVER_PATH", str(Path(__file__).parent.parent / "mcp_servers" / "ops_tools_server.py"))

from tests.test_flow import PLAN, ScriptedLLM, J  # noqa: E402


def _test_dsn() -> str:
    return os.getenv("TEST_DATABASE_URL", "").strip()


def _skip_reason() -> str | None:
    dsn = _test_dsn()
    if not dsn:
        return "TEST_DATABASE_URL is not set (refusing to use application DATABASE_URL)"
    try:
        psycopg.connect(dsn, connect_timeout=2).close()
        return None
    except Exception:
        return "TEST_DATABASE_URL is not reachable"


_REASON = _skip_reason()
pytestmark = pytest.mark.skipif(_REASON is not None, reason=_REASON or "")

OP = {"x-api-key": "dev-operator-key", "x-user": "olivia"}
AP = {"x-api-key": "dev-approver-key", "x-user": "alice"}


async def test_api_end_to_end(tmp_path, monkeypatch):
    dsn = _test_dsn()
    monkeypatch.setenv("DATABASE_URL", dsn)
    from app.config import get_settings

    get_settings.cache_clear()
    state_file = tmp_path / "ops_sim_state_api.json"
    monkeypatch.setenv("SIM_STATE_FILE", str(state_file))
    state_file.unlink(missing_ok=True)
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS audit_log, runs CASCADE")

    import app.main as m
    replies = [
        J({"kind": "incident", "focus": "payments"}),
        AIMessage(content="", tool_calls=[{"name": "get_metrics", "args": {"service": "payments"}, "id": "c1"}]),
        AIMessage(content="ok"),
        J({"findings": PLAN["findings"], "actions": PLAN["actions"][:1]}),
        AIMessage(content="# report\napproved by alice"),
    ]
    monkeypatch.setattr(m, "get_llm", lambda: ScriptedLLM(replies))

    async with m.app.router.lifespan_context(m.app):
        t = httpx.ASGITransport(app=m.app)
        async with httpx.AsyncClient(transport=t, base_url="http://t") as http:
            # auth
            assert (await http.get("/runs")).status_code == 422                       # headers missing
            assert (await http.get("/runs", headers={"x-api-key": "x", "x-user": "u"})).status_code == 401
            assert (await http.post("/runs", json={"task": "t"}, headers=AP)).status_code == 403

            r = await http.post("/runs", json={"task": "payments erroring"}, headers=OP)
            assert r.status_code == 202
            rid = r.json()["run_id"]

            d = (await http.get(f"/runs/{rid}", headers=OP)).json()
            assert d["status"] == "awaiting_approval"
            assert [a["tool"] for a in d["pending_actions"]] == ["restart_service"]

            # role + four-eyes enforcement
            assert (await http.post(f"/runs/{rid}/decision", json={"approved": ["a1"]}, headers=OP)).status_code == 403
            same_user = {**AP, "x-user": "olivia"}
            assert (await http.post(f"/runs/{rid}/decision", json={"approved": ["a1"]}, headers=same_user)).status_code == 403

            ok = await http.post(f"/runs/{rid}/decision", json={"approved": ["a1"], "comment": "go"}, headers=AP)
            assert ok.status_code == 202
            again = await http.post(f"/runs/{rid}/decision", json={"approved": ["a1"]}, headers=AP)
            assert again.status_code == 409                                            # cannot decide twice

            d = (await http.get(f"/runs/{rid}", headers=OP)).json()
            assert d["status"] == "completed"
            assert d["actions"][0]["status"] == "executed" and d["actions"][0]["decided_by"] == "alice"
            assert "report" in d["report"]

            trail = (await http.get(f"/runs/{rid}/audit", headers=OP)).json()
            assert [e["event"] for e in trail] == ["run_created", "triage", "tool_call", "plan_proposed",
                                                   "risk_assessed", "human_decision", "action_executed", "final_report"]
            assert (await http.get("/audit/verify", headers=OP)).json()["valid"] is True

    # DB-level immutability
    with psycopg.connect(dsn, autocommit=True) as c:
        with pytest.raises(psycopg.errors.RaiseException):
            c.execute("UPDATE audit_log SET actor='mallory'")
        with pytest.raises(psycopg.errors.RaiseException):
            c.execute("DELETE FROM audit_log")
