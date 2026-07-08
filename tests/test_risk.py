from stewtrader.config import Settings
from stewtrader.risk import AccountState, RiskEngine
from stewtrader.schemas import Action, OrderIntent


def engine(**overrides) -> RiskEngine:
    defaults = dict(
        allowed_symbols="EURUSD,XAUUSD",
        max_volume_per_order=1.0,
        max_open_positions=5,
        max_total_volume=3.0,
        max_risk_usd_per_order=500.0,
        max_daily_loss_usd=1000.0,
        api_key="test",
    )
    defaults.update(overrides)
    return RiskEngine(Settings(_env_file=None, **defaults))


FLAT = AccountState()


def buy(**kw) -> OrderIntent:
    base = dict(action=Action.BUY, symbol="EURUSD", volume=0.1, stop_loss=1.08)
    base.update(kw)
    return OrderIntent(**base)


def test_clean_order_approved():
    assert engine().check(buy(), FLAT).approved


def test_symbol_not_in_allowlist():
    verdict = engine().check(buy(symbol="GBPJPY"), FLAT)
    assert not verdict.approved
    assert any("allowlist" in r for r in verdict.reasons)


def test_empty_allowlist_allows_anything():
    assert engine(allowed_symbols="").check(buy(symbol="GBPJPY"), FLAT).approved


def test_volume_cap():
    verdict = engine().check(buy(volume=2.0), FLAT)
    assert not verdict.approved
    assert any("max_volume_per_order" in r for r in verdict.reasons)


def test_risk_usd_cap():
    verdict = engine().check(buy(volume=None, risk_usd=800, stop_loss=1.08), FLAT)
    assert not verdict.approved
    assert any("max_risk_usd_per_order" in r for r in verdict.reasons)


def test_max_open_positions():
    verdict = engine().check(buy(), AccountState(open_positions=5))
    assert not verdict.approved


def test_total_volume_projection():
    verdict = engine().check(buy(volume=1.0), AccountState(total_volume=2.5))
    assert not verdict.approved
    assert any("max_total_volume" in r for r in verdict.reasons)


def test_daily_loss_halts_new_positions():
    verdict = engine().check(buy(), AccountState(daily_pnl_usd=-1500))
    assert not verdict.approved
    assert any("daily loss" in r for r in verdict.reasons)


def test_stop_loss_required():
    verdict = engine().check(buy(stop_loss=None), FLAT)
    assert not verdict.approved
    assert any("stop loss" in r for r in verdict.reasons)


def test_close_always_allowed():
    intent = OrderIntent(action=Action.CLOSE, symbol="GBPJPY")  # not even in allowlist
    assert engine().check(intent, AccountState(daily_pnl_usd=-9999)).approved


def test_multiple_reasons_reported():
    verdict = engine().check(buy(symbol="GBPJPY", volume=5.0, stop_loss=None), FLAT)
    assert not verdict.approved
    assert len(verdict.reasons) >= 3
