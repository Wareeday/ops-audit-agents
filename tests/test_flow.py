"""End-to-end test: scripted LLM + REAL MCP server over stdio + in-memory checkpointer.
Needs no GPU and no Postgres."""
import json
import os
import sys
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

os.environ["SIM_STATE_FILE"] = "/tmp/ops_sim_state_test.json"
os.environ["MCP_SERVER_PATH"] = str(Path(__file__).parent.parent / "mcp_servers" / "ops_tools_server.py")

from app.audit_log import MemoryAuditStore, verify_entries  # noqa: E402
from app.graph import build_graph  # noqa: E402
from app.mcp_client import load_mcp_tools  # noqa: E402


class ScriptedLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        return self.replies.pop(0)


def J(o):
    return AIMessage(content=json.dumps(o))


@pytest.fixture(autouse=True)
def fresh_state():
    Path(os.environ["SIM_STATE_FILE"]).unlink(missing_ok=True)


async def _graph(replies):
    audit = MemoryAuditStore()
    tools = await load_mcp_tools()
    return build_graph(ScriptedLLM(replies), tools, audit, InMemorySaver()), audit


PLAN = {
    "findings": "payments: pool exhausted + OOM, error rate 14.7%",
    "actions": [
        {"tool": "restart_service", "args": {"service": "payments"}, "rationale": "OOM + pool exhaustion"},
        {"tool": "purge_old_logs", "args": {"service": "payments", "older_than_days": 30}, "rationale": "free disk"},
        {"tool": "drop_database", "args": {}, "rationale": "hallucinated tool"},
        {"tool": "scale_service", "args": {"service": "search", "replicas": 500}, "rationale": "bad args"},
    ],
}


async def test_full_flow_with_human_approval():
    replies = [
        J({"kind": "incident", "focus": "payments error rate"}),                                   # triage
        AIMessage(content="", tool_calls=[{"name": "get_service_logs", "args": {"service": "payments"}, "id": "c1"}]),
        AIMessage(content="enough evidence"),                                                         # investigator stops
        J(PLAN),                                                                                      # plan
        AIMessage(content="# Audit report\nRestart approved by alice."),                              # auditor
    ]
    graph, audit = await _graph(replies)
    cfg = {"configurable": {"thread_id": "t1"}}

    await graph.ainvoke({"run_id": "t1", "task": "payments is erroring"}, cfg)

    # paused at human approval; nothing has been executed yet
    snap = await graph.aget_state(cfg)
    assert snap.next == ("approval",)
    acts = {a["tool"]: a for a in snap.values["actions"]}
    assert acts["restart_service"]["status"] == "pending_approval"
    assert acts["restart_service"]["risk"] == "high"            # protected service
    assert acts["purge_old_logs"]["status"] == "pending_approval"
    assert acts["drop_database"]["status"] == "rejected"        # not in policy
    assert acts["scale_service"]["status"] == "rejected"        # invalid args
    assert not any(r["event"] == "action_executed" for r in await audit.list("t1"))

    # reviewer approves the restart only; purge is rejected
    await graph.ainvoke(Command(resume={"approved": ["a1"], "rejected": ["a2"], "reviewer": "alice",
                                        "comment": "restart ok, no purge during incident"}), cfg)

    snap = await graph.aget_state(cfg)
    assert snap.next == ()
    final = {a["tool"]: a["status"] for a in snap.values["actions"]}
    assert final == {"restart_service": "executed", "purge_old_logs": "rejected",
                     "drop_database": "rejected", "scale_service": "rejected"}
    assert "Audit report" in snap.values["report"]

    # MCP side effect really happened
    state = json.loads(Path(os.environ["SIM_STATE_FILE"]).read_text())
    assert state["services"]["payments"]["status"] == "healthy"

    # audit trail: ordered, attributable, tamper-evident
    trail = await audit.list("t1")
    events = [r["event"] for r in trail]
    assert events == ["triage", "tool_call", "plan_proposed", "risk_assessed",
                      "human_decision", "action_executed", "final_report"]
    executed = next(r for r in trail if r["event"] == "action_executed")
    assert executed["payload"]["approved_by"] == "alice"
    assert (await audit.verify())["valid"]

    audit.rows[3]["payload"]["actions"][0]["status"] = "approved"   # tamper with history
    assert not verify_entries(audit.rows)["valid"]


async def test_unlisted_actions_are_default_denied():
    """Reviewer approves nothing explicitly -> nothing runs."""
    replies = [
        J({"kind": "incident", "focus": "x"}),
        AIMessage(content="no tools needed"),
        J({"findings": "f", "actions": [{"tool": "restart_service", "args": {"service": "worker"}, "rationale": "r"}]}),
        AIMessage(content="report"),
    ]
    graph, audit = await _graph(replies)
    cfg = {"configurable": {"thread_id": "t2"}}
    await graph.ainvoke({"run_id": "t2", "task": "x"}, cfg)
    await graph.ainvoke(Command(resume={"reviewer": "bob"}), cfg)
    snap = await graph.aget_state(cfg)
    assert snap.values["actions"][0]["status"] == "rejected"
    assert not any(r["event"] == "action_executed" for r in await audit.list("t2"))


async def test_read_only_run_skips_approval():
    replies = [
        J({"kind": "general", "focus": "x"}),
        AIMessage(content="done"),
        J({"findings": "all healthy", "actions": []}),
        AIMessage(content="report"),
    ]
    graph, _ = await _graph(replies)
    cfg = {"configurable": {"thread_id": "t3"}}
    await graph.ainvoke({"run_id": "t3", "task": "status?"}, cfg)
    snap = await graph.aget_state(cfg)
    assert snap.next == () and snap.values["report"] == "report"
