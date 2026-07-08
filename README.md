# StewTrader

Natural-language trading copilot for MetaTrader 5. Tell it what you want in plain
English; a local LLM translates the instruction into a structured order, a
deterministic risk engine checks it, and only then does it touch your account.

```
"go long gold risking $200 with a stop at 3280 if it breaks above 3305"
        │
        ▼
┌──────────────┐    ┌──────────────────┐    ┌────────────┐    ┌─────────────┐
│  StewTrader  │───►│ LLM (Ollama or   │───►│ Risk gate  │───►│ MT5 terminal│
│  API / CLI   │    │ any OpenAI-compat│    │ (pure code)│    │ via bridge  │
└──────────────┘    │ endpoint)        │    └────────────┘    └─────────────┘
                    └──────────────────┘
```

**Design principle: the model never trades — it only translates.** The LLM emits
one constrained JSON shape (`OrderIntent`); anything malformed or out-of-bounds
is rejected, not interpreted. Deterministic code enforces stop-loss requirements,
symbol allowlists, per-order and total volume caps, position-count limits, and a
daily-loss circuit breaker. Every instruction and outcome lands in an audit log.

## Features

- **Natural-language orders** — market entries, closes, partial closes, SL/TP modification
- **Risk-based sizing** — "risking $200" computes the lot size from the stop distance
- **Standing orders** — "if it breaks above 1.09" arms a price watcher that fires later
  (re-checked against risk limits at fire time, not just at parse time)
- **Confirm-before-trade** — on by default; the parsed order is echoed back and
  executes only after `POST /confirm/{id}` (or `stewtrader --yes` in the CLI)
- **Any OpenAI-compatible LLM** — local Ollama by default; nothing leaves your machine
- **Audit trail** — SQLite log of every instruction, parse, rejection, and fill

## Quickstart

### 1. The MT5 bridge

StewTrader talks to a running MT5 terminal through an [mt5linux](https://pypi.org/project/mt5linux/)
RPyC bridge (or the official `MetaTrader5` package directly on Windows).

**macOS (MT5 app already installed and logged in):**

```bash
./scripts/setup-macos-bridge.sh   # installs Windows Python + packages into the app's Wine prefix
# then start the bridge with the command it prints, or: pm2 start ecosystem.config.cjs
```

**Linux VPS (x86):** `docker compose up -d` starts an MT5-in-Wine container
(gmag11/metatrader5_vnc) alongside StewTrader. Open the web VNC on
`localhost:3000` once (SSH tunnel) to log the terminal into your broker.

**Windows:** run MT5 natively, `pip install MetaTrader5`, set `STEWTRADER_MT5_HOST=localhost`.

### 2. The service

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[mt5,dev]"
cp .env.example .env   # set STEWTRADER_API_KEY, LLM endpoint, risk limits
python -m stewtrader.server
```

### 3. Trade

```bash
export STEWTRADER_API_KEY=...   # same key as the server
stewtrader "buy 0.1 lots EURUSD, stop 1.0850, target 1.0980"
# → shows the parsed order, asks y/n, executes on confirm

stewtrader "what are my positions?"
stewtrader "close half my gold position if it drops below 3300"
```

Or over HTTP:

```bash
curl -s localhost:8080/instruct -H "x-api-key: $KEY" -H "content-type: application/json" \
  -d '{"instruction": "sell 0.2 EURUSD with a stop at 1.0950"}'
# → {"status":"needs_confirmation","confirmation_id":"ab12...","summary":"SELL EURUSD 0.2 lots SL 1.095"}
curl -s -X POST localhost:8080/confirm/ab12... -H "x-api-key: $KEY"
```

## API

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/instruct` | Parse + risk-check an instruction |
| POST | `/confirm/{id}` | Execute a pending order (risk re-checked) |
| GET | `/positions` | Open positions |
| GET | `/account` | Balance / equity / margin |
| GET | `/standing` | Active standing orders |
| DELETE | `/standing/{id}` | Cancel a standing order |
| GET | `/audit` | Recent audit log |
| GET | `/health` | Liveness (unauthenticated) |

All endpoints except `/health` require the `x-api-key` header.

## Security — read this

- **The MT5 bridge port (8001) is unauthenticated remote control of your trading
  account.** Never expose it publicly. Keep it on localhost, a LAN, or a tailnet;
  in the Docker setup it never leaves the compose network.
- Set `STEWTRADER_API_KEY` before putting the service on any network.
- Start on a **demo account** with `STEWTRADER_CONFIRM_REQUIRED=true` and tight
  limits. Loosen only after the parse quality has earned it.

## Configuration

Everything is env-driven (prefix `STEWTRADER_`); see [.env.example](.env.example)
for the full list — LLM endpoint/model, MT5 bridge address, confirmation mode,
and the risk limits (`ALLOWED_SYMBOLS`, `MAX_VOLUME_PER_ORDER`,
`MAX_OPEN_POSITIONS`, `MAX_TOTAL_VOLUME`, `MAX_RISK_USD_PER_ORDER`,
`MAX_DAILY_LOSS_USD`).

## Development

```bash
pip install -e ".[dev]"
pytest
```

The risk engine, schemas, and JSON extraction are fully unit-tested without a
broker or LLM connection. `broker.py` is the only module that needs a live
terminal.

## Disclaimer

Trading involves substantial risk of loss. StewTrader is execution tooling, not
financial advice; you are responsible for every order it places on your behalf.
