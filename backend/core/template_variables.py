"""Typed variable contracts for all prompt templates.

Each TypedDict defines the exact kwargs expected by the corresponding
prompt constant.  Use these for IDE autocomplete, mypy/pyright checking,
and documentation — the runtime enforcement is handled by render_template()'s
built-in RuntimeError on missing variables.

Usage:
    from core.template_variables import ScoringSystemVars
    from modules.training.prompts.scoring import SCORING_SYSTEM
    from core.template import render_template

    kwargs: ScoringSystemVars = { ... }
    result = render_template(SCORING_SYSTEM, **kwargs)
"""

from typing import TypedDict

# ── Training: Scoring ──


class ScoringSystemVars(TypedDict):
    scoring_criteria: str
    required_inquiries: str
    scoring_json_schema: str
    #: 教学蓝图派生的任务边界；蓝图缺失时为占位说明
    task_boundary: str
    #: 已记录动作与已提交产物：评分证据的一部分（此前只注册、未送达模型）
    exam_results: str
    nursing_record: str


class ScoringUserVars(TypedDict):
    conversation_text: str
    exam_results: str
    nursing_record: str


class ScoringFeedbackSystemVars(TypedDict):
    scoring_criteria: str
    scoring_result: str  # JSON string of the scoring output
    required_inquiries: str
    task_boundary: str


class ScoringFeedbackUserVars(TypedDict):
    conversation_text: str
    partial_json: str
    exam_results: str
    nursing_record: str


class ScoringRetryUserVars(TypedDict):
    conversation_text: str
    validation_errors: str
    partial_json: str


class FeedbackRetryUserVars(TypedDict):
    missing: str
    partial_json: str


# ── Case Generation ──


class CaseGenerationUserVars(TypedDict):
    description: str
    field_instruction: str
    reference_material: str


def validate_all_templates() -> list[str]:
    """Validate all known templates against their TypedDict contracts.

    Returns a list of warning messages (empty = all clean).  Call once at
    startup so placeholder mismatches are caught on deploy, not at runtime.
    """
    from core.template import validate_template_vars
    from modules.cases.prompts import CASE_GENERATION_CORE, CASE_GENERATION_DERIVATIVE
    from modules.training.prompts.scoring import (
        FEEDBACK_RETRY_USER,
        SCORING_FEEDBACK_SYSTEM,
        SCORING_FEEDBACK_USER,
        SCORING_RETRY_USER,
        SCORING_SYSTEM,
        SCORING_USER,
    )

    checks: list[tuple[str, str, frozenset[str]]] = [
        ("SCORING_SYSTEM", SCORING_SYSTEM, frozenset(ScoringSystemVars.__annotations__.keys())),
        ("SCORING_USER", SCORING_USER, frozenset(ScoringUserVars.__annotations__.keys())),
        (
            "SCORING_FEEDBACK_SYSTEM",
            SCORING_FEEDBACK_SYSTEM,
            frozenset(ScoringFeedbackSystemVars.__annotations__.keys()),
        ),
        ("SCORING_FEEDBACK_USER", SCORING_FEEDBACK_USER, frozenset(ScoringFeedbackUserVars.__annotations__.keys())),
        ("SCORING_RETRY_USER", SCORING_RETRY_USER, frozenset(ScoringRetryUserVars.__annotations__.keys())),
        ("FEEDBACK_RETRY_USER", FEEDBACK_RETRY_USER, frozenset(FeedbackRetryUserVars.__annotations__.keys())),
        (
            "CASE_GENERATION_CORE",
            CASE_GENERATION_CORE,
            frozenset(CaseGenerationUserVars.__annotations__.keys()),
        ),
        (
            "CASE_GENERATION_DERIVATIVE",
            CASE_GENERATION_DERIVATIVE,
            frozenset(CaseGenerationUserVars.__annotations__.keys()),
        ),
    ]

    warnings: list[str] = []
    for name, template, allowed in checks:
        unknown = validate_template_vars(template, allowed)
        if unknown:
            warnings.append(f"{name}: unknown placeholders {unknown}")
    return warnings
