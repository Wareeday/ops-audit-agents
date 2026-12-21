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

os.environ.setdefault("MCP_SERVER_PATH", str(Path(__file__).parent.parent / "mcp_servers" / "ops_tools_server.py"))

from app.audit_log import MemoryAuditStore, verify_entries  # noqa: E402
from app.graph import build_graph  # noqa: E402
from app.mcp_client import load_mcp_tools, tool_text  # noqa: E402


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
def fresh_state(tmp_path, monkeypatch):
    state_file = tmp_path / "ops_sim_state.json"
    monkeypatch.setenv("SIM_STATE_FILE", str(state_file))
    state_file.unlink(missing_ok=True)
    return state_file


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


async def test_overlapping_approved_and_rejected_id_is_denied():
    """Default-deny: an action id listed in both approved and rejected must not execute."""
    replies = [
        J({"kind": "incident", "focus": "payments"}),
        AIMessage(content="no tools needed"),
        J({"findings": "f", "actions": [{"tool": "restart_service", "args": {"service": "worker"}, "rationale": "r"}]}),
        AIMessage(content="report"),
    ]
    graph, audit = await _graph(replies)
    cfg = {"configurable": {"thread_id": "t4"}}
    await graph.ainvoke({"run_id": "t4", "task": "check worker"}, cfg)
    await graph.ainvoke(
        Command(resume={"approved": ["a1"], "rejected": ["a1"], "reviewer": "alice", "comment": "conflicting"}),
        cfg,
    )
    snap = await graph.aget_state(cfg)
    assert snap.next == ()
    assert snap.values["actions"][0]["status"] == "rejected"
    assert snap.values["actions"][0]["decided_by"] == "alice"
    trail = await audit.list("t4")
    assert not any(r["event"] == "action_executed" for r in trail)
    decision_event = next(r for r in trail if r["event"] == "human_decision")
    assert decision_event["payload"]["final"] == {"a1": "rejected"}


async def test_approving_unknown_action_id_executes_nothing():
    """Approving an action id that is not pending executes nothing and rejects pending actions."""
    replies = [
        J({"kind": "incident", "focus": "payments"}),
        AIMessage(content="no tools needed"),
        J({"findings": "f", "actions": [{"tool": "restart_service", "args": {"service": "worker"}, "rationale": "r"}]}),
        AIMessage(content="report"),
    ]
    graph, audit = await _graph(replies)
    cfg = {"configurable": {"thread_id": "t5"}}
    await graph.ainvoke({"run_id": "t5", "task": "check worker"}, cfg)
    await graph.ainvoke(
        Command(resume={"approved": ["a999"], "rejected": [], "reviewer": "alice"}),
        cfg,
    )
    snap = await graph.aget_state(cfg)
    assert snap.next == ()
    assert snap.values["actions"][0]["status"] == "rejected"
    assert not any(r["event"] == "action_executed" for r in await audit.list("t5"))


async def test_structured_output_retries_invalid_then_valid():
    """Scripted model returns invalid JSON, schema error, then valid payload within retry budget."""
    from app.graph import Triage
    from app.llm import structured

    class CountingScriptedLLM:
        def __init__(self, replies):
            self.replies = list(replies)
            self.calls = 0
            self.seen_messages = []

        async def ainvoke(self, messages):
            self.calls += 1
            self.seen_messages.append(list(messages))
            return self.replies.pop(0)

    llm = CountingScriptedLLM([
        AIMessage(content="not json yet"),
        J({"kind": "invalid_kind", "focus": "payments"}),
        J({"kind": "incident", "focus": "payments latency spike"}),
    ])
    result = await structured(llm, Triage, "triage system", "payments is slow", retries=2)
    assert llm.calls == 3
    assert result.kind == "incident"
    assert result.focus == "payments latency spike"
    assert "That was invalid" in str(llm.seen_messages[1][-1].content)
    assert "That was invalid" in str(llm.seen_messages[2][-1].content)


async def test_structured_output_exhausts_retry_budget():
    """Scripted model always returns invalid output -> raises RuntimeError after retries + 1 calls."""
    from app.graph import Triage
    from app.llm import structured

    class CountingScriptedLLM:
        def __init__(self):
            self.calls = 0

        async def ainvoke(self, messages):
            self.calls += 1
            return J({"kind": "wrong", "focus": 123})

    llm = CountingScriptedLLM()
    with pytest.raises(RuntimeError, match="LLM failed to produce valid Triage"):
        await structured(llm, Triage, "triage system", "payments is slow", retries=2)
    assert llm.calls == 3


async def test_duplicate_operation_id_executes_once_and_runs_stay_independent():
    """Replaying the same operation_id returns the recorded outcome with a single side effect."""
    tools = await load_mcp_tools()
    first = json.loads(
        tool_text(await tools["create_ticket"].ainvoke({
            "title": "Payments OOM",
            "body": "Heap at 93%",
            "severity": "high",
            "operation_id": "run-1:a1",
        }))
    )
    replay = json.loads(
        tool_text(await tools["create_ticket"].ainvoke({
            "title": "Payments OOM",
            "body": "Heap at 93%",
            "severity": "high",
            "operation_id": "run-1:a1",
        }))
    )
    other_run = json.loads(
        tool_text(await tools["create_ticket"].ainvoke({
            "title": "Payments OOM",
            "body": "Heap at 93%",
            "severity": "high",
            "operation_id": "run-2:a1",
        }))
    )

    assert replay == first
    assert other_run["id"] != first["id"]
    state = json.loads(Path(os.environ["SIM_STATE_FILE"]).read_text())
    assert len(state["tickets"]) == 2
    assert set(state["operations"]) == {"run-1:a1", "run-2:a1"}


async def test_execute_records_stable_operation_id_in_audit_trail():
    replies = [
        J({"kind": "incident", "focus": "payments"}),
        AIMessage(content="no tools needed"),
        J({"findings": "f", "actions": [{"tool": "restart_service", "args": {"service": "worker"}, "rationale": "r"}]}),
        AIMessage(content="report"),
    ]
    graph, audit = await _graph(replies)
    cfg = {"configurable": {"thread_id": "t6"}}
    await graph.ainvoke({"run_id": "t6", "task": "restart worker"}, cfg)
    await graph.ainvoke(Command(resume={"approved": ["a1"], "rejected": [], "reviewer": "alice"}), cfg)
    trail = await audit.list("t6")
    executed = next(r for r in trail if r["event"] == "action_executed")
    assert executed["payload"]["operation_id"] == "t6:a1"
