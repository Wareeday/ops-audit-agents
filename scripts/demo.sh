#!/usr/bin/env bash
# Usage: scripts/demo.sh   (API on :8080). Operator "olivia" files the task; approver "alice" approves.
set -euo pipefail
API=${API:-http://localhost:8080}
OP=(-H "x-api-key: ${OPERATOR_API_KEY:-dev-operator-key}" -H "x-user: olivia" -H "content-type: application/json")
AP=(-H "x-api-key: ${APPROVER_API_KEY:-dev-approver-key}" -H "x-user: alice" -H "content-type: application/json")

RID=$(curl -s "${OP[@]}" -X POST $API/runs -d '{"task":"The payments service has a high error rate. Investigate and fix."}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["run_id"])')
echo "run: $RID"
until [ "$(curl -s "${OP[@]}" $API/runs/$RID | python3 -c 'import sys,json;print(json.load(sys.stdin)["status"])')" != "running" ]; do sleep 2; done
curl -s "${OP[@]}" $API/runs/$RID | python3 -m json.tool | head -60
echo; echo ">> approving a1 as alice"
curl -s "${AP[@]}" -X POST $API/runs/$RID/decision -d '{"approved":["a1"],"comment":"approved during incident"}'
sleep 8
echo; curl -s "${OP[@]}" $API/runs/$RID/audit | python3 -m json.tool | grep -E '"event"|"actor"'
curl -s "${OP[@]}" $API/audit/verify
