"""Deterministic risk gate. Every intent passes through here before execution —
the LLM proposes, this module disposes. Rejections list every violated rule so
the user sees exactly why an order was blocked."""

from dataclasses import dataclass, field

from .config import Settings, settings as default_settings
from .schemas import Action, OrderIntent


@dataclass
class RiskVerdict:
    approved: bool
    reasons: list[str] = field(default_factory=list)


@dataclass
class AccountState:
    """Snapshot the risk engine judges against; built from broker data at call time."""

    open_positions: int = 0
    total_volume: float = 0.0
    daily_pnl_usd: float = 0.0


class RiskEngine:
    def __init__(self, config: Settings | None = None):
        self.config = config or default_settings

    def check(self, intent: OrderIntent, account: AccountState) -> RiskVerdict:
        # Reads and closes reduce or inspect exposure — always allowed.
        if intent.action in (Action.STATUS, Action.CLOSE, Action.CLOSE_PARTIAL, Action.MODIFY):
            return RiskVerdict(approved=True)

        reasons: list[str] = []
        allowed = self.config.allowed_symbols_list
        if allowed and intent.symbol not in allowed:
            reasons.append(f"symbol {intent.symbol} is not in the allowlist ({', '.join(allowed)})")

        if intent.volume is not None and intent.volume > self.config.max_volume_per_order:
            reasons.append(
                f"volume {intent.volume} exceeds max_volume_per_order {self.config.max_volume_per_order}"
            )

        if intent.risk_usd is not None and intent.risk_usd > self.config.max_risk_usd_per_order:
            reasons.append(
                f"risk ${intent.risk_usd:.0f} exceeds max_risk_usd_per_order ${self.config.max_risk_usd_per_order:.0f}"
            )

        if account.open_positions >= self.config.max_open_positions:
            reasons.append(
                f"already at max_open_positions ({account.open_positions}/{self.config.max_open_positions})"
            )

        projected = account.total_volume + (intent.volume or 0.0)
        if projected > self.config.max_total_volume:
            reasons.append(
                f"total volume would reach {projected} lots, above max_total_volume {self.config.max_total_volume}"
            )

        if account.daily_pnl_usd <= -self.config.max_daily_loss_usd:
            reasons.append(
                f"daily loss limit hit (${account.daily_pnl_usd:.0f} <= -${self.config.max_daily_loss_usd:.0f}); no new positions today"
            )

        if intent.stop_loss is None and intent.risk_usd is None:
            reasons.append("no stop loss given — every new position must have one (or use risk_usd sizing)")

        return RiskVerdict(approved=not reasons, reasons=reasons)
