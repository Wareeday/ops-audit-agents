from unittest.mock import AsyncMock

import httpx
import pytest

from app import db
from app.config import get_settings
from app.main import app

ACTIONS = [{"id": "a1", "status": "pending_approval"}, {"id": "a2", "status": "pending_approval"}]


async def decide(monkeypatch, body):
    claim, drive = AsyncMock(return_value=True), AsyncMock()
    graph = AsyncMock()
    graph.aget_state.return_value.values = {"actions": ACTIONS}
    monkeypatch.setattr(db, "get_run", AsyncMock(return_value={"created_by": "olivia", "status": "awaiting_approval"}))
    monkeypatch.setattr(db, "claim_for_resume", claim)
    monkeypatch.setattr("app.main._drive", drive)
    monkeypatch.setattr(app.state, "pool", None, raising=False)
    monkeypatch.setattr(app.state, "graph", graph, raising=False)
    headers = {"x-api-key": get_settings().approver_api_key, "x-user": "alice"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        resp = await http.post("/runs/r1/decision", json=body, headers=headers)
    return resp, claim, drive


@pytest.mark.parametrize("body", [
    {"approved": ["a1"]},
    {"approved": ["a1", "a2"], "rejected": ["a2"]},
    {"rejected": ["a1", "a2"], "comment": "   "},
    {},
])
async def test_rejection_without_reason_is_refused_before_claim(monkeypatch, body):
    resp, claim, drive = await decide(monkeypatch, body)

    assert resp.status_code == 422
    assert "comment is required" in resp.json()["detail"]
    claim.assert_not_awaited()
    drive.assert_not_awaited()


@pytest.mark.parametrize("body", [
    {"approved": ["a1", "a2"]},
    {"approved": ["a1"], "comment": "no purge during the incident"},
])
async def test_full_approval_or_explained_rejection_is_accepted(monkeypatch, body):
    resp, claim, drive = await decide(monkeypatch, body)

    assert resp.status_code == 202
    claim.assert_awaited_once()
    # the resume payload carries the comment that graph.approval writes to the audit log
    assert drive.await_args.args[2].resume["comment"] == body.get("comment", "")
