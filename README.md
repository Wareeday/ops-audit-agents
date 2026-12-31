# Autonomous Multi-Agent Ops & Audit System

**[Live Demo](https://ops-audit-agents.vercel.app/)**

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

See [run lifecycle](docs/run-lifecycle.md) for run statuses, transitions and decision errors.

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

### Offline routing evaluation

After installing the requirements, run from the repository root:

```bash
python -m scripts.evaluate
```

Each case prints its expected and observed route after the risk gate. A read-only
metrics request should execute and reach the auditor, a proposed restart should
pause for approval without executing, and an ambiguous report should go straight
to the auditor. Expect `Score: 3/3`; a mismatch or case error exits nonzero.

The fixtures in `scripts/evaluate.py` use scripted model replies, local tool
stubs and in-memory checkpoints and audit logs. This tests graph routing and policy,
not model quality. No model server, MCP process or database is needed.

### Check a Compose profile offline

The example environment uses localhost for a host-side API. Inside the API container, localhost points back to the API itself. Choosing a profile selects a model service but does **not** change the API endpoint or model name.

Run these checks from the repository root in Bash. Each subshell sets both values temporarily. Expect `api`, `postgres` and just the selected model service, in any order.

```bash
docker compose version
(
  export LLM_BASE_URL=http://vllm:8000/v1 LLM_MODEL=Qwen/Qwen2.5-14B-Instruct-AWQ
  docker compose --profile vllm config --quiet &&
    docker compose --profile vllm config --services
)
(
  export LLM_BASE_URL=http://ollama:11434/v1 LLM_MODEL=qwen2.5:14b
  docker compose --profile ollama config --quiet &&
    docker compose --profile ollama config --services
)
```

Both configurations resolved with Docker Compose v5.4.0. The vLLM service requests one NVIDIA GPU and exposes port 8000. Ollama uses port 11434 and needs the model pull below. These checks do not download models, start containers or test inference. Keep full `config` output private because it can include credentials.

### Local demo

Use an isolated machine with Docker Compose and simulated data. Copy the example once, adjust settings as needed (see [Environment variables](#environment-variables)), and pick one profile. For vLLM use an NVIDIA GPU and set `LLM_BASE_URL=http://vllm:8000/v1` in `.env`.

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

If something goes wrong on the first run (API unavailable, missing Ollama model, or a port already in use), see the [first demo troubleshooting guide](docs/troubleshooting.md).

Swagger UI: http://localhost:8080/docs (use headers `x-api-key` and `x-user`).

### API examples

**Check that the API is up** (no headers needed). This only shows that the API process answers; it does not check PostgreSQL, the model server or MCP:

```bash
curl -s http://localhost:8080/health
```

Response (`200 OK`):

```json
{"status": "ok"}
```

**Reject a pending action** (requires the `approver` role via `X-API-Key`, and a different `X-User` than the operator who created the run due to the four-eyes rule). A `comment` is required whenever a waiting action is rejected, either listed in `rejected` or left out of `approved`; without it the API returns `422` and the run keeps waiting:

```bash
curl -s -X POST http://localhost:8080/runs/<run_id>/decision \
  -H "X-API-Key: ${APPROVER_API_KEY:-dev-approver-key}" \
  -H "X-User: alice" \
  -H "Content-Type: application/json" \
  -d '{"approved": [], "rejected": ["a1"], "comment": "Hold restart until maintenance window"}'
```

Response (`202 Accepted`):

```json
{"run_id": "<run_id>", "status": "running"}
```

Once resumed, `GET /runs/<run_id>` shows action `a1` with `"status": "rejected"` and no write tool is executed.

**Verify the audit hash chain** (allowed for `operator` or `approver` via `X-API-Key`; see [docs/audit-trail.md](docs/audit-trail.md) for redacted examples of both audit endpoints and what verification covers):

```bash
curl -s http://localhost:8080/audit/verify \
  -H "X-API-Key: ${OPERATOR_API_KEY:-dev-operator-key}" \
  -H "X-User: olivia"
```

Response when intact:

```json
{"valid": true, "checked": 7}
```

Response if a row has been tampered with:

```json
{"valid": false, "broken_at_id": 4, "checked": 3}
```

### Models
| Option | Setting |
|---|---|
| vLLM + Qwen2.5-14B (AWQ, ~10 GB VRAM) | `--tool-call-parser hermes`, `LLM_MODEL=Qwen/Qwen2.5-14B-Instruct-AWQ` |
| vLLM + Llama-3.1-8B | `--tool-call-parser llama3_json`, `LLM_MODEL=meta-llama/Llama-3.1-8B-Instruct` |
| Ollama | `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=qwen2.5:14b` or `llama3.1:8b` |

### Environment variables

All runtime settings are loaded from the environment or `.env` via `app/config.py` (`Settings`): See the [configuration reference](docs/configuration.md) for host and Compose values and which component reads each one.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_BASE_URL` | `http://localhost:8000/v1` | OpenAI-compatible inference endpoint (vLLM or Ollama). |
| `LLM_MODEL` | `Qwen/Qwen2.5-14B-Instruct-AWQ` | Model name sent to the inference endpoint. |
| `LLM_API_KEY` | `EMPTY` | API key for the inference endpoint (local servers accept `EMPTY`). |
| `LLM_TEMPERATURE` | `0.0` | Sampling temperature passed to `ChatOpenAI`. |
| `DATABASE_URL` | `postgresql://ops:ops@localhost:5432/opsaudit` | PostgreSQL connection string for runs, checkpoints, and the audit log. |
| `MCP_SERVER_URL` | `""` (empty) | Streamable-HTTP MCP server URL; when empty, the bundled server is spawned over stdio. |
| `MCP_SERVER_PATH` | `mcp_servers/ops_tools_server.py` | Path to the local MCP server script used in stdio mode. |
| `OPERATOR_API_KEY` | `dev-operator-key` | Placeholder key granting the `operator` role (replace before any non-local use). |
| `APPROVER_API_KEY` | `dev-approver-key` | Placeholder key granting the `approver` role (replace before any non-local use). |
| `MAX_TOOL_STEPS` | `6` | Maximum investigator read-only tool call iterations per run. |

## Test coverage and limitations
- Verified (pytest): full graph, interrupt/resume, default-deny, hallucinated-tool rejection, arg validation,
  real MCP stdio calls, FastAPI auth/roles/four-eyes, 409 on double decision, Postgres checkpoints,
  hash-chain verification + tamper detection, DB immutability trigger.
- Verified Compose configuration for both profiles using the [offline checks](#check-a-compose-profile-offline).
- NOT verified: stack startup or behaviour with real Qwen/Llama output (requires a model runtime).
  Small models can still pick wrong tools or write weak reports. `structured()` retries invalid JSON, and policy
  stops bad actions, but you should run your own eval set before trusting it.

## Known limits / next steps
- Execution is at-least-once at node level; add idempotency keys on write tools before production.
- Auth is API-key + `X-User` header for demo purposes: replace with OIDC/JWT.
- stdio MCP starts a process per tool call; use `python mcp_servers/ops_tools_server.py --http` and `MCP_SERVER_URL`.
- Add: Langfuse/OpenTelemetry tracing, Slack/Teams approval bot, simple web UI.
