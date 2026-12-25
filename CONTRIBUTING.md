# Contributing to Ops Audit Agents

Start with a [good first issue](https://github.com/Wareeday/ops-audit-agents/labels/good%20first%20issue) or [browse the backlog](https://github.com/Wareeday/ops-audit-agents/issues). Documentation, tests and working examples are welcome.

1. Check for an existing issue or pull request. Comment with a short plan to coordinate. For large changes, discuss the design first.
2. Fork the project, clone your fork and create a branch with `git switch -c improve-demo`.
3. From the repository root, use Python 3.12 on Linux or macOS.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q tests/test_flow.py
```

These tests use a scripted model and a local MCP process. Leave MCP_SERVER_URL empty. No GPU, API token or database is required.

## Integration tests

**The full suite drops the runs and audit_log tables.** Use only a new disposable database. Never point tests at a shared instance or your demo database. CI supplies its own PostgreSQL 16 service. To reproduce locally with Docker, run the following in Bash from the activated environment.

```bash
(
  set -eu
  db=$(docker run --rm -d -p 127.0.0.1:55432:5432 \
    -e POSTGRES_USER=ops -e POSTGRES_PASSWORD=test_only -e POSTGRES_DB=ops_test postgres:16)
  trap 'docker stop "$db" >/dev/null' EXIT
  for i in {1..30}; do
    docker exec "$db" pg_isready -h 127.0.0.1 -U ops -d ops_test && break
    sleep 1
  done
  export TEST_DATABASE_URL=postgresql://ops:test_only@127.0.0.1:55432/ops_test
  python -c "import os, psycopg; psycopg.connect(os.environ['TEST_DATABASE_URL']).close()"
  python -m pytest -q -rs
)
```

Check that the PostgreSQL test ran. A skipped test means that integration coverage is missing. Use a clean checkout without custom model or API settings.

## Send a change

Keep each pull request focused. Add regression tests for behavior changes, update affected docs and use synthetic incidents. Preserve human approvals, policy checks and audit records. Never commit local configuration, tokens or customer data.

Run `git diff --check`, review the staged diff, commit and push your branch. Open a pull request against `main`. Use `Closes #123` only when the change resolves that issue. Include commands and outcomes, including skipped checks. Maintainers review the change and CI results before merging.

Follow the [code of conduct](CODE_OF_CONDUCT.md). Use [private reporting guidance](SECURITY.md) for sensitive findings.
