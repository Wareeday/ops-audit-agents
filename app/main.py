import uuid
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from pydantic import BaseModel, field_validator

from app import db
from app.audit_log import PgAuditStore
from app.config import get_settings
from app.graph import build_graph
from app.llm import get_llm
from app.mcp_client import load_mcp_tools


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    pool = await db.open_pool(s.database_url)
    async with AsyncPostgresSaver.from_conn_string(s.database_url) as saver:
        await saver.setup()  # creates LangGraph checkpoint tables
        app.state.pool = pool
        app.state.audit = PgAuditStore(pool)
        app.state.graph = build_graph(get_llm(), await load_mcp_tools(), app.state.audit, saver)
        yield
    await pool.close()


app = FastAPI(title="Ops & Audit Multi-Agent System", lifespan=lifespan)


@app.get("/health")
async def health():
    """Liveness only: the API process answers. Does not check Postgres, the model server or MCP."""
    return {"status": "ok"}


# ---------- auth: API key -> role, X-User -> identity (swap for OIDC/JWT in production) ----------
def require(*roles: str):
    def dep(x_api_key: str = Header(...), x_user: str = Header(...)) -> dict:
        s = get_settings()
        role = {s.operator_api_key: "operator", s.approver_api_key: "approver"}.get(x_api_key)
        if role is None:
            raise HTTPException(401, "invalid API key")
        if role not in roles:
            raise HTTPException(403, f"role '{role}' not allowed here")
        return {"user": x_user, "role": role}
    return dep


class NewRun(BaseModel):
    task: str

    @field_validator("task")
    @classmethod
    def task_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("task must not be empty or whitespace only")
        return value


class Decision(BaseModel):
    approved: list[str] = []
    rejected: list[str] = []
    comment: str = ""


async def _drive(app: FastAPI, run_id: str, payload):
    cfg = {"configurable": {"thread_id": run_id}}
    try:
        await app.state.graph.ainvoke(payload, cfg)
        snap = await app.state.graph.aget_state(cfg)
        await db.set_status(app.state.pool, run_id, "awaiting_approval" if snap.next else "completed")
    except Exception as e:  # noqa: BLE001
        await app.state.audit.append(run_id, "run_failed", "system", {"error": str(e)})
        await db.set_status(app.state.pool, run_id, "failed", str(e))


@app.post("/runs", status_code=202)
async def create_run(body: NewRun, bg: BackgroundTasks, who=Depends(require("operator"))):
    run_id = uuid.uuid4().hex[:12]
    await db.create_run(app.state.pool, run_id, body.task, who["user"])
    await app.state.audit.append(run_id, "run_created", who["user"], {"task": body.task})
    bg.add_task(_drive, app, run_id, {"run_id": run_id, "task": body.task})
    return {"run_id": run_id, "status": "running"}


@app.get("/runs")
async def runs(status: str | None = None, who=Depends(require("operator", "approver"))):
    return await db.list_runs(app.state.pool, status)


@app.get("/runs/{run_id}")
async def run_detail(run_id: str, who=Depends(require("operator", "approver"))):
    run = await db.get_run(app.state.pool, run_id)
    if not run:
        raise HTTPException(404, "run not found")
    snap = await app.state.graph.aget_state({"configurable": {"thread_id": run_id}})
    v = snap.values or {}
    run["findings"] = v.get("findings")
    run["actions"] = v.get("actions")
    run["report"] = v.get("report")
    run["pending_actions"] = [a for a in (v.get("actions") or []) if a["status"] == "pending_approval"]
    return run


@app.post("/runs/{run_id}/decision", status_code=202)
async def decide(run_id: str, body: Decision, bg: BackgroundTasks, who=Depends(require("approver"))):
    run = await db.get_run(app.state.pool, run_id)
    if not run:
        raise HTTPException(404, "run not found")
    if run["created_by"] == who["user"]:
        raise HTTPException(403, "four-eyes rule: you cannot approve a run you created")
    if run["status"] == "awaiting_approval" and not body.comment.strip():
        snap = await app.state.graph.aget_state({"configurable": {"thread_id": run_id}})
        refused = [a["id"] for a in snap.values.get("actions", []) if a["status"] == "pending_approval"
                   and (a["id"] not in body.approved or a["id"] in body.rejected)]
        if refused:
            raise HTTPException(422, f"a comment is required to reject actions: {', '.join(refused)}")
    if not await db.claim_for_resume(app.state.pool, run_id):
        raise HTTPException(409, f"run is '{run['status']}', not awaiting approval")
    bg.add_task(_drive, app, run_id, Command(resume={**body.model_dump(), "reviewer": who["user"]}))
    return {"run_id": run_id, "status": "running"}


@app.get("/runs/{run_id}/audit")
async def run_audit(run_id: str, actor: str | None = None, who=Depends(require("operator", "approver"))):
    return await app.state.audit.list(run_id, actor)


@app.get("/audit/verify")
async def verify_chain(who=Depends(require("operator", "approver"))):
    return await app.state.audit.verify()
