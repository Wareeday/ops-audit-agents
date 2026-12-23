# First Demo Troubleshooting Guide

Safe diagnostic and recovery steps for the three most common issues when running
`docker-compose.yml` and `scripts/demo.sh`. None of these steps delete Docker
volumes (`pgdata`, `hf-cache`, or `ollama`), so existing runs, audit logs, and
downloaded models are preserved.

## 1. API is unavailable (`localhost:8080` connection refused or timeout)

**Symptom:** `scripts/demo.sh` or `curl http://localhost:8080/docs` fails to
connect, or the `api` container exits shortly after startup.

**Diagnose:**

```bash
docker compose ps
docker compose logs --tail=50 api postgres
curl -i http://localhost:8080/docs
```

**Recover:**

1. Confirm `postgres` reports `healthy` (the `api` service waits on the
   `pg_isready` healthcheck defined in `docker-compose.yml`).
2. Confirm `.env` sets `LLM_BASE_URL` to a Docker service hostname rather than
   `localhost` (inside the `api` container, `localhost` refers to the container
   itself):
   - Ollama profile: `LLM_BASE_URL=http://ollama:11434/v1` and `LLM_MODEL=qwen2.5:14b`
   - vLLM profile: `LLM_BASE_URL=http://vllm:8000/v1` and `LLM_MODEL=Qwen/Qwen2.5-14B-Instruct-AWQ`
3. Restart the `api` container without touching volumes:

```bash
docker compose up -d api
```

## 2. Missing Ollama model

**Symptom:** The `ollama` container is running, but the API fails a run with a
404 / "model not found" error for `qwen2.5:14b` (or your configured `LLM_MODEL`).

**Diagnose:**

```bash
docker compose exec ollama ollama list
docker compose logs --tail=50 api
```

**Recover:**

Pull the exact model configured in `LLM_MODEL` (for example, `qwen2.5:14b` or
`llama3.1:8b`). Existing models in the `ollama` volume are kept intact.

```bash
docker compose exec ollama ollama pull "${LLM_MODEL:-qwen2.5:14b}"
```

Verify the model appears in `ollama list`, then re-run `scripts/demo.sh`.

## 3. Port already in use

**Symptom:** `docker compose up -d` fails with `bind: address already in use`
for one of the published host ports in `docker-compose.yml`:
- `5432` (`postgres`)
- `8000` (`vllm`)
- `11434` (`ollama`)
- `8080` (`api`)

**Diagnose:**

Check which process or container owns the port (replace `8080` with the
conflicting port):

```bash
docker ps --format "table {{.Names}}\t{{.Ports}}"
lsof -nP -iTCP:8080 -sTCP:LISTEN   # Linux alternative: ss -tlnp 'sport = :8080'
```

**Recover:**

- If an older stack from this repo is still running, stop the containers
  safely without deleting volumes (`docker compose down` — **do not** pass `-v`):

```bash
docker compose down
docker compose --profile ollama up -d   # or --profile vllm
```

- If an unrelated local service needs that port (for example, a host Postgres
  on `5432` or a local Ollama on `11434`), stop that service cleanly or override
  the host port mapping in a local `docker-compose.override.yml` (keep the
  container-side port unchanged), e.g.:

```yaml
services:
  api:
    ports: ["18080:8080"]
```

Then run the demo against the remapped host port:

```bash
API=http://localhost:18080 scripts/demo.sh
```
