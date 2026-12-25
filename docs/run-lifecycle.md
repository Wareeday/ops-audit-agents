# Run lifecycle

A run has one status, stored in the `runs` table and returned by `GET /runs` and `GET /runs/{run_id}`. The API sets it in `app/main.py`; the workflow behind it is in `app/graph.py`.

```mermaid
stateDiagram-v2
    [*] --> running: POST /runs (operator)
    running --> awaiting_approval: an action needs approval
    running --> completed: workflow finishes without needing approval
    awaiting_approval --> running: POST /runs/{run_id}/decision (approver)
    running --> completed: workflow finishes after the decision
    running --> failed: the workflow raises an error
    completed --> [*]
    failed --> [*]
```

| Status | Meaning | Leaves this status when |
|---|---|---|
| `running` | The workflow is working in a background task. `POST /runs` and an accepted decision both return `202` with this status. | The workflow pauses, finishes or raises an error. |
| `awaiting_approval` | The workflow paused at the approval step. `GET /runs/{run_id}` lists the waiting actions in `pending_actions`. | An approver sends a decision. |
| `completed` | The workflow reached its end. | Terminal. |
| `failed` | The workflow raised an error. The message is in `error`, and a `run_failed` event is added to the audit trail. | Terminal. |

The status is updated only by the API's background task and the decision endpoint. If the API process stops while a run is `running`, nothing picks the run up again and it stays `running`.

## Paths through the workflow

Every run goes through triage, investigation and the risk gate, and ends with the auditor's report unless an error stops it. The risk gate decides what happens in between:

| Proposed actions | Path | Statuses |
|---|---|---|
| At least one write or destructive action that policy allows | approval, execute, auditor | `running`, `awaiting_approval`, `running`, `completed` |
| Allowed read-only actions, none waiting for approval | execute, auditor | `running`, `completed` |
| None, or all rejected by policy | auditor | `running`, `completed` |

## Decisions

`POST /runs/{run_id}/decision` takes `approved` and `rejected` action ids and a `comment`. A waiting action is approved only if its id is in `approved` and not in `rejected`. Every other waiting action is rejected, and the comment is then required: without it the API returns `422` and the run keeps waiting. Rejecting everything does not fail the run; it continues to `completed`.

The request is refused, and the run does not change, in these cases:

| Response | Reason |
|---|---|
| `401` | The API key is not valid. |
| `403` | The key is not an approver key, or `X-User` is the user who created the run. |
| `404` | The run does not exist. |
| `409` | The run is not `awaiting_approval`, for example because a decision was already accepted. |

## Action statuses

Each entry in `actions` has its own status, separate from the run status.

| Action status | Meaning |
|---|---|
| `pending_approval` | Waiting for an approver. |
| `approved` | Cleared by policy (read-only) or by an approver, not executed yet. |
| `rejected` | Refused by policy or not approved. It is not executed. |
| `executed` | The tool call returned. |
| `failed` | The tool call raised an error. The run itself can still reach `completed`. |
