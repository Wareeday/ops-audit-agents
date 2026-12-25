"""LangGraph workflow:

 triage -> investigate -> risk_gate -+-> approval (HUMAN interrupt) -> execute -> auditor -> END
                                     +-> execute (only auto-approved reads) -> auditor
                                     +-> auditor (nothing to do)

LLM agents: triage, investigator, auditor.  Deterministic nodes: risk_gate, execute.
The LLM proposes; policy classifies; a human approves; plain code executes.
"""
import json
from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from app import policy
from app.config import get_settings
from app.llm import structured
from app.mcp_client import tool_text


# ---------- structured outputs ----------
class Triage(BaseModel):
    kind: Literal["incident", "audit_review", "general"]
    focus: str = Field(description="One sentence: what to investigate first")


class ProposedAction(BaseModel):
    tool: str
    args: dict[str, Any] = {}
    rationale: str


class Plan(BaseModel):
    findings: str
    actions: list[ProposedAction] = []


class State(TypedDict, total=False):
    run_id: str
    task: str
    kind: str
    focus: str
    findings: str
    actions: list[dict]
    decision: dict
    report: str


def build_graph(llm, tools: dict, audit, checkpointer):
    s = get_settings()
    read_tools = [t for n, t in tools.items() if policy.TOOL_POLICY.get(n) == "read"]
    tool_catalog = "\n".join(
        f"- {n}: {next(iter((t.description or '').splitlines()), '')}"
        for n, t in tools.items()
    )

    # ---------------- 1. triage (supervisor) ----------------
    async def triage(state: State):
        out = await structured(
            llm, Triage,
            "You triage operations requests. kind=incident for outages/degradation, "
            "audit_review for compliance/change reviews, otherwise general.",
            state["task"],
        )
        await audit.append(state["run_id"], "triage", "triage_agent", out.model_dump())
        return {"kind": out.kind, "focus": out.focus}

    # ---------------- 2. investigator (read-only ReAct loop) ----------------
    async def investigate(state: State):
        rid = state["run_id"]
        llm_t = llm.bind_tools(read_tools)
        msgs = [
            SystemMessage(content=(
                "You are an SRE investigator. Use ONLY the provided read-only tools to gather "
                "evidence. Stop calling tools once you have enough evidence.")),
            HumanMessage(content=f"Task: {state['task']}\nFocus: {state.get('focus', '')}"),
        ]
        transcript: list[str] = []
        for _ in range(s.max_tool_steps):
            ai = await llm_t.ainvoke(msgs)
            msgs.append(ai)
            if not ai.tool_calls:
                break
            for tc in ai.tool_calls:
                name, args = tc["name"], tc["args"]
                if name in tools and policy.TOOL_POLICY.get(name) == "read":
                    try:
                        out = tool_text(await tools[name].ainvoke(args))
                    except Exception as e:  # tool errors become evidence, not crashes
                        out = f"ERROR: {e}"
                else:
                    out = "ERROR: tool not permitted for the investigator"
                await audit.append(rid, "tool_call", "investigator",
                                   {"tool": name, "args": args, "result": out[:800]})
                transcript.append(f"## {name}({json.dumps(args)})\n{out}")
                msgs.append(ToolMessage(content=out, tool_call_id=tc["id"]))

        plan = await structured(
            llm, Plan,
            "You are an SRE. From the evidence, write findings and propose remediation actions. "
            f"Only use tools from this catalog:\n{tool_catalog}\n"
            "Propose NO actions if the evidence does not justify them. Each action needs a rationale.",
            f"Task: {state['task']}\n\nEvidence:\n" + ("\n\n".join(transcript) or "(none)"),
        )
        await audit.append(rid, "plan_proposed", "investigator", plan.model_dump())
        return {"findings": plan.findings,
                "actions": [a.model_dump() for a in plan.actions]}

    # ---------------- 3. risk gate (deterministic) ----------------
    async def risk_gate(state: State):
        out = []
        for i, a in enumerate(state.get("actions", []), 1):
            risk, reason, allowed = policy.classify(a["tool"], a["args"])
            if not allowed:
                status = "rejected"
            elif policy.needs_approval(a["tool"]):
                status = "pending_approval"
            else:
                status = "approved"
            out.append({**a, "id": f"a{i}", "risk": risk, "risk_reason": reason, "status": status,
                        "decided_by": "policy" if status != "pending_approval" else None})
        await audit.append(state["run_id"], "risk_assessed", "policy_engine",
                           {"actions": [{k: a[k] for k in ("id", "tool", "args", "risk", "risk_reason", "status")}
                                        for a in out]})
        return {"actions": out}

    def after_gate(state: State) -> str:
        st = {a["status"] for a in state.get("actions", [])}
        if "pending_approval" in st:
            return "approval"
        return "execute" if "approved" in st else "auditor"

    # ---------------- 4. human approval (interrupt) ----------------
    async def approval(state: State):
        pending = [a for a in state["actions"] if a["status"] == "pending_approval"]
        # Execution stops here and the checkpoint is persisted. On resume this node
        # re-runs from the top, so nothing before interrupt() may have side effects.
        decision = interrupt({"run_id": state["run_id"], "findings": state.get("findings"),
                              "pending_actions": pending})
        approved = set(decision.get("approved", []))
        rejected = set(decision.get("rejected", []))
        reviewer = decision.get("reviewer", "unknown")
        updated = []
        for a in state["actions"]:
            if a["status"] == "pending_approval":
                ok = a["id"] in approved and a["id"] not in rejected  # default-deny
                a = {**a, "status": "approved" if ok else "rejected", "decided_by": reviewer}
            updated.append(a)
        await audit.append(state["run_id"], "human_decision", reviewer, {
            "approved": sorted(approved), "rejected": sorted(rejected),
            "comment": decision.get("comment", ""),
            "final": {a["id"]: a["status"] for a in updated}})
        return {"actions": updated, "decision": decision}

    # ---------------- 5. executor (deterministic, MCP) ----------------
    async def execute(state: State):
        out = []
        for a in state["actions"]:
            if a["status"] == "approved":
                operation_id = a.get("operation_id") or f"{state['run_id']}:{a['id']}"
                invoke_args = {**a["args"], "operation_id": operation_id}
                try:
                    res = tool_text(await tools[a["tool"]].ainvoke(invoke_args))
                    a = {**a, "operation_id": operation_id, "status": "executed", "result": res[:800]}
                except Exception as e:
                    a = {**a, "operation_id": operation_id, "status": "failed", "result": f"ERROR: {e}"}
                await audit.append(state["run_id"], "action_executed", "executor",
                                   {"id": a["id"], "operation_id": operation_id, "tool": a["tool"], "args": a["args"],
                                    "status": a["status"], "result": a["result"],
                                    "approved_by": a.get("decided_by")})
            out.append(a)
        return {"actions": out}

    # ---------------- 6. auditor ----------------
    async def auditor(state: State):
        trail = await audit.list(state["run_id"])
        compact = [{"event": r["event"], "actor": r["actor"], "payload": r["payload"]} for r in trail]
        resp = await llm.ainvoke([
            SystemMessage(content=(
                "You are a compliance auditor. Write a concise markdown audit report: Summary, "
                "Evidence, Actions (taken / rejected / failed, with who approved), Policy "
                "compliance, Residual risks. Use ONLY facts in the trail.")),
            HumanMessage(content=f"Task: {state['task']}\n\nAudit trail:\n{json.dumps(compact)[:12000]}"),
        ])
        report = str(resp.content)
        await audit.append(state["run_id"], "final_report", "auditor", {"report": report})
        return {"report": report}

    g = StateGraph(State)
    for name, fn in [("triage", triage), ("investigate", investigate), ("risk_gate", risk_gate),
                     ("approval", approval), ("execute", execute), ("auditor", auditor)]:
        g.add_node(name, fn)
    g.add_edge(START, "triage")
    g.add_edge("triage", "investigate")
    g.add_edge("investigate", "risk_gate")
    g.add_conditional_edges("risk_gate", after_gate, ["approval", "execute", "auditor"])
    g.add_edge("approval", "execute")
    g.add_edge("execute", "auditor")
    g.add_edge("auditor", END)
    return g.compile(checkpointer=checkpointer)
