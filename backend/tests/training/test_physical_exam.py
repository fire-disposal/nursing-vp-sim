import asyncio
from copy import deepcopy
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from core.exceptions import ValidationError
from modules.training.tools.physical_exam import PhysicalExamHandler
from modules.training.tools.physical_exam_rules import available_operations, handle_operation

if TYPE_CHECKING:
    from modules.training.tools.base import ToolContext


def _case(config):
    return {"activities": {"physical_exam": {"config": config}}}


def test_undeclared_or_empty_results_never_become_default_measurements():
    case = _case({"vital_signs": {"temperature": "", "heart_rate": None}})
    case["patient_info"] = {"age": 8, "vitals_age_group": "pediatric"}
    case["scene"] = {"vitals": {"hr": 125, "spo2": 91}}
    assert available_operations(case) == []
    for op_type in ("temp", "hr", "spo2", "skin", "pain", "unknown"):
        with pytest.raises(ValidationError):
            handle_operation(op_type, case)


def test_declared_ranges_and_all_skin_findings_are_preserved():
    case = _case(
        {
            "vital_signs": {"temperature": "38.5-39.2", "blood_pressure": "110/70-130/85", "pain_score": "4-6"},
            "skin": {"左手": "干燥", "右足": "红肿"},
        }
    )
    assert handle_operation("temp", case) == {"type": "temp", "label": "体温", "value": "38.5-39.2", "unit": "°C"}
    assert handle_operation("bp", case)["value"] == "110/70-130/85"
    assert handle_operation("pain", case)["value"] == "4-6"
    assert handle_operation("skin", case)["value"] == "左手：干燥；右足：红肿"
    assert {item["id"] for item in available_operations(case)} == {"temp", "bp", "pain", "skin"}


def test_zero_is_a_declared_value_and_top_level_pain_has_one_source():
    case = _case({"pain_score": 0, "vital_signs": {"pain_score": "8-9"}})
    assert available_operations(case) == [{"id": "pain", "label": "NRS疼痛评分"}]
    assert handle_operation("pain", case)["value"] == "0"


def test_custom_operations_use_their_explicit_config_source():
    case = _case(
        {
            "groups": [
                {
                    "ops": [
                        {"id": "glucose", "label": "查看血糖", "unit": "mmol/L", "source": "glucose.random"},
                        {"id": "temp", "label": "病例指定体温", "unit": "°C", "source": "readings.temperature"},
                        {"id": "missing", "label": "未配置结果", "source": "readings.absent"},
                        {"id": "implicit", "label": "没有显式来源"},
                    ]
                }
            ],
            "glucose": {"random": "9.8-12.5"},
            "readings": {"temperature": "36.8-37.2"},
            "vital_signs": {"temperature": "40.1"},
        }
    )
    assert available_operations(case) == [
        {"id": "glucose", "label": "查看血糖"},
        {"id": "temp", "label": "病例指定体温"},
    ]
    assert handle_operation("glucose", case)["value"] == "9.8-12.5"
    assert handle_operation("temp", case)["value"] == "36.8-37.2"
    with pytest.raises(ValidationError):
        handle_operation("missing", case)


def test_measurement_only_appends_observation_without_emotion_or_scene_side_effects():
    state = {"scene": {"vitals": {"temp": 36.5}}, "exam_results": [], "other_domain": {"unchanged": True}}
    before = deepcopy(state)
    record = SimpleNamespace(runtime_state=state)
    ctx = cast(
        "ToolContext", SimpleNamespace(record=record, case_data=_case({"vital_signs": {"temperature": "39.0-39.5"}}))
    )
    handler = PhysicalExamHandler()
    first = asyncio.run(handler.handle("measure", {"op_type": "temp"}, ctx))
    second = asyncio.run(handler.handle("measure", {"op_type": "temp"}, ctx))
    assert first.ok
    assert second.ok
    assert first.scene is None
    assert second.scene is None
    assert set(second.data) == {"op_type", "result", "all_results"}
    assert second.data["result"]["value"] == "39.0-39.5"
    assert len(record.runtime_state["exam_results"]) == 2  # 两次显式请求，不能凭同值猜成断线重试。
    assert record.runtime_state["scene"] == before["scene"]
    assert record.runtime_state["other_domain"] == before["other_domain"]
    assert state == before
