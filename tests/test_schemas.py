import pytest
from pydantic import ValidationError

from stewtrader.schemas import Action, OrderIntent, Trigger, TriggerCondition


def test_buy_requires_symbol():
    with pytest.raises(ValidationError):
        OrderIntent(action=Action.BUY, volume=0.1)


def test_buy_requires_size():
    with pytest.raises(ValidationError):
        OrderIntent(action=Action.BUY, symbol="EURUSD")


def test_risk_usd_requires_stop_loss():
    with pytest.raises(ValidationError):
        OrderIntent(action=Action.BUY, symbol="EURUSD", risk_usd=200)


def test_close_partial_requires_fraction():
    with pytest.raises(ValidationError):
        OrderIntent(action=Action.CLOSE_PARTIAL, symbol="EURUSD")


def test_symbol_uppercased():
    intent = OrderIntent(action=Action.BUY, symbol="eurusd", volume=0.1)
    assert intent.symbol == "EURUSD"


def test_status_needs_nothing():
    assert OrderIntent(action=Action.STATUS).action is Action.STATUS


def test_summary_reads_naturally():
    intent = OrderIntent(
        action=Action.BUY, symbol="XAUUSD", risk_usd=200, stop_loss=3280,
        trigger=Trigger(condition=TriggerCondition.PRICE_ABOVE, price=3305),
    )
    s = intent.summary()
    assert "BUY XAUUSD" in s and "$200" in s and "above 3305" in s


def test_rejects_negative_volume():
    with pytest.raises(ValidationError):
        OrderIntent(action=Action.BUY, symbol="EURUSD", volume=-1)


def test_rejects_fraction_above_one():
    with pytest.raises(ValidationError):
        OrderIntent(action=Action.CLOSE_PARTIAL, symbol="EURUSD", close_fraction=1.5)
