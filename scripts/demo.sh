#!/usr/bin/env bash
# Usage: scripts/demo.sh   (API on :8080). Operator "olivia" files the task; approver "alice" reviews proposed actions.
# Optional env: API, POLL_TIMEOUT (seconds, default 120), POLL_INTERVAL (seconds, default 2), DEMO_APPROVE.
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

if [ "$STATUS" = "completed" ]; then
  echo "run $RID completed read-only (no pending actions require approval)."
elif [ "$STATUS" = "awaiting_approval" ]; then
  PENDING_COUNT=$(printf '%s' "$DETAIL" | python3 -c '
import json, sys
detail = json.load(sys.stdin)
pending = detail.get("pending_actions") or []
print(len(pending))
if pending:
    print("Proposed actions awaiting approval:", file=sys.stderr)
    for act in pending:
        aid = act.get("id")
        tool = act.get("tool")
        risk = act.get("risk")
        args = json.dumps(act.get("args", {}))
        rationale = act.get("rationale", "")
        print(
            f"  [{aid}] {tool} (risk={risk}) args={args} -- {rationale}",
            file=sys.stderr,
        )
')
  if [ "$PENDING_COUNT" -eq 0 ]; then
    echo "run $RID is awaiting approval with no pending actions; exiting without submitting a decision."
    exit 0
  fi

  if [ -n "${DEMO_APPROVE+x}" ]; then
    CHOICE=$DEMO_APPROVE
  else
    printf "Enter comma-separated action IDs to approve, 'reject' to reject all, or press Enter/'cancel' to abort without deciding: " >&2
    read -r CHOICE || CHOICE=""
  fi

  CHOICE=$(printf '%s' "$CHOICE" | tr -d '[:space:]')
  if [ -z "$CHOICE" ] || [ "$CHOICE" = "cancel" ] || [ "$CHOICE" = "q" ]; then
    echo "cancelled: no decision submitted for run $RID."
    exit 0
  fi

  PAYLOAD=$(printf '%s' "$DETAIL" | python3 -c '
import json, sys
choice = sys.argv[1]
pending_ids = [a["id"] for a in (json.load(sys.stdin).get("pending_actions") or [])]
if choice == "reject":
    approved = []
    rejected = pending_ids
else:
    approved = [item for item in choice.split(",") if item]
    unknown = [item for item in approved if item not in pending_ids]
    if unknown:
        bad = ", ".join(unknown)
        print(f"error: unknown pending action id(s): {bad}", file=sys.stderr)
        sys.exit(2)
    rejected = [pid for pid in pending_ids if pid not in approved]
print(json.dumps({"approved": approved, "rejected": rejected, "comment": "explicit reviewer decision"}))
' "$CHOICE")

  echo ">> submitting decision as alice: $PAYLOAD"
  api_request POST "/runs/$RID/decision" "${AP[@]}" -d "$PAYLOAD" >/dev/null
  echo
  FINAL=$(poll_until_settled "$RID")
  FINAL_STATUS=$(printf '%s' "$FINAL" | json_field status)
  if [ "$FINAL_STATUS" = "failed" ]; then
    ERR=$(printf '%s' "$FINAL" | json_field error)
    echo "error: run $RID failed after approval${ERR:+: $ERR}" >&2
    exit 1
  fi
elif [ "$STATUS" = "failed" ]; then
  ERR=$(printf '%s' "$DETAIL" | json_field error)
  echo "error: run $RID failed${ERR:+: $ERR}" >&2
  exit 1
else
  echo "run $RID ended with status: $STATUS"
  exit 1
fi

echo
api_request GET "/runs/$RID/audit" "${OP[@]}" | python3 -m json.tool | grep -E '"event"|"actor"' || true
api_request GET "/audit/verify" "${OP[@]}"
echo
