"""MT5 execution layer.

Wraps the MetaTrader5 API (reached through an mt5linux RPyC bridge, or the
official package directly on a Windows host). Everything above this module
works with plain dataclass-like dicts so alternative brokers can be added
behind the same interface later.
"""

import logging
from dataclasses import dataclass
from typing import Optional

from .config import settings
from .schemas import Action, OrderIntent

log = logging.getLogger(__name__)

# MT5 constants (mirrored so we don't need the package importable at test time)
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
TRADE_ACTION_DEAL = 1
ORDER_TIME_GTC = 0
ORDER_FILLING_IOC = 1
TRADE_RETCODE_DONE = 10009


class BrokerError(Exception):
    pass


@dataclass
class Position:
    ticket: int
    symbol: str
    volume: float
    type: int  # 0 buy / 1 sell
    price_open: float
    profit: float
    sl: float
    tp: float


class MT5Broker:
    def __init__(self):
        self._mt5 = None

    def connect(self):
        if self._mt5 is not None:
            return
        try:
            from mt5linux import MetaTrader5  # type: ignore

            mt5 = MetaTrader5(host=settings.mt5_host, port=settings.mt5_port)
        except ImportError:
            try:
                import MetaTrader5 as mt5  # type: ignore  # native Windows fallback
            except ImportError as e:
                raise BrokerError(
                    "no MT5 client installed — pip install 'stewtrader[mt5]' (Linux/mac) or MetaTrader5 (Windows)"
                ) from e
        except (OSError, ConnectionError) as e:
            raise BrokerError(f"cannot reach mt5linux bridge at {settings.mt5_host}:{settings.mt5_port}: {e}") from e
        if not mt5.initialize():
            raise BrokerError(f"MT5 initialize failed: {getattr(mt5, 'last_error', lambda: '?')()}")
        self._mt5 = mt5
        log.info("connected to MT5 at %s:%s", settings.mt5_host, settings.mt5_port)

    @property
    def mt5(self):
        if self._mt5 is None:
            self.connect()
        return self._mt5

    # ---- reads -------------------------------------------------------------

    def account(self) -> dict:
        info = self.mt5.account_info()
        if info is None:
            raise BrokerError("account_info unavailable — is the terminal logged in?")
        return {
            "login": info.login,
            "balance": info.balance,
            "equity": info.equity,
            "margin_free": info.margin_free,
            "currency": info.currency,
        }

    def positions(self, symbol: Optional[str] = None) -> list[Position]:
        raw = self.mt5.positions_get(symbol=symbol) if symbol else self.mt5.positions_get()
        return [
            Position(
                ticket=p.ticket, symbol=p.symbol, volume=p.volume, type=p.type,
                price_open=p.price_open, profit=p.profit, sl=p.sl, tp=p.tp,
            )
            for p in (raw or [])
        ]

    def price(self, symbol: str) -> float:
        tick = self.mt5.symbol_info_tick(symbol)
        if tick is None:
            raise BrokerError(f"no tick data for {symbol} — unknown symbol?")
        return (tick.bid + tick.ask) / 2

    def volume_for_risk(self, symbol: str, risk_usd: float, stop_loss: float, is_buy: bool) -> float:
        """Size a position so hitting the stop loses ~risk_usd."""
        info = self.mt5.symbol_info(symbol)
        tick = self.mt5.symbol_info_tick(symbol)
        if info is None or tick is None:
            raise BrokerError(f"symbol {symbol} not available")
        entry = tick.ask if is_buy else tick.bid
        stop_distance = abs(entry - stop_loss)
        if stop_distance <= 0:
            raise BrokerError("stop loss is at the entry price")
        loss_per_lot = (stop_distance / info.trade_tick_size) * info.trade_tick_value
        if loss_per_lot <= 0:
            raise BrokerError(f"cannot compute tick value for {symbol}")
        volume = risk_usd / loss_per_lot
        step = info.volume_step or 0.01
        volume = max(info.volume_min, round(volume / step) * step)
        return round(volume, 8)

    # ---- writes ------------------------------------------------------------

    def execute(self, intent: OrderIntent) -> dict:
        if intent.action in (Action.BUY, Action.SELL):
            return self._open(intent)
        if intent.action is Action.CLOSE:
            return self._close(intent.symbol, fraction=1.0)
        if intent.action is Action.CLOSE_PARTIAL:
            return self._close(intent.symbol, fraction=intent.close_fraction)
        if intent.action is Action.MODIFY:
            return self._modify(intent)
        raise BrokerError(f"action {intent.action} is not executable")

    def _open(self, intent: OrderIntent) -> dict:
        is_buy = intent.action is Action.BUY
        self.mt5.symbol_select(intent.symbol, True)
        volume = intent.volume
        if volume is None:
            volume = self.volume_for_risk(intent.symbol, intent.risk_usd, intent.stop_loss, is_buy)
        tick = self.mt5.symbol_info_tick(intent.symbol)
        request = {
            "action": TRADE_ACTION_DEAL,
            "symbol": intent.symbol,
            "volume": float(volume),
            "type": ORDER_TYPE_BUY if is_buy else ORDER_TYPE_SELL,
            "price": tick.ask if is_buy else tick.bid,
            "sl": float(intent.stop_loss or 0.0),
            "tp": float(intent.take_profit or 0.0),
            "deviation": 20,
            "comment": "StewTrader",
            "type_time": ORDER_TIME_GTC,
            "type_filling": ORDER_FILLING_IOC,
        }
        return self._send(request)

    def _close(self, symbol: str, fraction: float) -> dict:
        positions = self.positions(symbol)
        if not positions:
            raise BrokerError(f"no open position in {symbol}")
        results = []
        for pos in positions:
            info = self.mt5.symbol_info(symbol)
            step = info.volume_step or 0.01
            volume = max(info.volume_min, round((pos.volume * fraction) / step) * step)
            volume = min(volume, pos.volume)
            tick = self.mt5.symbol_info_tick(symbol)
            request = {
                "action": TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": float(volume),
                # closing order is the opposite side of the position
                "type": ORDER_TYPE_SELL if pos.type == ORDER_TYPE_BUY else ORDER_TYPE_BUY,
                "position": pos.ticket,
                "price": tick.bid if pos.type == ORDER_TYPE_BUY else tick.ask,
                "deviation": 20,
                "comment": "StewTrader close",
                "type_time": ORDER_TIME_GTC,
                "type_filling": ORDER_FILLING_IOC,
            }
            results.append(self._send(request))
        return {"closed": results}

    def _modify(self, intent: OrderIntent) -> dict:
        positions = self.positions(intent.symbol)
        if not positions:
            raise BrokerError(f"no open position in {intent.symbol}")
        results = []
        for pos in positions:
            request = {
                "action": 2,  # TRADE_ACTION_SLTP
                "symbol": intent.symbol,
                "position": pos.ticket,
                "sl": float(intent.stop_loss if intent.stop_loss is not None else pos.sl),
                "tp": float(intent.take_profit if intent.take_profit is not None else pos.tp),
            }
            results.append(self._send(request))
        return {"modified": results}

    def _send(self, request: dict) -> dict:
        result = self.mt5.order_send(request)
        if result is None:
            raise BrokerError(f"order_send returned nothing: {self.mt5.last_error()}")
        out = {"retcode": result.retcode, "order": result.order, "comment": result.comment}
        if result.retcode != TRADE_RETCODE_DONE:
            raise BrokerError(f"order rejected: {out}")
        return out


broker = MT5Broker()
