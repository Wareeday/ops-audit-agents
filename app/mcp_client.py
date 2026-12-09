import os
import sys

from langchain_mcp_adapters.client import MultiServerMCPClient

from app.config import get_settings


def tool_text(out) -> str:
    """Normalise MCP tool output (str | list of content blocks) to plain text."""
    if isinstance(out, str):
        return out
    if isinstance(out, list):
        return "\n".join(b.get("text", str(b)) if isinstance(b, dict) else str(b) for b in out)
    return str(out)


async def load_mcp_tools() -> dict:
    s = get_settings()
    if s.mcp_server_url:
        cfg = {"ops": {"url": s.mcp_server_url, "transport": "streamable_http"}}
    else:
        # The MCP stdio client does NOT forward the full environment to the child process
        # (on purpose: keeps secrets out). Pass only what the server needs.
        env = {k: os.environ[k] for k in ("SIM_STATE_FILE",) if k in os.environ}
        cfg = {"ops": {"command": sys.executable, "args": [s.mcp_server_path],
                       "transport": "stdio", "env": env or None}}
    client = MultiServerMCPClient(cfg)
    return {t.name: t for t in await client.get_tools()}
