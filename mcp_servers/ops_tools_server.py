"""Demo MCP server exposing simulated ops tools (FastMCP).

State lives in a JSON file so it survives across stdio sessions (each tool call
may start a fresh process). Swap the bodies for real Kubernetes / Datadog /
PagerDuty / Jira calls in production -- the agent code does not change.

Run standalone over HTTP:  python mcp_servers/ops_tools_server.py --http
"""
import json
import os
import sys
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ops-tools", host="0.0.0.0", port=9000)
STATE_FILE = Path(os.getenv("SIM_STATE_FILE", Path(tempfile.gettempdir()) / "ops_sim_state.json"))

INITIAL = {
    "services": {
        "api-gateway": {"status": "healthy", "replicas": 3, "cpu": 41, "mem": 55, "error_rate": 0.2},
        "payments": {"status": "degraded", "replicas": 2, "cpu": 88, "mem": 93, "error_rate": 14.7},
        "worker": {"status": "healthy", "replicas": 4, "cpu": 35, "mem": 48, "error_rate": 0.1},
        "search": {"status": "healthy", "replicas": 2, "cpu": 52, "mem": 61, "error_rate": 0.4},
    },
    "logs": {
        "payments": [
            "INFO  charge accepted order=88121",
            "WARN  db pool usage 95% (max=20)",
            "ERROR db connection pool exhausted, request queued 4200ms",
            "ERROR java.lang.OutOfMemoryError: heap space (heap=93%)",
            "ERROR upstream timeout calling ledger-service after 5000ms",
            "WARN  GC pause 1800ms",
        ],
        "api-gateway": ["INFO  200 GET /health", "INFO  200 POST /v1/orders"],
        "worker": ["INFO  job 7712 done in 340ms"],
        "search": ["INFO  index refresh ok"],
    },
    "tickets": [],
}

RUNBOOK = {
    "memory": "OOM/high heap: capture heap dump, then rolling restart; raise memory limit if recurring.",
    "connection pool": "Pool exhausted: check slow queries, raise pool size only after DB capacity check.",
    "restart": "Restarts of protected services require an approved change ticket.",
    "logs": "Log purge: only logs older than 7 days; never during an open incident.",
}


def _load() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return json.loads(json.dumps(INITIAL))


def _save(s: dict) -> None:
    STATE_FILE.write_text(json.dumps(s))


def _svc(s: dict, name: str) -> dict:
    if name not in s["services"]:
        raise ValueError(f"unknown service '{name}'")
    return s["services"][name]


# ---------------- read-only ----------------
@mcp.tool()
def list_services() -> list[dict]:
    """List all services with status and replica count."""
    s = _load()
    return [{"name": n, "status": v["status"], "replicas": v["replicas"]} for n, v in s["services"].items()]


@mcp.tool()
def get_service_logs(service: str, lines: int = 20) -> list[str]:
    """Return the most recent log lines of a service."""
    s = _load()
    _svc(s, service)
    return s["logs"].get(service, [])[-max(1, min(lines, 100)):]


@mcp.tool()
def get_metrics(service: str) -> dict:
    """Return cpu %, memory %, error rate % and replica count for a service."""
    s = _load()
    return {"service": service, **_svc(s, service)}


@mcp.tool()
def search_runbook(query: str) -> list[str]:
    """Search the operations runbook for guidance."""
    q = query.lower()
    hits = [v for k, v in RUNBOOK.items() if k in q or any(w in q for w in k.split())]
    return hits or ["No runbook entry found."]


def _recorded_operation(s: dict, operation_id: str | None) -> dict | None:
    if not operation_id:
        return None
    return s.get("operations", {}).get(operation_id)


def _record_operation(s: dict, operation_id: str | None, result: dict) -> dict:
    if operation_id:
        s.setdefault("operations", {})[operation_id] = result
    _save(s)
    return result


# ---------------- write / destructive (gated by human approval upstream) ----------------
@mcp.tool()
def create_ticket(
    title: str, body: str, severity: str = "medium", operation_id: str | None = None
) -> dict:
    """Create an incident ticket."""
    s = _load()
    if (cached := _recorded_operation(s, operation_id)) is not None:
        return cached
    t = {"id": f"OPS-{len(s['tickets']) + 1001}", "title": title, "body": body, "severity": severity}
    s["tickets"].append(t)
    return _record_operation(s, operation_id, t)


@mcp.tool()
def restart_service(service: str, operation_id: str | None = None) -> dict:
    """Rolling-restart a service."""
    s = _load()
    if (cached := _recorded_operation(s, operation_id)) is not None:
        return cached
    v = _svc(s, service)
    v.update(status="healthy", cpu=40, mem=45, error_rate=0.3)
    s["logs"].setdefault(service, []).append("INFO  rolling restart complete, service healthy")
    result = {"service": service, "result": "restarted", "status": v["status"]}
    return _record_operation(s, operation_id, result)


@mcp.tool()
def scale_service(service: str, replicas: int, operation_id: str | None = None) -> dict:
    """Set the replica count of a service."""
    s = _load()
    if (cached := _recorded_operation(s, operation_id)) is not None:
        return cached
    v = _svc(s, service)
    v["replicas"] = replicas
    result = {"service": service, "replicas": replicas}
    return _record_operation(s, operation_id, result)


@mcp.tool()
def purge_old_logs(service: str, older_than_days: int, operation_id: str | None = None) -> dict:
    """Delete archived logs older than N days (irreversible)."""
    s = _load()
    if (cached := _recorded_operation(s, operation_id)) is not None:
        return cached
    _svc(s, service)
    result = {"service": service, "purged_older_than_days": older_than_days, "result": "ok"}
    return _record_operation(s, operation_id, result)


if __name__ == "__main__":
    mcp.run(transport="streamable-http" if "--http" in sys.argv else "stdio")
