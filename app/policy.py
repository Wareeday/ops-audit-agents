"""Deterministic risk policy. The LLM never decides what needs approval."""
from typing import Any

# read        -> agent may call freely
# write       -> needs human approval
# destructive -> needs human approval, flagged high risk
TOOL_POLICY: dict[str, str] = {
    "list_services": "read",
    "get_service_logs": "read",
    "get_metrics": "read",
    "search_runbook": "read",
    "create_ticket": "write",
    "restart_service": "write",
    "scale_service": "write",
    "purge_old_logs": "destructive",
}

ALLOWED_SERVICES = {"api-gateway", "payments", "worker", "search"}
PROTECTED_SERVICES = {"payments"}  # touching these is always high risk


def classify(tool: str, args: dict[str, Any]) -> tuple[str, str, bool]:
    """Returns (risk, reason, allowed). Unknown tools / bad args are not allowed."""
    kind = TOOL_POLICY.get(tool)
    if kind is None:
        return "high", f"tool '{tool}' is not in policy", False

    svc = args.get("service")
    if svc is not None and svc not in ALLOWED_SERVICES:
        return "high", f"service '{svc}' is not allow-listed", False
    if tool == "scale_service":
        r = args.get("replicas")
        if not isinstance(r, int) or not 1 <= r <= 10:
            return "high", "replicas must be an integer in 1..10", False
    if tool == "purge_old_logs":
        d = args.get("older_than_days")
        if not isinstance(d, int) or d < 7:
            return "high", "older_than_days must be an integer >= 7", False

    if kind == "read":
        return "low", "read-only", True
    if kind == "destructive" or svc in PROTECTED_SERVICES:
        return "high", f"{kind} action" + (f" on protected service '{svc}'" if svc in PROTECTED_SERVICES else ""), True
    return "medium", f"{kind} action", True


def needs_approval(tool: str) -> bool:
    return TOOL_POLICY.get(tool, "destructive") != "read"
