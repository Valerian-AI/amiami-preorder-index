from datetime import UTC

import pytest
from conftest import run

import fx


def test_snapshot_converts_and_rounds():
    snap = fx.FxSnapshot({"USD": 0.0066, "XXX": None}, None, "live")
    assert snap.convert(10000, "USD") == 66.0
    assert snap.convert(10000, "XXX") is None
    assert snap.convert(10000, "EUR") is None
    assert snap.convert_all(1000) == {"USD": 6.6, "XXX": None}


def test_live_rates_are_cached_in_memory_and_in_the_database(fx_net):
    first = run(fx.get_rates(["USD", "GBP"]))
    assert first.source == "live" and not first.stale
    assert first.rates == {"USD": 0.0066, "GBP": 0.0049}
    calls = len(fx_net["calls"])
    run(fx.get_rates(["USD", "GBP"]))
    assert len(fx_net["calls"]) == calls  # second call needs no network

    fx.reset_memory()  # simulate an app restart
    fx_net["down"].update({"api.frankfurter.dev", "api.frankfurter.app"})
    again = run(fx.get_rates(["USD", "GBP"], force=True))
    assert again.source == "cache"
    assert again.rates["USD"] == 0.0066 and again.fetched_at is not None


def test_falls_back_to_the_second_source(fx_net):
    fx_net["down"].add("api.frankfurter.dev")
    snap = run(fx.get_rates(["EUR"]))
    assert snap.source == "live"
    assert any("frankfurter.app" in c for c in fx_net["calls"])


def test_offline_without_cache_uses_rough_rates_and_is_flagged(fx_net):
    fx_net["down"].update({"api.frankfurter.dev", "api.frankfurter.app"})
    snap = run(fx.get_rates(["USD", "ZAR"]))
    assert snap.source == "fallback" and snap.stale
    assert snap.rates["USD"] == fx.FALLBACK_RATES["USD"]
    assert snap.rates["ZAR"] is None  # no invented number for an unknown currency


def test_new_currency_triggers_a_fetch_even_when_cache_is_fresh(fx_net):
    run(fx.get_rates(["USD"]))
    calls = len(fx_net["calls"])
    snap = run(fx.get_rates(["USD", "MXN"]))
    assert len(fx_net["calls"]) > calls
    assert snap.rates["MXN"] == 0.12


def test_incomplete_answer_is_not_trusted(fx_net):
    del fx_net["rates"]["MXN"]
    snap = run(fx.get_rates(["MXN"]))
    assert snap.source == "fallback"


def test_force_refresh_hits_the_network(fx_net):
    run(fx.get_rates(["USD"]))
    calls = len(fx_net["calls"])
    fx_net["rates"]["USD"] = 0.007
    assert run(fx.get_rates(["USD"], force=True)).rates["USD"] == 0.007
    assert len(fx_net["calls"]) > calls


def test_stale_after_a_day(fx_net):
    from datetime import datetime, timedelta

    old = datetime.now(UTC) - timedelta(hours=30)
    assert fx.FxSnapshot({"USD": 1.0}, old, "cache").stale
    assert not fx.FxSnapshot({"USD": 1.0}, datetime.now(UTC), "live").stale


def test_currency_list_excludes_jpy_and_is_cached(fx_net):
    first = run(fx.get_supported_currencies())
    codes = [c["code"] for c in first]
    assert "JPY" not in codes and codes == sorted(codes) and "MXN" in codes
    calls = len(fx_net["calls"])
    run(fx.get_supported_currencies())
    assert len(fx_net["calls"]) == calls


def test_currency_list_falls_back_when_offline(fx_net):
    fx_net["down"].update({"api.frankfurter.dev", "api.frankfurter.app"})
    codes = [c["code"] for c in run(fx.get_supported_currencies())]
    assert {"USD", "EUR", "GBP", "MXN"} <= set(codes)


@pytest.mark.parametrize("empty", [[], ["USD", "USD"]])
def test_edge_inputs(fx_net, empty):
    assert run(fx.get_rates(empty)).source in ("live", "fallback", "cache")
