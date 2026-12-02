"""The actual shared chat route: durable messages, replay, facts and cancellation."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from core.database import get_db
from core.security import get_current_user
from infra.llm.pi_client import PatientAgentError
from main import app
from models import Case, Message, TrainingAction, TrainingRecord
from modules.training.router import chat
from schemas import ChatMessageRequest
from tests.conftest import ensure_school, make_user


@pytest.fixture
def training(pg_session, monkeypatch):
    user = make_user(pg_session, school=ensure_school(pg_session))
    data = {
        "workflow": "clinical_reasoning",
        "patient_info": {"name": "患者", "age": 40, "gender": "女"},
        "present_illness": "从昨晚开始气短。",
        "roleplay": {"instructions": "说话急促，有些担心家里的孩子。", "thinking_level": "low"},
        "findings": [
            {"id": "symptom", "label": "昨晚开始气短", "obtainable_via": ["inquiry"]},
            {"id": "exam", "label": "隐藏检查答案", "obtainable_via": ["exam:测量"]},
        ],
        "initial": {"hidden_findings": ["symptom", "exam"]},
        "rubric": {"private": "教师评分答案"},
    }
    case = Case(name="患者回合", case_data=data)
    pg_session.add(case)
    pg_session.flush()
    record = TrainingRecord(
        user_id=user.id,
        case_id=case.id,
        workflow_id="clinical_reasoning",
        case_snapshot=data,
        runtime_state={},
        status="in_progress",
    )
    pg_session.add(record)
    pg_session.commit()
    before = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: pg_session
    app.dependency_overrides[get_current_user] = lambda: user
    monkeypatch.setattr(chat, "check_chat_limit", AsyncMock())
    monkeypatch.setattr(chat, "assert_within_budget", lambda *_: None)
    try:
        yield record, user, TestClient(app)
    finally:
        app.dependency_overrides = before


def reply(**extra):
    return {
        "reply": "昨晚开始气短，有些担心。",
        "disclosed_findings": [
            {"id": "symptom", "quote": "昨晚开始气短"},
            {"id": "exam", "quote": "气短"},  # Not patient-known, even with a real quote.
            {"id": "unknown", "quote": "担心"},
        ],
        **extra,
    }


@pytest.mark.parametrize("workflow", ["history_taking", "clinical_reasoning"])
def test_shared_route_commits_one_reply_and_replays_without_inference(pg_session, training, monkeypatch, workflow):
    record, _, client = training
    record.workflow_id = workflow
    pg_session.commit()
    calls = []

    async def run(**kwargs):
        assert not pg_session.in_transaction(), "No ORM transaction may span inference"
        calls.append(kwargs)
        return reply()

    monkeypatch.setattr(app.state, "patient_agent", SimpleNamespace(run=run), raising=False)
    body = {"content": "什么时候开始不舒服？", "request_id": "shared-turn"}
    response = client.post(f"/api/chat/{record.id}/message", json=body)
    assert response.status_code == 200, response.text
    repeated = client.post(f"/api/chat/{record.id}/message", json=body)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["operation"]["replayed"] is True
    assert len(calls) == 1
    assert calls[0]["thinking_level"] == "low"
    assert "教师评分答案" not in calls[0]["system_prompt"]
    assert "隐藏检查答案" not in calls[0]["system_prompt"]
    assert pg_session.query(Message).filter_by(record_id=record.id).count() == 2
    pg_session.refresh(record)
    evidence = (record.runtime_state or {}).get("clinical_reasoning", {}).get("evidence", [])
    if workflow == "clinical_reasoning":
        assert [item["finding_id"] for item in evidence] == ["symptom"]
        assert evidence[0]["message_id"] == response.json()["operation"]["patient_message_id"]
    else:
        assert evidence == []
    conflict = client.post(f"/api/chat/{record.id}/message", json={**body, "content": "改变同一个请求"})
    assert conflict.status_code == 409


def test_runtime_failure_keeps_student_and_failed_replay_is_not_a_new_call(pg_session, training, monkeypatch):
    record, _, client = training
    agent = SimpleNamespace(run=AsyncMock(side_effect=PatientAgentError("model_not_found")))
    monkeypatch.setattr(app.state, "patient_agent", agent, raising=False)
    body = {"content": "你好", "request_id": "failed-turn"}
    first = client.post(f"/api/chat/{record.id}/message", json=body)
    again = client.post(f"/api/chat/{record.id}/message", json=body)
    assert first.status_code == 503
    assert again.status_code == 409
    assert first.json()["detail"]["code"] == again.json()["detail"]["code"] == "chat.model_not_found"
    assert pg_session.query(Message).filter_by(record_id=record.id, role="student").count() == 1
    assert pg_session.query(Message).filter_by(record_id=record.id, role="patient").count() == 0
    assert agent.run.await_count == 1


def test_all_history_is_available_and_resumed_input_is_not_duplicated(pg_session, training, monkeypatch):
    record, _, client = training
    start = datetime.now(UTC) - timedelta(minutes=4)
    for index in range(130):
        pg_session.add(
            Message(
                record_id=record.id,
                role="student" if index % 2 == 0 else "patient",
                content=f"第{index}句" + "病例历史" * 20,
                created_at=start + timedelta(seconds=index),
            )
        )
    pg_session.flush()
    from modules.training.turns import begin_turn

    claim = begin_turn(pg_session, record=record, request_id="resume", content="本轮发言")
    action = pg_session.get(TrainingAction, claim.turn_id)
    action.result = {**action.result, "started_at": (datetime.now(UTC) - timedelta(minutes=10)).isoformat()}
    pg_session.commit()
    agent = SimpleNamespace(run=AsyncMock(return_value=reply()))
    monkeypatch.setattr(app.state, "patient_agent", agent, raising=False)
    response = client.post(f"/api/chat/{record.id}/message", json={"content": "本轮发言", "request_id": "resume"})
    assert response.status_code == 200, response.text
    history = agent.run.call_args.kwargs["messages"]
    assert len(history) == 131
    assert history[0]["content"].startswith("第0句")
    assert sum(message["content"] == "本轮发言" for message in history) == 1


def test_patient_reply_and_disclosed_fact_roll_back_together(pg_session, training, monkeypatch):
    record, _, client = training
    from modules.training import patient_turn

    def broken_patch(*_args, **_kwargs):
        raise RuntimeError("Cannot save evidence")

    monkeypatch.setattr(patient_turn, "patch_runtime_state", broken_patch)
    monkeypatch.setattr(app.state, "patient_agent", SimpleNamespace(run=AsyncMock(return_value=reply())), raising=False)
    response = client.post(f"/api/chat/{record.id}/message", json={"content": "哪里不舒服", "request_id": "atomic"})
    assert response.status_code == 503
    assert pg_session.query(Message).filter_by(record_id=record.id, role="patient").count() == 0
    assert pg_session.query(Message).filter_by(record_id=record.id, role="student").count() == 1
    assert pg_session.query(TrainingAction).filter_by(record_id=record.id).one().result["status"] == "failed"


@pytest.mark.asyncio
async def test_http_disconnect_cancels_agent_and_preserves_student(pg_session, training, monkeypatch):
    record, user, _ = training
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def run(**_kwargs):
        started.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    async def receive():
        await started.wait()
        return {"type": "http.disconnect"}

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(patient_agent=SimpleNamespace(run=run))), receive=receive
    )
    with pytest.raises(HTTPException) as problem:
        await chat.send_message(
            record.id, ChatMessageRequest(content="你好", request_id="cancel"), request, user, pg_session
        )
    assert problem.value.status_code == 499
    assert cancelled.is_set()
    assert pg_session.query(Message).filter_by(record_id=record.id, role="student").count() == 1
    assert pg_session.query(Message).filter_by(record_id=record.id, role="patient").count() == 0
    assert (
        pg_session.query(TrainingAction).filter_by(record_id=record.id).one().result["error_code"]
        == "chat.turn_cancelled"
    )
