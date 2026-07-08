import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request

from . import __version__
from .broker import BrokerError, broker
from .config import settings
from .llm import ParseError, parse_instruction
from .risk import AccountState, RiskEngine
from .schemas import Action, InstructRequest, InstructResponse
from .store import Store
from .watcher import watch_standing_orders

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("stewtrader")

store = Store(settings.db_path)
risk = RiskEngine()
_stop = asyncio.Event()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.api_key:
        log.warning("STEWTRADER_API_KEY is not set — API is UNAUTHENTICATED. Dev only.")
    task = asyncio.create_task(watch_standing_orders(store, broker, risk, _stop))
    yield
    _stop.set()
    await task


app = FastAPI(title="StewTrader", version=__version__, lifespan=lifespan)


@app.exception_handler(BrokerError)
async def broker_error_handler(request: Request, exc: BrokerError):
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=503, content={"detail": f"broker unavailable: {exc}"})


async def require_api_key(request: Request):
    if settings.api_key and request.headers.get("x-api-key") != settings.api_key:
        raise HTTPException(status_code=401, detail="invalid or missing x-api-key")


def _account_state() -> AccountState:
    positions = broker.positions()
    return AccountState(
        open_positions=len(positions),
        total_volume=sum(p.volume for p in positions),
        daily_pnl_usd=sum(p.profit for p in positions),
    )


@app.get("/health")
async def health():
    return {"ok": True, "version": __version__}


@app.post("/instruct", response_model=InstructResponse, dependencies=[Depends(require_api_key)])
async def instruct(req: InstructRequest):
    try:
        intent = await parse_instruction(req.instruction)
    except ParseError as e:
        store.audit("parse_error", instruction=req.instruction, detail=str(e))
        return InstructResponse(status="parse_error", detail=str(e))

    if intent.action is Action.STATUS:
        detail = intent.note or "status request"
        store.audit("answered", instruction=req.instruction, intent=intent, detail=detail)
        try:
            account = broker.account()
            positions = [vars(p) for p in broker.positions()]
        except BrokerError as e:
            return InstructResponse(status="answered", intent=intent, detail=f"{detail} (broker unavailable: {e})")
        return InstructResponse(
            status="answered", intent=intent, detail=detail,
            result={"account": account, "positions": positions},
        )

    verdict = risk.check(intent, _account_state())
    if not verdict.approved:
        store.audit("rejected", instruction=req.instruction, intent=intent, detail="; ".join(verdict.reasons))
        return InstructResponse(status="rejected", intent=intent, summary=intent.summary(),
                                detail="; ".join(verdict.reasons))

    if settings.confirm_required:
        cid = store.add_pending(intent)
        store.audit("pending", instruction=req.instruction, intent=intent, detail=cid)
        return InstructResponse(
            status="needs_confirmation", intent=intent, summary=intent.summary(), confirmation_id=cid,
            detail=f"POST /confirm/{cid} within {settings.confirmation_ttl_seconds}s to execute",
        )

    return _dispatch(intent, req.instruction)


@app.post("/confirm/{cid}", response_model=InstructResponse, dependencies=[Depends(require_api_key)])
async def confirm(cid: str):
    intent = store.pop_pending(cid, settings.confirmation_ttl_seconds)
    if intent is None:
        raise HTTPException(status_code=404, detail="unknown or expired confirmation id")
    # Re-check risk at execution time; the account may have changed since parse.
    verdict = risk.check(intent, _account_state())
    if not verdict.approved:
        store.audit("rejected_at_confirm", intent=intent, detail="; ".join(verdict.reasons))
        return InstructResponse(status="rejected", intent=intent, summary=intent.summary(),
                                detail="; ".join(verdict.reasons))
    return _dispatch(intent, instruction=f"confirm {cid}")


def _dispatch(intent, instruction: str) -> InstructResponse:
    if intent.trigger is not None:
        sid = store.add_standing(intent)
        store.audit("standing_created", instruction=instruction, intent=intent, detail=sid)
        return InstructResponse(status="standing", intent=intent, summary=intent.summary(),
                                detail=f"standing order {sid} armed; watcher polls every {settings.watcher_poll_seconds}s")
    try:
        result = broker.execute(intent)
    except BrokerError as e:
        store.audit("execution_failed", instruction=instruction, intent=intent, detail=str(e))
        return InstructResponse(status="rejected", intent=intent, summary=intent.summary(), detail=str(e))
    store.audit("executed", instruction=instruction, intent=intent, detail=str(result))
    return InstructResponse(status="executed", intent=intent, summary=intent.summary(), result=result)


@app.get("/positions", dependencies=[Depends(require_api_key)])
async def positions():
    return {"positions": [vars(p) for p in broker.positions()]}


@app.get("/account", dependencies=[Depends(require_api_key)])
async def account():
    return broker.account()


@app.get("/standing", dependencies=[Depends(require_api_key)])
async def standing():
    return {"standing": [{"id": sid, "intent": i.model_dump(), "summary": i.summary()}
                          for sid, i in store.active_standing()]}


@app.delete("/standing/{sid}", dependencies=[Depends(require_api_key)])
async def cancel_standing(sid: str):
    store.set_standing_status(sid, "cancelled")
    return {"cancelled": sid}


@app.get("/audit", dependencies=[Depends(require_api_key)])
async def audit(limit: int = 50):
    return {"audit": store.recent_audit(limit)}


def main():
    import uvicorn

    uvicorn.run("stewtrader.server:app", host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
