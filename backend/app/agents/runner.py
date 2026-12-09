"""Runs the CrewAI flow for one chat message and turns the run into a ChatResponse for the UI.

- Each request builds a fresh SupportFlow (and agents), so the Managing Agent always speaks first.
- The conversation so far (last N turns, kept in memory per conversation_id) goes into the task.
- Tool results from the run log become UI attachments (order / cart / FAQ / escalation cards); the agent
  that wrote the final text and the last tool used fill `agent` and `tool`, which drive the
  "Behind the reply" trace.
"""

import asyncio
import json
import logging
import re
from collections import OrderedDict, deque
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from functools import lru_cache
from typing import Any

from crewai import LLM
from crewai.llms.base_llm import BaseLLM
from pydantic import ValidationError

from app.agents import streaming, usage
from app.agents.crew import AGENT_LABEL, MANAGING, RunLog, Step, SupportFlow
from app.agents.fast_route import fast_route
from app.agents.suggestions import order_suggestions
from app.agents.tools import CONVERSATION, TOOL_SOURCE
from app.config import get_settings
from app.schemas.actions import PendingAction
from app.schemas.cart import Cart, Product
from app.schemas.chat import (
    CartAttachment,
    ChatRequest,
    ChatResponse,
    ConfirmActionAttachment,
    EscalationFormAttachment,
    EscalationTicketAttachment,
    FaqAttachment,
    KnowledgeSavedAttachment,
    OrderAttachment,
    ProductsAttachment,
    TokenUsage,
)
from app.schemas.escalations import EscalationTicket
from app.schemas.faqs import Faq
from app.schemas.orders import Order
from app.utils import short_id

log = logging.getLogger(__name__)

SUGGESTIONS = {
    "orders_xlsx": ["Change my address", "Return this item", "Talk to a human"],
    "cart": ["Add a power bank to my cart", "Remove an item", "Where is my order?"],
    "faq_docs": ["That didn't help, talk to a human", "Where is my order?"],
    "gmail_escalation": ["Where is my order?", "Return policy"],
    None: ["Is my order on the way?", "Show my cart", "Return policy", "Talk to a human"],
}


def _llm(stream: bool) -> BaseLLM:
    s = get_settings()
    kwargs: dict[str, Any] = {"model": s.openai_model, "api_key": s.openai_api_key, "timeout": s.openai_timeout_s}
    if s.openai_temperature is not None:
        kwargs["temperature"] = s.openai_temperature
    if s.openai_base_url:
        kwargs["base_url"] = s.openai_base_url
    if stream:
        kwargs["stream"] = True  # text arrives in chunks (LLMStreamChunkEvent); usage is still counted
    return LLM(**kwargs)


@lru_cache
def get_llm() -> BaseLLM:
    return _llm(stream=False)


@lru_cache
def get_stream_llm() -> BaseLLM:
    """The LLM for POST /api/chat/stream: same model and settings, streaming its text."""
    return _llm(stream=True)


# ---- conversation memory ----------------------------------------------------------------------

class ConversationStore:
    """In-memory history: conversation_id -> recent (role, text) pairs. Least recently used is dropped first."""

    def __init__(self, max_conversations: int = 500):
        self._data: OrderedDict[str, deque[tuple[str, str]]] = OrderedDict()
        self._max = max_conversations
        self._lock = asyncio.Lock()

    async def get(self, conversation_id: str) -> list[tuple[str, str]]:
        async with self._lock:
            return list(self._data.get(conversation_id, ()))

    async def append(self, conversation_id: str, *turns: tuple[str, str]) -> None:
        async with self._lock:
            history = self._data.pop(conversation_id, None) or deque(maxlen=2 * get_settings().chat_history_turns)
            history.extend(turns)
            self._data[conversation_id] = history
            while len(self._data) > self._max:
                self._data.popitem(last=False)


conversations = ConversationStore()


# ---- run -> ChatResponse ----------------------------------------------------------------------

def _json(content: str) -> dict:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _attachment(tool: str, content: str):
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return []
    try:
        if isinstance(data, dict) and data.get("error"):
            # errors that still carry something to show: substitutes for an out-of-stock product,
            # or the open ticket that a duplicate escalation was refused for
            if data.get("substitutes"):
                return [ProductsAttachment(products=[Product.model_validate(p) for p in data["substitutes"]],
                                           out_of_stock=Product.model_validate(data["product"]) if data.get("product") else None)]
            if data.get("ticket"):
                return [EscalationTicketAttachment(ticket=EscalationTicket.model_validate(data["ticket"]), duplicate=True)]
            return []
        if tool == "find_substitutes" and data.get("substitutes") is not None:
            return [ProductsAttachment(products=[Product.model_validate(p) for p in data["substitutes"]],
                                       out_of_stock=Product.model_validate(data["product"]) if not data.get("in_stock") else None)]
        if tool == "list_products" and isinstance(data, list) and data:
            return [ProductsAttachment(products=[Product.model_validate(p) for p in data[:6]])]
        if tool in ("cancel_order", "delete_order") and data.get("needs_confirmation"):
            return [ConfirmActionAttachment(action=PendingAction.model_validate(data["action"]),
                                            order=Order.model_validate(data["order"]))]
        if tool in ("get_order", "place_order", "update_shipping_address"):
            return [OrderAttachment(order=Order.model_validate(data))]
        if tool in ("list_my_orders", "find_orders"):
            return [OrderAttachment(order=Order.model_validate(o)) for o in data]  # narrowed in _to_response
        if tool in ("view_cart", "add_to_cart", "set_cart_quantity", "remove_from_cart"):
            return [CartAttachment(cart=Cart.model_validate(data))]
        if tool == "search_faqs" and data.get("matches"):
            return [FaqAttachment(faqs=[Faq.model_validate(f) for f in data["matches"]],
                                  match=data["match"], retrieval="vector")]
        if tool == "record_answer" and data.get("faq"):
            return [KnowledgeSavedAttachment(faq=Faq.model_validate(data["faq"]), created=data["created"])]
        if tool == "show_escalation_form":
            if data.get("existing_ticket"):
                return [EscalationTicketAttachment(ticket=EscalationTicket.model_validate(data["existing_ticket"]),
                                                   duplicate=True)]
            return [EscalationFormAttachment(order_id=data.get("order_id"))]
        if tool == "escalate_to_human":
            return [EscalationTicketAttachment(ticket=EscalationTicket.model_validate(data))]
    except ValidationError:
        log.warning("Tool %s returned data that doesn't fit its UI card", tool)
    return []


LIST_TOOLS = ("list_my_orders", "find_orders")

# "Where's my order?": one order, no ID. The customer means the open order furthest along, so only its card
# is shown, even when the reply also names another order (the prompt says not to, but the model sometimes
# does: live E2E run #4). "my orders" (plural) and "my order history" still show the orders the reply names.
_ONE_ORDER = re.compile(r"\b(?:my|the) (?:order|package|parcel|delivery)\b(?! history)", re.I)
_ORDER_ID = re.compile(r"\bNV\d{6}\b", re.I)


def _furthest_along(content: str) -> str | None:
    """The card key of the order list_my_orders marked furthest_along, if any."""
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    return next((f"order:{o['order_id']}" for o in data if isinstance(o, dict) and o.get("furthest_along")), None)


def _mentioned(order: Order, reply: str) -> bool:
    """Does the reply talk about this order (its ID, or most of its product name)?"""
    text = reply.lower()
    if order.order_id.lower() in text:
        return True
    words = [w for w in re.findall(r"[a-z]+", order.product_name.lower()) if len(w) > 2 and w not in ("set", "pack", "for")]
    return bool(words) and sum(w in text for w in words) >= min(2, len(words))


def _suggestions(source: str | None, attachments: list) -> list[str]:
    """Chips under the reply. For a reply about one order they follow its status (see order_suggestions)."""
    orders = [a.order for a in attachments if a.type == "order"]
    if source == "orders_xlsx" and len(orders) == 1:
        return order_suggestions(orders[0])
    return SUGGESTIONS.get(None if source == "router" else source, SUGGESTIONS[None])


def _to_response(log: RunLog, message: str = "") -> ChatResponse:
    route: list[str] = []
    last_tool: str | None = None
    attachments: dict[str, Any] = {}  # one card per kind (orders by id); later results win
    reply, speaker = None, MANAGING
    answered_from_faq = True
    listed: list[str] = []      # order cards that came from a list/search, not a single-order lookup
    furthest: str | None = None  # the order list_my_orders marked furthest_along

    for step in log.steps:
        if step.agent in AGENT_LABEL and (not route or route[-1] != step.agent):
            route.append(step.agent)
        if step.kind == "tool" and not step.is_error:
            last_tool = step.name
            if step.name == "record_answer":
                answered_from_faq = _json(step.content).get("based_on") == "faq"
            if step.name == "list_my_orders":
                furthest = _furthest_along(step.content)
            for a in _attachment(step.name, step.content):
                key = f"{a.type}:{a.order.order_id}" if a.type in ("order", "confirm_action") else a.type
                if step.name in LIST_TOOLS:
                    if key not in attachments:
                        listed.append(key)
                elif key in listed:
                    listed.remove(key)  # looked up on its own: always show it
                attachments.pop(key, None)
                attachments[key] = a
        elif step.kind == "reply":
            reply, speaker = step.content, step.agent
        elif step.kind == "handoff":
            speaker = step.name

    for key in [k for k in attachments if k.startswith("confirm_action:")]:
        attachments.pop("order" + key[len("confirm_action"):], None)  # the confirm card shows the order already
    if listed:  # from a list/search: show the orders the reply talks about, else the first three
        if furthest in listed and furthest in attachments and _ONE_ORDER.search(message) \
                and not _ORDER_ID.search(message):
            keep = [furthest]  # "my order": just the one furthest along
        else:
            keep = [k for k in listed if k in attachments and _mentioned(attachments[k].order, reply or "")]
            keep = keep or [k for k in listed if k in attachments][:3]
        for k in listed:
            if k not in keep:
                attachments.pop(k, None)
    if not answered_from_faq and "faq" in attachments:  # the FAQs shown were only related, not the answer
        attachments["faq"] = attachments["faq"].model_copy(update={"used": False})
    source = TOOL_SOURCE.get(last_tool) if last_tool else None
    if source is None and speaker == MANAGING:
        source = "router"
    return ChatResponse(
        message_id=short_id("msg_"),
        reply=reply or "Sorry, I couldn't finish that. Could you rephrase, or ask to talk to a human?",
        agent=AGENT_LABEL[speaker],
        tool=source,
        intent=last_tool or ("smalltalk" if speaker == MANAGING else None),
        attachments=list(attachments.values()),
        suggestions=_suggestions(source, list(attachments.values())),
        engine="agents",
        route=route,
        usage=TokenUsage(**log.usage) if log.usage else None,
    )


# What the streaming endpoint is told while the agents work (see chat_service.stream_message).
ChatEvent = dict[str, Any]


def _step_event(step: Step) -> ChatEvent | None:
    agent = AGENT_LABEL.get(step.agent)
    if step.kind == "turn":
        return {"type": "step", "agent": agent}
    if step.kind == "tool":
        return {"type": "step", "agent": agent, "tool": step.name, "source": TOOL_SOURCE.get(step.name),
                "error": step.is_error}
    if step.kind == "handoff":
        return {"type": "step", "agent": agent, "handoff": AGENT_LABEL.get(step.name)}
    return None  # the reply itself arrives as text deltas and in the final response


async def run_chat(req: ChatRequest, llm: BaseLLM | None = None, note: str = "",
                   on_event: Callable[[ChatEvent], None] | None = None) -> ChatResponse:
    """`note` is appended to the customer's message for the agents (e.g. which files were attached).
    With `on_event`, progress is reported while the agents work: a "step" event for every agent turn,
    tool call and handoff, and "delta" events with the reply text as the model streams it."""
    key = req.conversation_id
    history = await conversations.get(key)
    message = req.message + note

    token = CONVERSATION.set(req.conversation_id)
    try:
        flow = SupportFlow(llm or (get_stream_llm() if on_event else get_llm()))  # tools capture user + conversation here
        follow: AbstractContextManager[None] = nullcontext()
        if on_event:
            emit = on_event

            def on_step(step: Step) -> None:
                event = _step_event(step)
                if event:
                    emit(event)
            flow.log.listener = on_step
            follow = streaming.follow(flow.agent_ids, lambda text: emit({"type": "delta", "text": text}))
        with follow, usage.count_into(flow.log):
            # bounded: a hung LLM call raises TimeoutError, which chat_service turns into the rules fallback
            routed_to = fast_route(req.message) if get_settings().fast_routing else None
            await asyncio.wait_for(flow.kickoff_async(inputs={"message": message, "history": history,
                                                              "routed_to": routed_to}),
                                   get_settings().chat_timeout_s)
    finally:
        CONVERSATION.reset(token)
    response = _to_response(flow.log, req.message)

    await conversations.append(key, ("user", message), ("assistant", response.reply))
    return response
