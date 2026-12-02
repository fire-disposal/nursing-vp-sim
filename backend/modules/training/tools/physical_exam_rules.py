"""病例明确声明的查体操作与原样结果；不补正常值、不推演生理变化。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from core.exceptions import ValidationError

_LEGACY_OPS = {
    "temp": ("体温", "°C", "vital_signs.temperature"),
    "hr": ("心率", "次/分", "vital_signs.heart_rate"),
    "bp": ("血压", "mmHg", "vital_signs.blood_pressure"),
    "rr": ("呼吸频率", "次/分", "vital_signs.respiratory_rate"),
    "spo2": ("血氧饱和度", "%", "vital_signs.spo2"),
    "skin": ("皮肤检查", "", "skin"),
    "pain": ("NRS疼痛评分", "/10", "pain_score"),
}


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _config(case_data: Mapping[str, Any]) -> Mapping[str, Any]:
    declaration = _mapping(_mapping(case_data.get("activities")).get("physical_exam"))
    return _mapping(declaration.get("config"))


def _source_value(config: Mapping[str, Any], path: str) -> Any:
    value: Any = config
    for key in path.split("."):
        if not isinstance(value, Mapping) or key not in value:
            return None
        value = value[key]
    return value


def _display_value(raw: Any) -> str | None:
    if isinstance(raw, str):
        return raw if raw.strip() else None
    if isinstance(raw, (int, float)):
        return str(raw)
    if isinstance(raw, Mapping):
        parts = [f"{key}：{value}" for key, item in raw.items() if (value := _display_value(item)) is not None]
        return "；".join(parts) or None
    if isinstance(raw, list):
        return "；".join(value for item in raw if (value := _display_value(item)) is not None) or None
    return None


def _operations(case_data: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    config = _config(case_data)
    groups = config.get("groups")
    definitions: list[tuple[str, str, str, str]] = []
    if isinstance(groups, list) and groups:
        for group in groups:
            ops = _mapping(group).get("ops")
            if not isinstance(ops, list):
                continue
            for op in ops:
                item = _mapping(op)
                op_id, source = item.get("id"), item.get("source")
                if isinstance(op_id, str) and op_id and isinstance(source, str) and source:
                    definitions.append((op_id, str(item.get("label") or op_id), str(item.get("unit") or ""), source))
    else:
        definitions = [(op_id, label, unit, source) for op_id, (label, unit, source) in _LEGACY_OPS.items()]

    operations = {}
    for op_id, label, unit, source in definitions:
        raw = _source_value(config, source)
        if source == "pain_score" and raw is None:
            raw = _source_value(config, "vital_signs.pain_score")
        value = _display_value(raw)
        if value is not None:
            operations[op_id] = {"type": op_id, "label": label, "value": value, "unit": unit}
    return operations


def available_operations(case_data: Mapping[str, Any]) -> list[dict[str, str]]:
    """可执行操作的公开目录；只给操作 id 与名称，不提前给出结果。"""
    return [{"id": op_id, "label": result["label"]} for op_id, result in _operations(case_data).items()]


def handle_operation(op_type: str, case_data: Mapping[str, Any]) -> dict[str, str]:
    """从同一目录取得本病例明确声明的结果；范围字符串保持原样。"""
    result = _operations(case_data).get(op_type)
    if result is None:
        raise ValidationError(detail=f"本病例未提供该检查结果: {op_type}")
    return result
