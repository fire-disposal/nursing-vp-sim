"""隐藏病例的详情、工具新结果及旧幂等回放使用同一身份边界。"""

import pytest
from fastapi.testclient import TestClient

from core.database import get_db
from core.security import get_current_user
from main import app
from models import Case, TrainingAction, TrainingRecord
from tests.conftest import ensure_school, make_user


@pytest.fixture
def session_client(pg_session):
    user = make_user(pg_session, school=ensure_school(pg_session))
    data = {
        "workflow": "clinical_reasoning",
        "scenario": {
            "title": "作者标题中的诊断答案",
            "summary": "作者摘要中的诊断答案",
            "setting": "普通病房",
            "learner_brief": "了解患者当下的情况",
        },
        "findings": [
            {"id": "visible", "label": "开场可见事实", "kind": "observation"},
            {"id": "exam", "label": "测量后得到的事实", "kind": "exam", "obtainable_via": ["exam:测量"]},
            {"id": "private", "label": "尚未获取的答案", "kind": "history", "obtainable_via": ["inquiry:询问"]},
        ],
        "initial": {"visible_findings": ["visible"], "hidden_findings": ["exam", "private"]},
        "objectives": {"must_act": [{"id": "record", "label": "记录结果", "requires_findings": ["exam"]}]},
    }
    case = Case(name="隐藏病例", case_data=data)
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
    try:
        yield record, data, TestClient(app)
    finally:
        app.dependency_overrides = before


@pytest.mark.parametrize("behavior", [{"mode": "blind_box"}, {"hide_case_info": True}])
def test_all_clinical_tool_responses_hide_identity_until_session_ends(pg_session, session_client, behavior):
    record, data, client = session_client
    record.practice_snapshot = {"behavior": behavior}
    pg_session.commit()
    for command, params in [("load", {}), ("observe", {"finding_id": "exam"}), ("act", {"objective_id": "record"})]:
        response = client.post(
            f"/api/training/{record.id}/tools",
            json={
                "cmd": f"clinical_judgment.{command}",
                "params": params,
                "idem_key": command,
            },
        )
        assert response.status_code == 200, response.text
        state = response.json()["data"]["state"]
        assert state["scenario"] == {
            "title": "训练现场",
            "summary": "",
            "setting": "普通病房",
            "learner_brief": "了解患者当下的情况",
        }
        assert "尚未获取的答案" not in response.text
        assert state["evidence"]
        if command != "load":
            assert "测量后得到的事实" in response.text
        detail = client.get(f"/api/training/records/{record.id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["hide_case_info"] is True
        assert detail.json()["conversation"]["scenario"]["summary"] == ""
    record.status = "completed"
    pg_session.commit()
    response = client.post(
        f"/api/training/{record.id}/tools", json={"cmd": "clinical_judgment.load", "idem_key": "review"}
    )
    assert response.json()["data"]["state"]["scenario"] == data["scenario"]


def test_hidden_legacy_action_replay_does_not_rewrite_or_expose_saved_identity(pg_session, session_client):
    record, data, client = session_client
    record.practice_snapshot = {"behavior": {"hide_case_info": True}}
    action = TrainingAction(
        record_id=record.id,
        request_id="legacy",
        kind="clinical_judgment",
        input={"finding_id": "exam"},
        result={
            "data": {
                "state": {
                    "scenario": data["scenario"],
                    "evidence": [{"finding_id": "exam", "label": "已获得的事实"}],
                }
            }
        },
    )
    pg_session.add(action)
    pg_session.commit()
    response = client.post(
        f"/api/training/{record.id}/tools",
        json={
            "cmd": "clinical_judgment.observe",
            "params": {"finding_id": "exam"},
            "idem_key": "legacy",
        },
    )
    assert response.status_code == 200, response.text
    state = response.json()["data"]["state"]
    assert state["scenario"]["title"] == "训练现场"
    assert state["scenario"]["summary"] == ""
    assert state["evidence"][0]["label"] == "已获得的事实"
    pg_session.refresh(action)
    assert action.result["data"]["state"]["scenario"] == data["scenario"]
