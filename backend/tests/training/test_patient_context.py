from copy import deepcopy
from types import SimpleNamespace

from core.patient_roleplay import DEFAULT_ROLEPLAY_INSTRUCTIONS
from modules.training.patient_context import build_patient_context


def _context(case, state=None, history=(), student="现在感觉怎么样？"):
    return build_patient_context(case_snapshot=case, runtime_state=state, history=history, student_input=student)


def _clinical_case():
    return {
        "patient_info": {"name": "林女士", "age": 38, "gender": "女"},
        "personality": {"verbosity": "terse", "mood": "fearful"},
        "scenario": {"setting": "夜间急诊", "title": "教师诊断标题", "learner_brief": "学生任务答案"},
        "findings": [
            {"id": "visible", "label": "说话断续", "note": "教师初始解释"},
            {"id": "history", "label": "上周自行停药", "obtainable_via": ["inquiry:近期用药"], "note": "教师病因解释"},
            {"id": "exam", "label": "SpO2 89%", "obtainable_via": ["exam:测量血氧"], "note": "教师结果解释"},
        ],
        "initial": {"visible_findings": ["visible"], "hidden_findings": ["history", "exam"]},
        "objectives": {
            "must_act": [{"id": "act", "label": "调整体位", "action": "协助坐起"}],
            "must_communicate": [{"id": "comm", "cue": "沟通评分答案"}],
        },
        "rubric": {"anchors": ["评分锚点答案"]},
        "blueprint": {"clues": [{"significance": "蓝图教学解释"}]},
    }


def test_history_case_preserves_private_experiences_without_teaching_payload():
    case = {
        "patient_info": {"name": "周先生", "age": 0, "gender": "男", "portrait_states": {"neutral": "图片地址"}},
        "chief_complaint": "头痛两天",
        "personality": {"health_literacy": "low", "compliance": "resistant"},
        "communication_style": "简短、有顾虑",
        "deep_background": {"停药": "觉得好些就停药了"},
        "required_inquiries": ["标准问诊清单"],
        "example_dialogues": [{"question": "教学问题", "answer": "教学示范答案"}],
        "activities": {"quiz": {"correct_answer": "教师正确答案"}},
    }
    result = _context(case)
    for fact in ("周先生", '"age": 0', "头痛两天", "low", "resistant", "简短、有顾虑", "觉得好些就停药了"):
        assert fact in result.system_prompt
    for excluded in ("图片地址", "标准问诊清单", "教学示范答案", "教师正确答案", "无已知过敏史", "无长期用药"):
        assert excluded not in result.system_prompt
    assert result.disclosable_finding_ids == frozenset()


def test_plain_text_background_and_personality_are_not_silently_dropped():
    result = _context({"personality": "不习惯主动麻烦别人。", "deep_background": "女儿出差了，家中只有自己。"})
    assert "不习惯主动麻烦别人。" in result.system_prompt
    assert "女儿出差了，家中只有自己。" in result.system_prompt


def test_clinical_case_only_supplies_patient_known_facts_and_public_opening():
    result = _context(_clinical_case())
    assert result.disclosable_finding_ids == {"history"}
    for fact in ("夜间急诊", "terse", "fearful", "上周自行停药", "说话断续"):
        assert fact in result.system_prompt
    for excluded in ("89%", "教师", "学生任务答案", "沟通评分答案", "评分锚点答案", "蓝图教学解释", "协助坐起"):
        assert excluded not in result.system_prompt


def test_occurrences_enter_context_after_observation_without_clinical_notes():
    case = _clinical_case()
    state = {
        "clinical_reasoning": {
            "evidence": [
                {"finding_id": "exam", "label": "SpO2 89%", "source": "observation", "note": "教师结果解释"},
                {"finding_id": "history", "label": "上周自行停药", "source": "patient", "note": "教师病因解释"},
            ],
            "completed_objectives": ["act"],
            "communicated_objectives": ["comm"],
        },
    }
    result = _context(case, state)
    assert "89%" in result.system_prompt
    assert "协助坐起" in result.system_prompt
    assert "patient_already_said" in result.system_prompt
    assert "learner_observed" in result.system_prompt
    assert "教师" not in result.system_prompt
    assert "沟通评分答案" not in result.system_prompt


def test_legacy_scene_does_not_expose_unmeasured_vitals_or_result_interpretation():
    case = {"scene": {"environment": {"type": "ward"}, "vitals": {"spo2": 81}}}
    state = {
        "scene": {"patient": {"position": "sitting"}, "vitals": {"spo2": 82}},
        "exam_results": [{"type": "spo2", "label": "血氧", "value": "93", "unit": "%", "interpretation": "教师解读"}],
    }
    result = _context(case, state)
    for fact in ("ward", "sitting", "93", "血氧"):
        assert fact in result.system_prompt
    for excluded in ("81", "82", "教师解读"):
        assert excluded not in result.system_prompt


def test_full_history_and_current_input_keep_their_original_text():
    history: list[SimpleNamespace | dict[str, str]] = [
        SimpleNamespace(role="student" if index % 2 == 0 else "patient", content=f"  原文第{index}条\n")
        for index in range(142)
    ]
    history.extend(
        [
            {"role": "system", "content": "内部日志不提升成患者话语"},
            {"role": "tool", "content": "工具原始结果"},
            {"role": "assistant", "content": "映射后的既有原文"},
        ]
    )
    result = _context({}, history=history, student="  我再确认一下。\n")
    assert len(result.messages) == 144
    assert result.messages[0] == {"role": "user", "content": "  原文第0条\n"}
    assert result.messages[141] == {"role": "assistant", "content": "  原文第141条\n"}
    assert result.messages[-1] == {"role": "user", "content": "  我再确认一下。\n"}
    assert all(row["role"] in {"user", "assistant"} for row in result.messages)


def test_builder_is_deterministic_and_does_not_change_inputs():
    case = _clinical_case()
    state = {"clinical_reasoning": {"evidence": [], "completed_objectives": []}}
    history = [{"role": "student", "content": "原文"}]
    before = deepcopy((case, state, history))
    assert _context(case, state, history) == _context(case, state, history)
    assert (case, state, history) == before


def test_default_roleplay_is_one_editable_section_separate_from_facts():
    result = _context(_clinical_case())
    assert result.system_prompt.count(DEFAULT_ROLEPLAY_INSTRUCTIONS) == 1
    assert result.thinking_level == "off"
    assert result.system_prompt.index("## 本病例的扮演方式") < result.system_prompt.index("## 病例提供的患者背景")


def test_case_roleplay_replaces_default_style_and_passes_thinking_to_runtime():
    case = _clinical_case()
    case["roleplay"] = {"instructions": "这位患者喜欢用生活中的小故事说明自己的顾虑。", "thinking_level": "high"}
    result = _context(case)
    assert case["roleplay"]["instructions"] in result.system_prompt
    assert DEFAULT_ROLEPLAY_INSTRUCTIONS not in result.system_prompt
    assert "terse" in result.system_prompt  # 原始人物信息保留，不再推导情绪分数。
    assert "上周自行停药" in result.system_prompt
    assert "high" not in result.system_prompt  # 思考力度是模型参数，不是要展示或复述的内容。
    assert result.thinking_level == "high"
    assert result.messages == [{"role": "user", "content": "现在感觉怎么样？"}]
