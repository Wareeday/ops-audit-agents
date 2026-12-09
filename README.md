# Autonomous Multi-Agent Ops & Audit System

LangGraph + MCP + local LLMs (Qwen2.5-14B / Llama-3.1-8B via vLLM or Ollama) + FastAPI +
PostgreSQL state memory + human-in-the-loop approvals + tamper-evident audit log.

**Core design rule: the LLM proposes, policy classifies, a human approves, plain code executes.**

```
POST /runs ─► triage ─► investigate ─► risk_gate ─┬─► approval (INTERRUPT, state saved in Postgres)
              (LLM)     (LLM + read-only          │        │ POST /runs/{id}/decision (approver)
                         MCP tools, ReAct)        │        ▼
                                                  ├────► execute (MCP write tools, no LLM) ─► auditor (LLM) ─► report
                                                  └────► auditor (nothing to do)
every step ─► audit_log (append-only, SHA-256 hash chain)
```

| Piece | What it does |
|---|---|
| `app/graph.py` | LangGraph workflow; 3 LLM agents (triage, investigator, auditor) + 2 deterministic nodes |
| `app/policy.py` | Tool allow-list, arg validation, risk levels. Unknown tool or bad args => auto-rejected |
| `mcp_servers/ops_tools_server.py` | FastMCP server (simulated ops tools; replace bodies with k8s/Datadog/Jira) |
| `app/audit_log.py` + `sql/init.sql` | Hash-chained audit trail + DB trigger blocking UPDATE/DELETE |
| `app/main.py` | FastAPI: roles (operator/approver), four-eyes rule, atomic single-use decisions |
| Postgres | LangGraph checkpoints (`AsyncPostgresSaver`), `runs`, `audit_log` |

## Quick start

```bash
# 1) tests need no GPU and no LLM (scripted LLM, real MCP server). Postgres test auto-skips if absent.
python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
pytest -q

# 2) full stack
cp .env.example .env
docker compose --profile vllm up -d        # or --profile ollama
scripts/demo.sh
```

Swagger UI: http://localhost:8080/docs (use headers `x-api-key` and `x-user`).

### Models
| Option | Setting |
|---|---|
| vLLM + Qwen2.5-14B (AWQ, ~10 GB VRAM) | `--tool-call-parser hermes`, `LLM_MODEL=Qwen/Qwen2.5-14B-Instruct-AWQ` |
| vLLM + Llama-3.1-8B | `--tool-call-parser llama3_json`, `LLM_MODEL=meta-llama/Llama-3.1-8B-Instruct` |
| Ollama | `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=qwen2.5:14b` or `llama3.1:8b` |

## Verified vs not verified
- Verified (pytest, 4 tests): full graph, interrupt/resume, default-deny, hallucinated-tool rejection, arg validation,
  real MCP stdio calls, FastAPI auth/roles/four-eyes, 409 on double decision, Postgres checkpoints,
  hash-chain verification + tamper detection, DB immutability trigger.
- NOT verified: behaviour with real Qwen/Llama output (no GPU in my sandbox), `docker-compose.yml`.
  Small models can still pick wrong tools or write weak reports. `structured()` retries invalid JSON, and policy
  stops bad actions, but you should run your own eval set before trusting it.

## Known limits / next steps
- Execution is at-least-once at node level; add idempotency keys on write tools before production.
- Auth is API-key + `X-User` header for demo purposes: replace with OIDC/JWT.
- stdio MCP starts a process per tool call; use `python mcp_servers/ops_tools_server.py --http` and `MCP_SERVER_URL`.
- Add: Langfuse/OpenTelemetry tracing, eval suite (golden incidents), Slack/Teams approval bot, simple web UI.
# ops-audit-agents
