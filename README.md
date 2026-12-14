# Autonomous Multi-Agent Ops & Audit System

Investigate a simulated incident, review the proposed actions and trace each decision through a verifiable audit log.

[Contribute](CONTRIBUTING.md) · [Roadmap](ROADMAP.md) · [Good first issues](https://github.com/Wareeday/ops-audit-agents/labels/good%20first%20issue) · [Security](SECURITY.md) · [Test runs](https://github.com/Wareeday/ops-audit-agents/actions)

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

Use Python 3.12 and Bash. The flow tests run without a GPU or database. **The full test suite drops database tables.** Follow the [disposable database instructions](CONTRIBUTING.md#integration-tests) before running it.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q tests/test_flow.py
```

### Local demo

Use an isolated machine with Docker Compose and simulated data. Copy the example once and pick one profile. For vLLM use an NVIDIA GPU and set `LLM_BASE_URL=http://vllm:8000/v1` in `.env`.

```bash
cp -n .env.example .env
docker compose --profile vllm up -d
```

For Ollama, set `LLM_BASE_URL=http://ollama:11434/v1` and `LLM_MODEL=qwen2.5:14b` in `.env` before starting the stack.

```bash
docker compose --profile ollama up -d
docker compose exec ollama ollama pull qwen2.5:14b
```

Wait for the model and API to be ready. The demo script automatically submits approval for action `a1`. Use only the bundled simulator and make sure the shell has the same operator and approver keys as the API.

```bash
scripts/demo.sh
```

Swagger UI: http://localhost:8080/docs (use headers `x-api-key` and `x-user`).

### Models
| Option | Setting |
|---|---|
| vLLM + Qwen2.5-14B (AWQ, ~10 GB VRAM) | `--tool-call-parser hermes`, `LLM_MODEL=Qwen/Qwen2.5-14B-Instruct-AWQ` |
| vLLM + Llama-3.1-8B | `--tool-call-parser llama3_json`, `LLM_MODEL=meta-llama/Llama-3.1-8B-Instruct` |
| Ollama | `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=qwen2.5:14b` or `llama3.1:8b` |

## Test coverage and limitations
- Verified (pytest, 4 tests): full graph, interrupt/resume, default-deny, hallucinated-tool rejection, arg validation,
  real MCP stdio calls, FastAPI auth/roles/four-eyes, 409 on double decision, Postgres checkpoints,
  hash-chain verification + tamper detection, DB immutability trigger.
- NOT verified: behaviour with real Qwen/Llama output (requires a model runtime), `docker-compose.yml`.
  Small models can still pick wrong tools or write weak reports. `structured()` retries invalid JSON, and policy
  stops bad actions, but you should run your own eval set before trusting it.

## Known limits / next steps
- Execution is at-least-once at node level; add idempotency keys on write tools before production.
- Auth is API-key + `X-User` header for demo purposes: replace with OIDC/JWT.
- stdio MCP starts a process per tool call; use `python mcp_servers/ops_tools_server.py --http` and `MCP_SERVER_URL`.
- Add: Langfuse/OpenTelemetry tracing, eval suite (golden incidents), Slack/Teams approval bot, simple web UI.