"""A hot binding must observe DB profile edits without a process restart."""

from types import SimpleNamespace
from unittest.mock import Mock

from infra.llm.data import LLMDataService
from infra.llm.router import ProfileRouter


def profile(profile_id, **fields):
    return SimpleNamespace(id=profile_id, monthly_cost_limit=0, **fields)


def test_active_binding_is_refreshed_before_selection(monkeypatch):
    router = ProfileRouter()
    stale = profile(1, status="active")
    disabled = profile(1, status="disabled")
    backup = profile(2, status="active")
    router._profiles = {1: stale, 2: backup}
    router._bindings = {"patient_turn": stale}
    get_profile = Mock(return_value=disabled)
    monkeypatch.setattr(LLMDataService, "get_profile", get_profile)
    monkeypatch.setattr("infra.llm.router._time.monotonic", lambda: 100.0)

    assert router.select("patient_turn") is backup
    get_profile.assert_called_once_with(1)
    assert router._profiles[1] is disabled


def test_refreshed_binding_uses_new_model_and_keeps_refresh_interval(monkeypatch):
    router = ProfileRouter()
    stale = profile(1, status="active", model_override="old-model")
    fresh = profile(1, status="active", model_override="new-model")
    router._profiles = {1: stale}
    router._bindings = {"patient_turn": stale}
    get_profile = Mock(return_value=fresh)
    monkeypatch.setattr(LLMDataService, "get_profile", get_profile)
    monkeypatch.setattr("infra.llm.router._time.monotonic", lambda: 100.0)

    assert router.select("patient_turn") is fresh
    assert router.select("patient_turn") is fresh
    assert fresh._selected_model == "new-model"
    get_profile.assert_called_once_with(1)


def test_config_refresh_does_not_discard_unpersisted_counters(monkeypatch):
    router = ProfileRouter()
    current = profile(1, status="active", call_count_today=5, monthly_cost_used=2.5, consecutive_failures=2)
    fresh = profile(1, status="active", call_count_today=1, monthly_cost_used=0.5, consecutive_failures=0)
    router._profiles = {1: current}
    router._bindings = {"patient_turn": current}
    monkeypatch.setattr(LLMDataService, "get_profile", lambda profile_id: fresh)
    monkeypatch.setattr("infra.llm.router._time.monotonic", lambda: 100.0)

    selected = router.select("patient_turn")

    assert selected.call_count_today == 5
    assert selected.monthly_cost_used == 2.5
    assert selected.consecutive_failures == 2


async def test_rate_limit_persists_before_refresh_even_inside_stats_interval(monkeypatch):
    router = ProfileRouter()
    current = profile(
        1,
        status="active",
        degraded_reason=None,
        degraded_until=None,
        consecutive_failures=0,
        call_count_today=0,
        total_tokens_today=0,
        total_cost_today=0,
        monthly_cost_used=0,
    )
    backup = profile(2, status="active")
    router._profiles = {1: current, 2: backup}
    router._bindings = {"patient_turn": current}
    stored = vars(current).copy()
    clock = SimpleNamespace(now=100.0)
    persist = Mock(side_effect=lambda profile_id, data: stored.update(data))
    monkeypatch.setattr(LLMDataService, "persist_stats", persist)
    monkeypatch.setattr(LLMDataService, "get_profile", lambda profile_id: SimpleNamespace(**stored))
    monkeypatch.setattr("infra.llm.router._time.monotonic", lambda: clock.now)
    monkeypatch.setattr(router, "_call_cost_cny", lambda *args: 0)

    await router.report_result(current, success=True)
    clock.now = 104.0
    await router.report_result(current, success=False, error="HTTP 429 rate limited")
    clock.now = 106.0

    assert router.select("patient_turn") is backup
    assert persist.call_count == 2
    assert stored["status"] == "degraded"
    assert stored["degraded_reason"] == "rate_limited"
    assert stored["degraded_until"] is not None


def test_persist_stats_clears_recovered_health(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-for-testing-only")
    from core import database

    stored = SimpleNamespace(
        status="degraded", degraded_reason="rate_limited", degraded_until=object(), consecutive_failures=5
    )
    db = Mock()
    db.query.return_value.filter.return_value.first.return_value = stored
    monkeypatch.setattr(database, "SessionLocal", lambda: db)

    LLMDataService.persist_stats(
        1, {"status": "active", "degraded_reason": None, "degraded_until": None, "consecutive_failures": 0}
    )

    assert stored.status == "active"
    assert stored.degraded_reason is None
    assert stored.degraded_until is None
    assert stored.consecutive_failures == 0
    db.commit.assert_called_once()
    db.close.assert_called_once()
