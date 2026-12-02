"""退休评分条目只读保留，拼错的 ID 仍须明确报错。"""

import json
from copy import deepcopy
from pathlib import Path

from modules.cases.validator import validate_case

CASE_PATH = Path(__file__).resolve().parents[2] / "data/cases/asthma_exacerbation.json"


def test_actual_retired_rubric_reference_warns_without_changing_case():
    case = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    before = deepcopy(case)
    report = validate_case(case)
    assert report.ok(), report.errors
    assert any(
        issue.field == "blueprint.not_applicable_items[0]" and "nr_05" in issue.message for issue in report.warnings
    )
    assert case == before


def test_unknown_nursing_like_id_is_still_an_error():
    case = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    case["blueprint"]["not_applicable_items"] = ["nr_99"]
    report = validate_case(case)
    assert any(
        issue.field == "blueprint.not_applicable_items[0]" and "nr_99" in issue.message for issue in report.errors
    )
