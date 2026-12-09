"""POST /api/chat.

    message ─► safety gate ─► valid & safe? ── no ─► refusal + safety_log.xlsx (nothing else runs)
                                    │ yes
                                    ▼
             CrewAI multi-agent crew (OpenAI key set)  or  offline keyword router

Files attached to the message are checked to belong to the user and linked to the conversation; the
agents are told about them, and an escalation from this conversation emails them to support.
If the LLM call fails in CHAT_ENGINE=auto mode, the keyword router answers instead.

POST /api/chat/stream runs the same pipeline and reports it as Server-Sent Events while it works:
"step" (an agent turn, tool call or handoff), "delta" (reply text as the model writes it) and finally
"done" (the full ChatResponse) or "error". Checks that reject a request (unknown attachment) run before
the stream starts, so they still come back as plain HTTP errors.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from app import metrics
from app.agents import rules_router
from app.config import get_settings
from app.middleware import REQUEST_ID
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.escalations import Attachment
from app.services import safety_service, upload_service
from app.services.upload_service import StoredFile
from app.utils import short_id

log = logging.getLogger(__name__)


def attachment_note(files: list[StoredFile]) -> str:
    """What the agents read about the files sent with a message."""
    if not files:
        return ""
    names = ", ".join(f"{f.filename} ({'photo' if f.content_type.startswith('image/') else 'PDF'}, "
                      f"{f.size / 1024:.0f} KB)" for f in files)
    return (f"\n[The customer attached: {names}. The files are saved with this conversation and are emailed "
            "to the support team automatically if the case is escalated; you can't open them.]")


def _refusal(req: ChatRequest, verdict: safety_service.SafetyVerdict) -> ChatResponse:
    return ChatResponse(
        message_id=short_id("msg_"), reply=verdict.reply, agent="managing", tool="safety_gate",
        intent=f"blocked_{verdict.category}", safety=verdict.category, route=["safety_gate"],
        engine="agents" if get_settings().use_agents else "rules",
        suggestions=["Where is my order?", "Return policy", "Talk to a human"],
    )


def _record(response: ChatResponse, seconds: float, fallback: bool) -> None:
    """Counters for GET /metrics."""
    outcome = "blocked" if response.safety else "fallback" if fallback else "answered"
    metrics.inc("novashop_chat_messages_total", engine=response.engine, agent=response.agent, outcome=outcome)
    metrics.observe_latency(seconds, engine=response.engine)
    if response.safety:
        metrics.inc("novashop_safety_blocks_total", category=response.safety)
    if response.usage:
        metrics.inc("novashop_llm_tokens_total", response.usage.prompt_tokens, kind="prompt")
        metrics.inc("novashop_llm_tokens_total", response.usage.completion_tokens, kind="completion")
        metrics.inc("novashop_llm_calls_total", response.usage.llm_calls)


def _log_summary(req: ChatRequest, response: ChatResponse, started: float, fallback: bool) -> None:
    """One line per chat message, easy to grep or ship to a log tool (no message text: it may hold PII)."""
    _record(response, time.perf_counter() - started, fallback)
    usage = response.usage
    log.info(
        "chat request_id=%s conversation=%s engine=%s route=%s tool=%s intent=%s safety=%s "
        "fallback=%s files=%d latency_ms=%d tokens=%s llm_calls=%s",
        REQUEST_ID.get(), req.conversation_id, response.engine,
        ">".join(response.route) or "-", response.tool or "-", response.intent or "-", response.safety or "-",
        fallback, len(response.files), (time.perf_counter() - started) * 1000,
        usage.total_tokens if usage else "-", usage.llm_calls if usage else "-",
    )


EventSink = Callable[[dict[str, Any]], None]


@dataclass
class Checked:
    """A message that passed the request checks: refused by the safety gate, or with its files linked."""
    started: float
    refusal: ChatResponse | None = None
    files: list[StoredFile] = field(default_factory=list)


async def check(req: ChatRequest) -> Checked:
    """Safety gate, then the attached files (404 if one isn't this customer's)."""
    settings = get_settings()
    started = time.perf_counter()
    if settings.safety_gate:
        verdict = safety_service.check(req.message)
        if verdict.ok and settings.safety_moderation:
            verdict = await asyncio.to_thread(safety_service.moderate, req.message)
        if not verdict.ok:
            log.info("Safety gate refused a message: %s/%s", verdict.category, verdict.rule)
            safety_service.log_blocked(verdict, req.message, req.conversation_id)
            return Checked(started, refusal=_refusal(req, verdict))
    files = upload_service.link_to_conversation(req.attachment_ids, req.conversation_id) if req.attachment_ids else []
    return Checked(started, files=files)


async def answer(req: ChatRequest, checked: Checked, on_event: EventSink | None = None) -> ChatResponse:
    if checked.refusal:
        _log_summary(req, checked.refusal, checked.started, fallback=False)
        return checked.refusal
    response, fallback = await _answer(req, checked.files, on_event)
    reply, hidden = safety_service.redact(response.reply)  # never echo a card number, password or key back
    if hidden:
        log.warning("Masked %d piece(s) of sensitive data in a reply", hidden)
        metrics.inc("novashop_replies_masked_total", hidden)
    response = response.model_copy(update={"reply": reply,
                                           "files": [Attachment(**f.public()) for f in checked.files]})
    _log_summary(req, response, checked.started, fallback)
    return response


async def handle_message(req: ChatRequest) -> ChatResponse:
    return await answer(req, await check(req))


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_message(req: ChatRequest, checked: Checked) -> AsyncIterator[str]:
    """The reply as Server-Sent Events. Agent tools and LLM chunks may report from worker threads, so
    events go through a queue on this event loop."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    masker = safety_service.StreamMasker()  # the draft is masked too, not only the final reply

    def emit(event: dict[str, Any]) -> None:
        if event.get("type") == "delta":
            text = masker.feed(event.get("text", ""))
            if not text:
                return
            event = {**event, "text": text}
        loop.call_soon_threadsafe(queue.put_nowait, event)

    if not checked.refusal:
        yield _sse("step", {"type": "step", "gate": "passed"})
    # the answer keeps running if the client goes away, so the conversation history stays complete
    task = asyncio.ensure_future(answer(req, checked, on_event=emit))
    while not task.done():
        getter = asyncio.ensure_future(queue.get())
        await asyncio.wait({getter, task}, return_when=asyncio.FIRST_COMPLETED)
        if getter.done():
            event = getter.result()
            yield _sse(event["type"], event)
        else:
            getter.cancel()
    await asyncio.sleep(0)  # let events scheduled from other threads land in the queue
    while not queue.empty():
        event = queue.get_nowait()
        yield _sse(event["type"], event)
    try:
        response = task.result()
    except Exception:
        log.exception("Streaming chat failed")
        yield _sse("error", {"type": "error", "detail": "Sorry, something went wrong on our side. Please try again."})
        return
    yield _sse("done", response.model_dump(mode="json"))


async def _answer(req: ChatRequest, files: list[StoredFile],
                  on_event: EventSink | None = None) -> tuple[ChatResponse, bool]:
    """The reply, and whether the keyword router stood in for the agents (fallback)."""
    settings = get_settings()
    fallback = False
    if settings.use_agents:
        from app.agents.runner import conversations, run_chat  # imports CrewAI only when it's used

        # "Where is order NV558721?" needs one lookup, not three OpenAI calls: answer it from orders.xlsx
        quick = None if files or not settings.quick_order_status else rules_router.quick_order_status(req)
        if quick:
            await conversations.append(req.conversation_id,
                                       ("user", req.message), ("assistant", quick.reply))
            return quick, False
        try:
            return await run_chat(req, note=attachment_note(files), on_event=on_event), False
        except Exception as e:
            if settings.chat_engine == "agents":
                raise
            if isinstance(e, TimeoutError):
                log.warning("Agent crew took longer than CHAT_TIMEOUT_S=%gs; answering with the keyword router",
                            settings.chat_timeout_s)
            else:
                log.exception("Agent crew failed; answering with the keyword router instead")
            fallback = True
    response = rules_router.route(req)
    if files:
        response = response.model_copy(update={"reply": response.reply + (
            " I've saved your attachment with this conversation: it's included automatically if you contact "
            "our support team.")})
    return response, fallback
