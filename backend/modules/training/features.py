"""学生可见的问诊进度开关；患者表达由病例角色设定控制。"""

from __future__ import annotations

from collections.abc import Mapping

#: 内置特性键（不在 ACTIVITY_IDS 里，前端也不再为它们渲染面板开关）
BUILTIN_FEATURES: tuple[str, ...] = ("inquiry_progress",)


def _overrides(overrides: Mapping[str, object] | None) -> Mapping[str, object]:
    return overrides if isinstance(overrides, Mapping) else {}


def resolve_builtin_features(overrides: Mapping[str, object] | None = None) -> dict[str, bool]:
    """内置特性的开关投影：显式布尔值生效，其余默认开启。"""
    src = _overrides(overrides)
    resolved: dict[str, bool] = {}
    for key in BUILTIN_FEATURES:
        value = src.get(key)
        resolved[key] = value if isinstance(value, bool) else True
    return resolved
