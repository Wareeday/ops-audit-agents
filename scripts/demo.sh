#!/usr/bin/env bash
# Usage: scripts/demo.sh   (API on :8080). Operator "olivia" files the task; approver "alice" approves.
# Optional env: API, POLL_TIMEOUT (seconds, default 120), POLL_INTERVAL (seconds, default 2).
set -euo pipefail

API=${API:-http://localhost:8080}
POLL_TIMEOUT=${POLL_TIMEOUT:-120}
POLL_INTERVAL=${POLL_INTERVAL:-2}
OP=(-H "x-api-key: ${OPERATOR_API_KEY:-dev-operator-key}" -H "x-user: olivia" -H "content-type: application/json")
AP=(-H "x-api-key: ${APPROVER_API_KEY:-dev-approver-key}" -H "x-user: alice" -H "content-type: application/json")

# Run curl without printing request headers or API keys; fail loudly on network or HTTP errors.
api_request() {
  local method=$1
  local path=$2
  shift 2
  local raw status body
  if ! raw=$(curl -sS -w $'\n%{http_code}' -X "$method" "$@" "$API$path"); then
    echo "error: request failed ($method $path)" >&2
    exit 1
  fi
  status=${raw##*$'\n'}
  body=${raw%$'\n'*}
  if [[ ! "$status" =~ ^[0-9]+$ ]] || [ "$status" -ge 400 ]; then
    echo "error: HTTP $status from $method $path: $body" >&2
    exit 1
  fi
  printf '%s' "$body"
}

json_field() {
  local field=$1
  python3 -c '
import json, sys
data = json.load(sys.stdin)
val = data.get(sys.argv[1])
print("" if val is None else val)
' "$field"
}

poll_until_settled() {
  local rid=$1
  local deadline=$(( $(date +%s) + POLL_TIMEOUT ))
  local detail status
  while true; do
    detail=$(api_request GET "/runs/$rid" "${OP[@]}")
    status=$(printf '%s' "$detail" | json_field status)
    if [ "$status" != "running" ]; then
      printf '%s' "$detail"
      return 0
    fi
    if [ "$(date +%s)" -ge "$deadline" ]; then
      echo "error: timed out after ${POLL_TIMEOUT}s waiting for run $rid (still running)" >&2
      exit 1
    fi
    sleep "$POLL_INTERVAL"
  done
}

CREATED=$(api_request POST "/runs" "${OP[@]}" -d '{"task":"The payments service has a high error rate. Investigate and fix."}')
RID=$(printf '%s' "$CREATED" | json_field run_id)
if [ -z "$RID" ]; then
  echo "error: POST /runs did not return a run_id" >&2
  exit 1
fi
echo "run: $RID"

DETAIL=$(poll_until_settled "$RID")
STATUS=$(printf '%s' "$DETAIL" | json_field status)
printf '%s' "$DETAIL" | python3 -m json.tool | head -60
if [ "$STATUS" = "failed" ]; then
  ERR=$(printf '%s' "$DETAIL" | json_field error)
  echo "error: run $RID failed${ERR:+: $ERR}" >&2
  exit 1
fi

echo
echo ">> approving a1 as alice"
api_request POST "/runs/$RID/decision" "${AP[@]}" -d '{"approved":["a1"],"comment":"approved during incident"}' >/dev/null

FINAL=$(poll_until_settled "$RID")
FINAL_STATUS=$(printf '%s' "$FINAL" | json_field status)
if [ "$FINAL_STATUS" = "failed" ]; then
  ERR=$(printf '%s' "$FINAL" | json_field error)
  echo "error: run $RID failed after approval${ERR:+: $ERR}" >&2
  exit 1
fi

echo
api_request GET "/runs/$RID/audit" "${OP[@]}" | python3 -m json.tool | grep -E '"event"|"actor"' || true
api_request GET "/audit/verify" "${OP[@]}"
echo
