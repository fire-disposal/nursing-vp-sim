"""病例作者能逐步保存；发布只校验实际声明的运行内容。"""

from copy import deepcopy

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from core.patient_roleplay import DEFAULT_ROLEPLAY_INSTRUCTIONS, DEFAULT_THINKING_LEVEL
from core.security import get_current_user
from models import User
from modules.cases.router import router
from modules.cases.service import _personality_label
from modules.cases.validator import validate_case
from schemas.case_schema import validate_case_data


def _case() -> dict:
    return {
        "name": "术后第一次下床",
        "workflow": "clinical_reasoning",
        "patient_info": {"name": "林女士", "age": 40, "gender": "女"},
        "scenario": {"title": "术后第一次下床", "setting": "外科病房", "summary": "患者担心活动时疼痛。"},
        "deep_background": "第一次住院，家属今天还没来。",
        "personality": "说话简短，会先观察对方是否有耐心。",
        "roleplay": {"instructions": "面对耐心解释时愿意多说一点自己的顾虑。", "thinking_level": "low"},
    }


def test_minimal_roleplay_case_needs_no_findings_objectives_or_rubric():
    case = _case()
    assert validate_case_data(case, strict=True) == case
    report = validate_case(case)
    assert report.ok(), report.errors
    assert not any(
        issue.field in {"initial", "findings", "objectives", "rubric", "progression"} for issue in report.issues
    )
    assert _personality_label(case["personality"]) == case["personality"]


def test_draft_can_save_before_scenario_is_written_but_cannot_publish():
    draft = {"name": "待补充病例", "workflow": "clinical_reasoning", "scenario": {"title": "待补充病例"}}
    assert validate_case_data(draft, strict=True) == draft
    fields = {issue.field for issue in validate_case(draft).errors}
    assert fields == {"scenario.setting", "scenario.summary"}


def test_declared_finding_requires_explicit_visibility_and_retrieval_route():
    case = _case()
    case["findings"] = [{"id": "f.pain", "label": "活动时伤口疼痛", "kind": "history", "obtainable_via": []}]
    assert any(issue.field == "initial" for issue in validate_case(case).errors)
    case["initial"] = {"visible_findings": [], "hidden_findings": ["f.pain"]}
    assert any(issue.field == "findings[0].obtainable_via" for issue in validate_case(case).errors)
    case["findings"][0]["obtainable_via"] = ["inquiry:疼痛体验"]
    assert validate_case(case).ok()


def test_only_declared_actions_and_rubric_references_are_checked():
    case = _case()
    case["objectives"] = {"must_act": [{"id": "a.sit", "label": "协助坐起", "action": "协助患者坐起"}]}
    assert validate_case(case).ok()
    case["rubric"] = {
        "anchors": [{"id": "r.sit", "label": "协助坐起", "rule": "action_taken", "weight": 1, "objectives": ["a.sit"]}]
    }
    assert validate_case(case).ok()
    case["rubric"]["anchors"][0]["objectives"] = ["a.missing"]
    assert any(issue.field == "rubric.anchors[0].objectives[0]" for issue in validate_case(case).errors)


def test_roleplay_level_and_workflow_declarations_are_validated_on_save():
    case = _case()
    case["roleplay"]["thinking_level"] = "maximum"
    with pytest.raises(ValidationError, match="thinking_level"):
        validate_case_data(case, strict=True)
    case = _case()
    case["workflow"] = "history_taking"
    with pytest.raises(ValidationError, match="history_taking 不消费"):
        validate_case_data(case, strict=True)


def test_old_background_objects_and_advanced_content_survive_roundtrip():
    case = _case()
    case["workflow"] = "history_taking"
    del case["scenario"]
    case["personality"] = {"verbosity": "terse", "custom_detail": "先顾虑费用"}
    case["deep_background"] = {"职业": "店员", "顾虑": "怕请假影响收入"}
    case["activities"] = {"nursing_record": {"config": {"hints": ["旧提示"]}}, "quiz": {"config": {"questions": []}}}
    case["completion"] = {"required_artifacts": ["nursing_record"]}
    case["custom_author_note"] = {"revision": 3}
    before = deepcopy(case)
    assert validate_case_data(case, strict=True) == before
    assert case == before
    report = validate_case(case)
    assert not any(issue.field.startswith(("activities", "completion")) for issue in report.errors)


def test_roleplay_defaults_route_uses_shared_preset_and_case_manage_permission(monkeypatch):
    import core.audit

    app = FastAPI()
    app.include_router(router)
    user = User(id=1, username="author", password_hash="x", is_superadmin=False)
    user.set_permissions_cache({"case_manage"})
    app.dependency_overrides[get_current_user] = lambda: user
    monkeypatch.setattr(core.audit, "record_detached", lambda *args, **kwargs: None)
    with TestClient(app) as client:
        response = client.get("/api/cases/roleplay-defaults")
        assert response.status_code == 200
        assert response.json() == {
            "instructions": DEFAULT_ROLEPLAY_INSTRUCTIONS,
            "thinking_level": DEFAULT_THINKING_LEVEL,
        }
        user.set_permissions_cache(set())
        assert client.get("/api/cases/roleplay-defaults").status_code == 403
