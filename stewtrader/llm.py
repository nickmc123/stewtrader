"""Instruction parsing.

The LLM has exactly one job: translate a natural-language instruction into an
OrderIntent JSON object. It never decides to trade, never fills in prices the
user didn't give, and anything that fails schema validation is rejected — not
reinterpreted.
"""

import json

import httpx
from pydantic import ValidationError

from .config import settings
from .schemas import OrderIntent

SYSTEM_PROMPT = """You translate trading instructions into JSON. You do not give advice, \
you do not invent values the user did not state, and you output ONLY a single JSON object — no prose, no markdown fences.

The JSON must match this schema:
{
  "action": "buy" | "sell" | "close" | "close_partial" | "modify" | "status",
  "symbol": string or null,            // broker symbol, e.g. "EURUSD", "XAUUSD"
  "volume": number or null,            // lots, only if the user stated a size in lots
  "risk_usd": number or null,          // only if the user stated a dollar risk amount
  "stop_loss": number or null,
  "take_profit": number or null,
  "close_fraction": number or null,    // 0-1, for close_partial ("close half" -> 0.5)
  "trigger": null or {"condition": "price_above" | "price_below", "price": number},
  "note": string or null               // anything ambiguous or missing from the instruction
}

Rules:
- "go long" = buy, "go short" = sell, "exit"/"flatten" = close.
- Common symbol names: gold = XAUUSD, silver = XAGUSD. Otherwise use the symbol as given.
- Conditional phrasing ("if it breaks above 1.09", "when it drops below 3300") becomes a trigger.
- If the user only asks a question about positions/balance, action is "status".
- If the instruction is not a trading instruction at all, or is too ambiguous to translate \
faithfully, output {"action": "status", "note": "<explain what was unclear>"}.

Examples:
"buy 0.1 lots EURUSD, stop 1.0850, target 1.0980"
-> {"action":"buy","symbol":"EURUSD","volume":0.1,"risk_usd":null,"stop_loss":1.0850,"take_profit":1.0980,"close_fraction":null,"trigger":null,"note":null}

"go long gold risking $200 with a stop at 3280 if it breaks above 3305"
-> {"action":"buy","symbol":"XAUUSD","volume":null,"risk_usd":200,"stop_loss":3280,"take_profit":null,"close_fraction":null,"trigger":{"condition":"price_above","price":3305},"note":null}

"close half my EURUSD position if it drops below 1.08"
-> {"action":"close_partial","symbol":"EURUSD","volume":null,"risk_usd":null,"stop_loss":null,"take_profit":null,"close_fraction":0.5,"trigger":{"condition":"price_below","price":1.08},"note":null}
"""


class ParseError(Exception):
    pass


def _extract_json(text: str) -> dict:
    """Tolerate models that wrap the object in fences or stray prose."""
    text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ParseError(f"model returned no JSON object: {text[:200]!r}")
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError as e:
        raise ParseError(f"model returned invalid JSON: {e}") from e


async def parse_instruction(instruction: str) -> OrderIntent:
    async with httpx.AsyncClient(timeout=settings.llm_timeout_seconds) as client:
        resp = await client.post(
            f"{settings.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json={
                "model": settings.llm_model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": instruction},
                ],
            },
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]

    data = _extract_json(content)
    try:
        return OrderIntent.model_validate(data)
    except ValidationError as e:
        raise ParseError(f"model output failed validation: {e}") from e
