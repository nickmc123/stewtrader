from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator


class Action(str, Enum):
    BUY = "buy"
    SELL = "sell"
    CLOSE = "close"
    CLOSE_PARTIAL = "close_partial"
    MODIFY = "modify"
    STATUS = "status"


class TriggerCondition(str, Enum):
    PRICE_ABOVE = "price_above"
    PRICE_BELOW = "price_below"


class Trigger(BaseModel):
    """A standing condition; the intent executes when the market crosses it."""

    condition: TriggerCondition
    price: float = Field(gt=0)


class OrderIntent(BaseModel):
    """The only shape the LLM is allowed to emit. Anything else is rejected, not interpreted."""

    action: Action
    symbol: Optional[str] = None
    volume: Optional[float] = Field(default=None, gt=0, description="Lots")
    risk_usd: Optional[float] = Field(default=None, gt=0, description="Alternative to volume: size the position so that hitting the stop loss loses ~this many dollars")
    stop_loss: Optional[float] = Field(default=None, gt=0)
    take_profit: Optional[float] = Field(default=None, gt=0)
    close_fraction: Optional[float] = Field(default=None, gt=0, le=1)
    trigger: Optional[Trigger] = None
    note: Optional[str] = Field(default=None, description="Anything ambiguous or unstated in the instruction")

    @model_validator(mode="after")
    def _validate_shape(self) -> "OrderIntent":
        if self.action in (Action.BUY, Action.SELL):
            if not self.symbol:
                raise ValueError(f"{self.action.value} requires a symbol")
            if self.volume is None and self.risk_usd is None:
                raise ValueError(f"{self.action.value} requires volume or risk_usd")
            if self.risk_usd is not None and self.stop_loss is None:
                raise ValueError("risk_usd sizing requires a stop_loss")
        if self.action in (Action.CLOSE, Action.CLOSE_PARTIAL, Action.MODIFY) and not self.symbol:
            raise ValueError(f"{self.action.value} requires a symbol")
        if self.action is Action.CLOSE_PARTIAL and self.close_fraction is None:
            raise ValueError("close_partial requires close_fraction")
        if self.symbol:
            self.symbol = self.symbol.upper()
        return self

    def summary(self) -> str:
        parts = [self.action.value.upper()]
        if self.symbol:
            parts.append(self.symbol)
        if self.volume is not None:
            parts.append(f"{self.volume} lots")
        elif self.risk_usd is not None:
            parts.append(f"risking ${self.risk_usd:.0f}")
        if self.close_fraction is not None:
            parts.append(f"{self.close_fraction:.0%} of position")
        if self.stop_loss is not None:
            parts.append(f"SL {self.stop_loss}")
        if self.take_profit is not None:
            parts.append(f"TP {self.take_profit}")
        if self.trigger:
            direction = "above" if self.trigger.condition is TriggerCondition.PRICE_ABOVE else "below"
            parts.append(f"when price moves {direction} {self.trigger.price}")
        return " ".join(parts)


class InstructRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)


class InstructResponse(BaseModel):
    status: str  # needs_confirmation | executed | standing | rejected | answered | parse_error
    intent: Optional[OrderIntent] = None
    summary: Optional[str] = None
    confirmation_id: Optional[str] = None
    detail: Optional[str] = None
    result: Optional[dict] = None
