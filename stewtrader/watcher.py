"""Standing-order watcher: polls prices and fires stored intents when their
trigger condition is crossed. Triggered intents still pass the risk gate at
fire time — limits are enforced at execution, not at parse time."""

import asyncio
import logging

from .broker import BrokerError, MT5Broker
from .config import settings
from .risk import AccountState, RiskEngine
from .schemas import TriggerCondition
from .store import Store

log = logging.getLogger(__name__)


def _account_state(broker: MT5Broker) -> AccountState:
    positions = broker.positions()
    return AccountState(
        open_positions=len(positions),
        total_volume=sum(p.volume for p in positions),
        daily_pnl_usd=sum(p.profit for p in positions),  # floating PnL; realized needs history_deals
    )


async def watch_standing_orders(store: Store, broker: MT5Broker, risk: RiskEngine, stop: asyncio.Event):
    while not stop.is_set():
        try:
            for sid, intent in store.active_standing():
                trigger = intent.trigger
                if trigger is None:
                    store.set_standing_status(sid, "failed")
                    continue
                try:
                    price = broker.price(intent.symbol)
                except BrokerError as e:
                    log.warning("standing order %s: cannot read price: %s", sid, e)
                    continue
                crossed = (
                    price > trigger.price
                    if trigger.condition is TriggerCondition.PRICE_ABOVE
                    else price < trigger.price
                )
                if not crossed:
                    continue

                verdict = risk.check(intent, _account_state(broker))
                if not verdict.approved:
                    store.set_standing_status(sid, "failed")
                    store.audit("standing_rejected", intent=intent, detail="; ".join(verdict.reasons))
                    log.warning("standing order %s rejected by risk gate: %s", sid, verdict.reasons)
                    continue
                try:
                    result = broker.execute(intent)
                    store.set_standing_status(sid, "executed")
                    store.audit("standing_executed", intent=intent, detail=str(result))
                    log.info("standing order %s executed: %s", sid, intent.summary())
                except BrokerError as e:
                    store.set_standing_status(sid, "failed")
                    store.audit("standing_failed", intent=intent, detail=str(e))
                    log.error("standing order %s failed: %s", sid, e)
        except Exception:
            log.exception("watcher loop error")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.watcher_poll_seconds)
        except asyncio.TimeoutError:
            pass
