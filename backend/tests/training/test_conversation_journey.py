"""真实 HTTP/PG 创作到复盘闭环；唯一模型调用由本地患者替身完成。"""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from core.database import get_db
from core.security import get_current_user
from main import app
from models import Message, Score, TrainingAction, TrainingRecord
from modules.training.router import chat, scoring
from tests.conftest import ensure_school, make_user


@pytest.mark.parametrize("with_dialogue", [True, False], ids=["dialogue-and-actions", "actions-only"])
def test_author_publish_practice_and_unscored_review(pg_session, monkeypatch, with_dialogue):
    school = ensure_school(pg_session)
    author = make_user(pg_session, school=school, personas=("teacher",))
    author.set_permissions_cache({"case_manage"})
    student = make_user(pg_session, school=school)
    student.set_permissions_cache({"training_access"})
    pg_session.commit()

    @asynccontextmanager
    async def shared_session():
        # /end 自开会话；测试中复用 pg_session 的事务连接，数据仍由真实端点写入。
        yield pg_session

    patient = SimpleNamespace(
        run=AsyncMock(
            return_value={
                "reply": "昨晚开始气短，现在有点担心。",
                "disclosed_findings": [{"id": "f.onset", "quote": "昨晚开始气短"}],
            }
        )
    )
    enqueue = AsyncMock(side_effect=AssertionError("没有评分标准，不应启动评分任务"))
    monkeypatch.setattr(app.state, "patient_agent", patient, raising=False)
    monkeypatch.setattr(chat, "check_chat_limit", AsyncMock())
    monkeypatch.setattr(chat, "assert_within_budget", lambda *_: None)
    monkeypatch.setattr(scoring, "db_session", shared_session)
    monkeypatch.setattr(scoring, "enqueue_scoring", enqueue)
    before = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: pg_session
    app.dependency_overrides[get_current_user] = lambda: author
    client = TestClient(app)
    try:
        draft = {
            "name": "床旁交流练习",
            "workflow": "clinical_reasoning",
            "scenario": {"title": "床旁交流练习"},
        }
        created = client.post("/api/cases", json={"case_data": draft, "is_open": True})
        assert created.status_code == 200, created.text
        case_id = created.json()["id"]
        assert created.json()["status"] == "draft"

        case_data = {
            **draft,
            "patient_info": {"name": "林女士", "age": 40, "gender": "女"},
            "personality": "说话简短，担心家里的孩子。",
            "deep_background": "孩子今天放学后需要自己回家。",
            "roleplay": {"instructions": "用患者自己的口吻表达当前的感受。", "thinking_level": "low"},
            "scenario": {
                "title": "床旁交流练习",
                "setting": "内科病房",
                "summary": "患者感到气短，请进行床旁评估。",
                "learner_brief": "了解患者当前情况，选择需要的评估和行动。",
            },
            "findings": [
                {"id": "f.onset", "label": "昨晚开始气短", "kind": "history", "obtainable_via": ["inquiry:发作时间"]},
                {"id": "f.spo2", "label": "SpO2 89%", "kind": "vital_sign", "obtainable_via": ["exam:测量血氧"]},
                {
                    "id": "f.unmeasured",
                    "label": "血糖 13.2 mmol/L",
                    "kind": "lab",
                    "obtainable_via": ["lab:调阅血糖结果"],
                    "note": "未获取的教师解释",
                },
            ],
            "initial": {"visible_findings": [], "hidden_findings": ["f.onset", "f.spo2", "f.unmeasured"]},
            "objectives": {
                "must_act": [
                    {"id": "a.sit", "label": "协助坐起", "action": "协助患者坐起", "requires_findings": ["f.spo2"]}
                ]
            },
        }
        updated = client.put(f"/api/cases/{case_id}", json={"case_data": case_data})
        assert updated.status_code == 200, updated.text
        published = client.post(f"/api/cases/{case_id}/publish")
        assert published.status_code == 200, published.text
        assert published.json()["report"]["publishable"] is True
        assert published.json()["case"]["status"] == "published"

        app.dependency_overrides[get_current_user] = lambda: student
        started = client.post("/api/training/start", json={"case_id": case_id})
        assert started.status_code == 200, started.text
        record_id = started.json()["record_id"]
        opening = client.get(f"/api/training/records/{record_id}")
        assert opening.status_code == 200, opening.text
        assert "89%" not in opening.text
        assert "13.2" not in opening.text
        assert "未获取的教师解释" not in opening.text
        assert opening.json()["conversation_events"] == []
        assert "测量血氧" in opening.text
        assert "协助坐起" not in str(opening.json()["conversation"]["actions"])

        if with_dialogue:
            response = client.post(
                f"/api/chat/{record_id}/message",
                json={"content": "什么时候开始不舒服？", "request_id": "journey-patient-turn"},
            )
            assert response.status_code == 200, response.text
            assert response.json()["content"] == "昨晚开始气短，现在有点担心。"
            prompt = patient.run.call_args.kwargs["system_prompt"]
            assert "89%" not in prompt
            assert "13.2" not in prompt
            assert patient.run.call_args.kwargs["thinking_level"] == "low"

        observed = client.post(
            f"/api/training/{record_id}/tools",
            json={
                "cmd": "clinical_judgment.observe",
                "params": {"finding_id": "f.spo2"},
                "idem_key": "journey-observe",
            },
        )
        assert observed.status_code == 200, observed.text
        assert observed.json()["ok"] is True
        assert "89%" in observed.text
        assert "13.2" not in observed.text
        acted = client.post(
            f"/api/training/{record_id}/tools",
            json={
                "cmd": "clinical_judgment.act",
                "params": {"objective_id": "a.sit"},
                "idem_key": "journey-act",
                "revision": observed.json()["revision"],
            },
        )
        assert acted.status_code == 200, acted.text
        assert acted.json()["ok"] is True
        assert "13.2" not in acted.text

        ended = client.post(f"/api/training/{record_id}/end")
        assert ended.status_code == 200, ended.text
        assert ended.json()["record_status"] == "completed"
        assert ended.json()["scoring_status"] is None
        assert "未配置评分标准" in ended.json()["message"]
        enqueue.assert_not_called()
        assert patient.run.await_count == int(with_dialogue)

        pg_session.expire_all()
        review = client.get(f"/api/training/records/{record_id}")
        assert review.status_code == 200, review.text
        detail = review.json()
        assert detail["status"] == "completed"
        assert detail["scoring_status"] is None
        assert detail["score"] is None
        assert "未配置评分标准" in detail["scoring_error"]
        assert "13.2" not in review.text
        assert "未获取的教师解释" not in review.text
        assert [(event["kind"], event["target_id"], event["label"]) for event in detail["conversation_events"]] == [
            ("observe", "f.spo2", "SpO2 89%"),
            ("act", "a.sit", "协助坐起"),
        ]
        actions = (
            pg_session.query(TrainingAction)
            .filter_by(record_id=record_id, kind="clinical_judgment")
            .order_by(TrainingAction.created_at, TrainingAction.id)
            .all()
        )
        assert [event["id"] for event in detail["conversation_events"]] == [action.id for action in actions]
        assert all(event["created_at"] for event in detail["conversation_events"])
        record = pg_session.get(TrainingRecord, record_id)
        assert record is not None
        assert record.case_snapshot["roleplay"] == case_data["roleplay"]
        assert record.rubric_snapshot["raw_max"] == 0
        assert pg_session.query(Score).filter_by(record_id=record_id).count() == 0
        assert pg_session.query(Message).filter_by(record_id=record_id, role="student").count() == int(with_dialogue)
    finally:
        client.close()
        app.dependency_overrides = before
