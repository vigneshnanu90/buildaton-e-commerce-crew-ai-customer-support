"""Shared helpers for the agent tools: JSON results, the order view the model reads, and the
trimmed copy of tool results sent back to the model (for_model)."""

import json
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

from pydantic import BaseModel, ValidationError

from app.errors import ConflictError, DetailedConflictError, NotFoundError, StoreUnavailableError
from app.schemas.orders import Order
from app.services import catalog_service
from app.services.orders_service import AFTER_SHIPPING_ADDRESS, AFTER_SHIPPING_CANCEL
from app.utils import is_overdue, relative_day

# The chat's conversation_id, so an escalation sent from a tool carries the files attached in that chat.
CONVERSATION: ContextVar[str | None] = ContextVar("conversation_id", default=None)


def _order_view(order: Order) -> dict:
    """The order plus facts the model shouldn't have to work out: day-accurate dates and what the
    customer can still do (policy wording from the FAQ documents)."""
    data = order.model_dump()
    delivered = next((e.at for e in order.timeline if e.status == "delivered" and not e.estimated), None)
    data["eta_text"] = relative_day(order.eta)
    if is_overdue(order.status, order.eta):  # say so plainly instead of "expected yesterday"
        data["eta_text"] += ": past its expected day, so it's running late; no new date yet"
    data["delivered_text"] = relative_day(delivered)
    if order.status in ("placed", "processing"):
        data["customer_can"] = ["change the shipping address", "change the quantity", "cancel the order"]
    elif order.status == "cancelled":
        data["customer_can"] = ["place a new order"]
    else:
        data["customer_cannot"] = ["change the shipping address", "change the quantity", "cancel the order"]
        data["customer_can"] = (
            (["nothing more: it was returned and refunded"] if order.payment_status == "refunded"
             else ["start a return within 30 days of delivery", "ask for an exchange"]) if order.status == "delivered"
            else [f"for a new address: {AFTER_SHIPPING_ADDRESS}", f"instead of cancelling: {AFTER_SHIPPING_CANCEL}"])
    data["payment_note"] = {
        "pending": "Not paid yet (cash on delivery is paid to the courier at delivery).",
        "failed": "The payment failed, so the order is on hold until it is paid. Offer to connect them with support.",
        "refunded": "The payment was refunded to the original payment method.",
    }.get(order.payment_status or "")
    if not order.tracking_number:
        data["tracking_note"] = "No tracking number yet: it is added when the order ships."
    return data


# Order fields the model never needs: the card under the reply shows them (they stay in the run log,
# which builds the cards), and the customer is always the signed-in one.
_CARD_ONLY = ("product_image", "customer_email")
# In a list of orders the model picks one and names it; get_order gives the full detail when needed.
_LIST_ONLY_KEEP = ("order_id", "product_name", "quantity", "total", "status", "eta_text", "delivered_text",
                   "payment_status", "carrier", "tracking_number", "customer_can", "furthest_along")


def _compact_order(data: dict, in_list: bool) -> dict:
    if in_list:
        return {k: data[k] for k in _LIST_ONLY_KEEP if data.get(k) is not None}
    out = {k: v for k, v in data.items() if k not in _CARD_ONLY and k != "timeline" and v is not None}
    # the timeline as one line per step reached: "Shipped: 2026-12-04"
    out["history"] = [f"{e['label']}: {(e['at'] or '')[:10]}" for e in data.get("timeline", [])
                      if e.get("at") and not e.get("estimated")]
    return out


def for_model(content: str) -> str:
    """What the agent reads from a tool result. Orders are cut down to what it needs to answer: tool
    results are resent on every later LLM call of the turn, so a full order (timeline, image, email)
    costs tokens again and again. The full result still goes to the run log for the UI cards."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return content
    if isinstance(data, dict) and "order_id" in data and "timeline" in data:
        data = _compact_order(data, in_list=False)
    elif isinstance(data, list) and data and all(isinstance(o, dict) and "timeline" in o for o in data):
        data = [_compact_order(o, in_list=len(data) > 1) for o in data]
    else:
        return content
    return json.dumps(data, ensure_ascii=False)


def _dump(value: Any) -> Any:
    if isinstance(value, Order):
        return _order_view(value)
    if isinstance(value, BaseModel):
        return value.model_dump()
    if isinstance(value, list):
        return [_dump(v) for v in value]
    return value


def _run(action: Callable[[], Any]) -> str:
    try:
        return json.dumps(_dump(action()), ensure_ascii=False)
    except DetailedConflictError as e:  # out of stock (+ substitutes), duplicate ticket (+ the open ticket)
        return json.dumps({"error": str(e), **e.extra}, ensure_ascii=False)
    except (NotFoundError, ConflictError, StoreUnavailableError, ValidationError) as e:
        return json.dumps({"error": str(e)})


def _product_id(product: str) -> str:
    """Accept a product ID (P-3001) or a name ('packing cubes')."""
    text = product.strip()
    if text.upper().startswith("P-"):
        return text.upper()
    match = catalog_service.find_product_in_text(text)
    if not match:
        close = catalog_service.search_products(text, limit=5)
        hint = f" Closest: {', '.join(f'{p.name} ({p.product_id})' for p in close)}." if close else ""
        raise NotFoundError(f"No product matches '{product}'.{hint} Use list_products to search the catalog.")
    return match.product_id

