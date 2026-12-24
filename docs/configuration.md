# Configuration reference (local development)

The API settings live in `app/config.py` (`Settings`). They are read from the process environment first, then from a `.env` file in the directory you start the API from. All values below are placeholders for local use.

## Host or container

The value of a URL depends on where the API runs.

- **On the host** (for example `uvicorn app.main:app --port 8080` from the repository root): use `localhost`.
- **In the Compose `api` service**: use the service name (`postgres`, `vllm`, `ollama`). `localhost` would point at the `api` container itself.

The `api` container does not receive your `.env` file. `.dockerignore` keeps it out of the image, and Compose only uses it to fill in the `${...}` values in `docker-compose.yml`. A variable that is not listed under `services.api.environment` keeps its default in the container, even if you set it in `.env`.

`.env.example` has host URLs. If you copy it for the Compose demo, change `LLM_BASE_URL` as shown in the [local demo](../README.md#local-demo), otherwise the container gets the `localhost` value.

## Settings

| Variable | Default (host) | In the Compose `api` service | Read by | In `.env.example` |
|---|---|---|---|---|
| `LLM_BASE_URL` | `http://localhost:8000/v1` (Ollama: `http://localhost:11434/v1`) | from your shell or `.env`, else `http://vllm:8000/v1` (Ollama: `http://ollama:11434/v1`) | API (`app/llm.py`) | yes |
| `LLM_MODEL` | `Qwen/Qwen2.5-14B-Instruct-AWQ` | from your shell or `.env`, else the default | API (`app/llm.py`) | yes |
| `LLM_API_KEY` | `EMPTY` | from your shell or `.env`, else `EMPTY` | API (`app/llm.py`) | yes |
| `LLM_TEMPERATURE` | `0.0` | not passed, default applies | API (`app/llm.py`) | no |
| `DATABASE_URL` | `postgresql://ops:ops@localhost:5432/opsaudit` | fixed: `postgresql://ops:ops@postgres:5432/opsaudit` | API (`app/main.py`) | yes |
| `MCP_SERVER_URL` | empty (start the bundled server over stdio) | not passed, stdio is used | API (`app/mcp_client.py`) | yes |
| `MCP_SERVER_PATH` | `mcp_servers/ops_tools_server.py` | not passed, default applies | API (`app/mcp_client.py`), stdio mode only | no |
| `OPERATOR_API_KEY` | `dev-operator-key` | from your shell or `.env`, else the default | API (`app/main.py`), `scripts/demo.sh` | yes |
| `APPROVER_API_KEY` | `dev-approver-key` | from your shell or `.env`, else the default | API (`app/main.py`), `scripts/demo.sh` | yes |
| `MAX_TOOL_STEPS` | `6` | not passed, default applies | API (`app/graph.py`) | no |

To use a separate MCP server from a host-side API, run `python mcp_servers/ops_tools_server.py --http` and set `MCP_SERVER_URL=http://localhost:9000/mcp`. Compose does not define an MCP service.

## Variables outside `Settings`

These are read from the environment only. Putting them in `.env` does not set them.

| Variable | Default | Read by |
|---|---|---|
| `SIM_STATE_FILE` | `ops_sim_state.json` in the system temp directory | `mcp_servers/ops_tools_server.py` (the simulated service state). In stdio mode the API passes it on to the server. |
| `API` | `http://localhost:8080` | `scripts/demo.sh` |
| `POLL_TIMEOUT` | `120` (seconds) | `scripts/demo.sh` |
| `POLL_INTERVAL` | `2` (seconds) | `scripts/demo.sh` |

`scripts/demo.sh` does not load `.env`. If you change the API keys, export the same values in the shell that runs the script.

The `postgres` service has its database name, user and password written directly in `docker-compose.yml`.
