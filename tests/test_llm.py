import pytest

from stewtrader.llm import ParseError, _extract_json


def test_extract_plain_json():
    assert _extract_json('{"action": "buy"}') == {"action": "buy"}


def test_extract_fenced_json():
    text = 'Here you go:\n```json\n{"action": "sell", "symbol": "EURUSD"}\n```'
    assert _extract_json(text)["symbol"] == "EURUSD"


def test_no_json_raises():
    with pytest.raises(ParseError):
        _extract_json("I cannot help with that.")


def test_broken_json_raises():
    with pytest.raises(ParseError):
        _extract_json('{"action": "buy",}')
