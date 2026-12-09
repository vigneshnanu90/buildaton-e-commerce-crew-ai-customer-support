"""NovaShop Support API.

    UI ──► FastAPI ──► safety gate ──► Managing Agent ──┬─► Order Agent   (cart · orders .xlsx · catalog)
          (one demo customer)                           └─► Support Agent (FAQ RAG · Gmail escalation)

Run:  uvicorn app.main:app --reload --port 8000   (docs at /docs)
"""

import asyncio
import logging
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from app import metrics, sample_dates, seed
from app.config import get_settings
from app.customer import CUSTOMER, Profile
from app.errors import (
    ConflictError,
    DetailedConflictError,
    InvalidUploadError,
    NotFoundError,
    StoreUnavailableError,
)
from app.middleware import RateLimitMiddleware, RequestIdMiddleware
from app.routers import actions, attachments, backups, cart, chat, escalations, faqs, orders, safety
from app.services import actions_service, backup_service, escalation_service, faq_service, upload_service

log = logging.getLogger("uvicorn.error")

_app_log = logging.getLogger("app")  # app.* loggers (chat summary, fallbacks, safety refusals) print like uvicorn's
if not _app_log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(levelname)-9s %(name)s: %(message)s"))
    _app_log.addHandler(_handler)
    _app_log.setLevel(get_settings().log_level.upper())
    _app_log.propagate = False


async def _refresh_sample_dates_daily():
    """A server left running past midnight moves the sample dates too (checked hourly)."""
    while True:
        await asyncio.sleep(3600)
        try:
            await asyncio.to_thread(sample_dates.refresh)
        except Exception:
            log.exception("Couldn't move the sample orders' dates forward")


async def _retry_escalations():
    """Email the queued escalation tickets that are due (see escalation_service.retry_queued)."""
    while True:
        await asyncio.sleep(get_settings().escalation_retry_interval_s)
        try:
            counts = await asyncio.to_thread(escalation_service.retry_queued)
            if any(counts.values()):
                log.info("Escalation email retry: %s", counts)
        except Exception:
            log.exception("Escalation email retry failed")


async def _backup_daily():
    """Back up the data files every BACKUP_INTERVAL_H hours (see backup_service)."""
    while True:
        await asyncio.sleep(600)
        try:
            if backup_service.due():
                await asyncio.to_thread(backup_service.create)
        except Exception:
            log.exception("Backup failed")


metrics.gauge("novashop_backup_age_hours", "Hours since the newest backup of the data files (-1 = none)",
              lambda: backup_service.latest_age_hours() or -1)
metrics.gauge("novashop_escalations_needs_check",
              "Tickets whose send was interrupted: a person checks the inbox, then resends or closes them",
              escalation_service.needs_check_count)
metrics.gauge("novashop_escalations_queued", "Escalation tickets waiting for an email (re)try",
              escalation_service.queued_count)
metrics.gauge("novashop_learned_faqs_pending_review", "Answers learned in chat that wait for approval",
              lambda: len(faq_service.list_pending()))
metrics.gauge("novashop_order_actions_pending", "Cancel/delete requests waiting for the customer to confirm",
              actions_service.pending_count)


@asynccontextmanager
async def lifespan(_: FastAPI):
    written = seed.ensure_data()
    if written:
        log.info("Seeded sample data: %s", ", ".join(written))
    sample_dates.refresh()  # sample orders' dates follow today, so open orders aren't shown as overdue
    daily = asyncio.create_task(_refresh_sample_dates_daily())
    retry = asyncio.create_task(_retry_escalations()) if _retry_enabled() else None
    try:
        if backup_service.due():
            log.info("Backed up the data files: %s", backup_service.create()["name"])
    except Exception:
        log.exception("Startup backup failed")
    backups_task = asyncio.create_task(_backup_daily()) if _backup_enabled() else None
    purged = upload_service.purge_unsent()
    if purged:
        log.info("Deleted %d uploaded file(s) that were never sent to support", purged)
    try:  # build/refresh the FAQ vector index now, so the first chat message doesn't wait for it
        s = faq_service.stats()
        log.info("FAQ knowledge base: %d answers (%d learned), %d indexed with %s", s.total, s.learned, s.indexed, s.embedder)
    except Exception:
        log.exception("FAQ vector index not built; search falls back to keywords until it is")
    settings = get_settings()
    if settings.use_agents and settings.agent_warmup:
        # in the background: the API answers right away, and the first chat message doesn't pay for
        # loading CrewAI (see app/agents/warmup.py)
        from app.agents.warmup import warm_up_logged
        asyncio.get_running_loop().run_in_executor(None, warm_up_logged)
    smtp = settings.gmail_enabled and settings.gmail_transport == "smtp"
    if smtp and not re.fullmatch(r"[a-zA-Z]{16}", settings.gmail_app_password.replace(" ", "")):
        log.warning("GMAIL_APP_PASSWORD doesn't look like a Gmail app password (16 letters). Gmail refuses the "
                    "normal account password: create one at https://myaccount.google.com/apppasswords "
                    "(needs 2-Step Verification). Until then escalation tickets are saved but not emailed.")
    try:
        yield
    finally:
        daily.cancel()
        if retry:
            retry.cancel()
        if backups_task:
            backups_task.cancel()


def _backup_enabled() -> bool:
    return get_settings().backup_interval_h > 0


def _retry_enabled() -> bool:
    return get_settings().escalation_retry_interval_s > 0


app = FastAPI(
    title="NovaShop Support API",
    version="0.2.0",
    description="Orders, cart, FAQ documents, escalations and chat for the e-commerce support agents.",
    lifespan=lifespan,
)

# Added first = runs innermost. All run inside CORS, so a 400/429 they return still has CORS headers.
app.add_middleware(RateLimitMiddleware)    # POST /api/chat and /api/attachments per client IP
app.add_middleware(RequestIdMiddleware)    # X-Request-ID on every response and in the chat log line
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)


def _error(status: int):
    async def handler(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=status, content={"detail": str(exc)})
    return handler


async def _detailed_conflict(_: Request, exc: DetailedConflictError) -> JSONResponse:
    # e.g. {"detail": "... out of stock ...", "substitutes": [...]} or {"detail": "...", "ticket": {...}}
    return JSONResponse(status_code=409, content={"detail": str(exc), **exc.extra})


async def _bad_upload(_: Request, exc: InvalidUploadError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": str(exc)})


app.add_exception_handler(DetailedConflictError, _detailed_conflict)  # type: ignore[arg-type]
app.add_exception_handler(InvalidUploadError, _bad_upload)  # type: ignore[arg-type]
app.add_exception_handler(NotFoundError, _error(404))
app.add_exception_handler(ConflictError, _error(409))
app.add_exception_handler(StoreUnavailableError, _error(503))

for r in (chat.router, orders.router, actions.router, cart.router, faqs.router, escalations.router,
          attachments.router, safety.router, backups.router):
    app.include_router(r)


@app.get("/api/customer", response_model=Profile, tags=["Customer"], summary="The customer this demo serves")
def customer():
    return CUSTOMER


@app.get("/metrics", tags=["Health"], response_class=PlainTextResponse,
         summary="Counters and latency in the Prometheus text format")
def metrics_endpoint():
    return PlainTextResponse(metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/health", tags=["Health"])
def health():
    """Liveness: the process answers (used by the e2e web server check)."""
    return {"status": "ok"}


@app.get("/api/health", tags=["Health"])
def health_details():
    """Readiness: can the data files be read, is the FAQ index built, which engine and email are on.
    status is "ok", or "degraded" with the failing check (e.g. a workbook locked by Excel)."""
    from app.storage.stores import cart_store, escalations_store, orders_store, safety_store

    settings = get_settings()
    checks: dict[str, str] = {}
    for store in (orders_store(), cart_store(), escalations_store(), safety_store()):
        try:
            with store.transaction():
                pass
            checks[store.path.name] = "ok"
        except StoreUnavailableError as e:
            checks[store.path.name] = str(e)
        except Exception as e:  # unreadable or corrupt file
            checks[store.path.name] = f"error: {type(e).__name__}"
    try:
        s = faq_service.stats()
        checks["faq_index"] = "ok" if s.indexed else "empty"
        faq = {"answers": s.total, "indexed": s.indexed, "embedder": s.embedder}
    except Exception as e:
        checks["faq_index"] = f"error: {type(e).__name__}"
        faq = None
    healthy = all(v == "ok" for v in checks.values())
    return {
        "status": "ok" if healthy else "degraded",
        "checks": checks,
        "faq": faq,
        "chat_engine": "agents" if settings.use_agents else "rules",
        "model": settings.openai_model if settings.use_agents else None,
        "gmail": f"on ({settings.gmail_transport})" if settings.gmail_enabled else "off (tickets are saved as queued)",
        "escalations_queued": _safe(escalation_service.queued_count),
        "escalations_needs_check": _safe(escalation_service.needs_check_count),
        "last_backup_hours_ago": _safe(lambda: round(backup_service.latest_age_hours() or 0, 1)
                                       if backup_service.list_backups() else None),
        "learned_answers_pending_review": _safe(lambda: len(faq_service.list_pending())),
        "safety_gate": settings.safety_gate,
        "safety_moderation": settings.safety_moderation and bool(settings.openai_api_key),
    }


def _safe(read) -> int | None:
    try:
        return read()
    except Exception:
        return None
