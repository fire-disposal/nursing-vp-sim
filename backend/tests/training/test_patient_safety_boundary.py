"""外置患者规则边界的免费行为验证。"""

from types import SimpleNamespace

import pytest

from modules.training.patient_ai.safety import SafetyViolation, inspect_configured_patient_reply


def test_unconfigured_rules_leave_candidate_unchanged():
    assert inspect_configured_patient_reply("患者原话", SimpleNamespace()) is None


def test_configured_rules_receive_exact_candidate():
    seen = []
    violation = SafetyViolation("configured_rule")

    class Rules:
        def find_violation(self, reply):
            seen.append(reply)
            return violation

    assert inspect_configured_patient_reply("患者原话", SimpleNamespace(patient_safety_rules=Rules())) is violation
    assert seen == ["患者原话"]


def test_rule_service_failure_is_not_silently_allowed():
    class Rules:
        def find_violation(self, reply):
            raise RuntimeError("rule service failed")

    with pytest.raises(RuntimeError, match="rule service failed"):
        inspect_configured_patient_reply("患者原话", SimpleNamespace(patient_safety_rules=Rules()))
