"""Order changes the customer must confirm: cancelling or deleting an order from chat.

    agent calls cancel_order / delete_order ──► request(): checks it's allowed, saves a "pending" row,
                                                 the chat shows a card with Confirm / Keep my order
    customer presses Confirm ──► confirm(): checks again (the order may have shipped meanwhile), then
                                  cancels or deletes in the same transaction ──► "confirmed"
    customer presses Keep ──► decline() ──► "declined";  no answer in ACTION_CONFIRM_MINUTES ──► "expired"

So a misread "cancel it" never changes an order by itself. Every row stays in orders.xlsx → `actions`
as the action log (what, which order, which conversation, when asked, when decided, outcome); the
REST API's own cancel/delete are logged there too (source "api").
"""

from datetime import timedelta

from app import metrics
from app.config import get_settings
from app.errors import ConflictError, NotFoundError
from app.schemas.actions import ActionResult, OrderAction, PendingAction
from app.services import orders_service
from app.storage.stores import orders_store
from app.storage.xlsx_store import Transaction
from app.utils import digits, now_iso, parse_iso

VERB = {"cancel_order": "cancel", "delete_order": "delete"}


def _to_action(row: dict) -> PendingAction:
    return PendingAction(**{k: row.get(k) for k in PendingAction.model_fields if row.get(k) is not None})


def _expired(row: dict) -> bool:
    expires = parse_iso(row.get("expires_at"))
    now = parse_iso(now_iso())
    return bool(expires and now and now >= expires)


def request(action: OrderAction, order_id: str, conversation_id: str | None = None) -> tuple[PendingAction, object]:
    """Save a pending cancel/delete and return it with the order. Raises NotFoundError / ConflictError
    when it can't be done at all (unknown order, already shipped or cancelled), so the agent can say why
    right away instead of showing a card that would fail."""
    with orders_store().transaction() as tx:
        order = orders_service._load(tx, order_id)
        if action == "cancel_order":
            orders_service.check_cancellable(order)
        table = tx.table("actions")
        # asking twice in the same chat reuses the open request instead of stacking cards
        for row in table.find(order_id=order.order_id, action=action, status="pending"):
            if row.get("conversation_id") == conversation_id and not _expired(row):
                return _to_action(row), order
        row = {
            "action_id": "ACT-" + digits(8), "created_at": now_iso(), "action": action,
            "order_id": order.order_id, "status": "pending", "source": "chat", "conversation_id": conversation_id,
            "expires_at": now_iso(timedelta(minutes=get_settings().action_confirm_minutes)),
        }
        table.append(row)
    metrics.inc("novashop_order_actions_total", action=action, decision="requested")
    return _to_action(row), order


def _pending(tx: Transaction, action_id: str) -> tuple[dict, Exception | None]:
    """The pending row, or the error to raise once the transaction is saved (a write followed by an
    exception inside the transaction would be thrown away, and the expiry must be recorded)."""
    row = tx.table("actions").first(action_id=action_id.strip().upper())
    if not row:
        return {}, NotFoundError(f"Action {action_id} not found")
    if row["status"] == "pending" and _expired(row):
        tx.table("actions").update({"action_id": row["action_id"]}, {"status": "expired", "decided_at": now_iso()})
        metrics.inc("novashop_order_actions_total", action=row["action"], decision="expired")
        return row, ConflictError(f"This request to {VERB[row['action']]} order {row['order_id']} expired. "
                                  "Ask again in the chat if you still want it.")
    if row["status"] != "pending":
        return row, ConflictError(f"This request was already {row['status']}.")
    return row, None


def confirm(action_id: str) -> ActionResult:
    error: Exception | None = None
    with orders_store().transaction() as tx:
        row, error = _pending(tx, action_id)
        if not error:
            order_id, action = row["order_id"], row["action"]
            try:
                if action == "cancel_order":
                    order = orders_service.cancel_in(tx, order_id)
                    message = f"Order {order_id} is cancelled." + (
                        " The payment is refunded to the original payment method."
                        if order.payment_status == "refunded" else "")
                else:
                    orders_service.delete_in(tx, order_id)
                    order = None
                    message = f"Order {order_id} was deleted from your order history."
                changes = {"status": "confirmed", "decided_at": now_iso(), "detail": message}
                tx.table("actions").update({"action_id": row["action_id"]}, changes)
            except (ConflictError, NotFoundError) as e:  # it shipped (or vanished) since the customer asked
                error = e
                tx.table("actions").update({"action_id": row["action_id"]}, {
                    "status": "declined", "decided_at": now_iso(), "detail": f"not possible any more: {e}"})
    if error:
        raise error
    metrics.inc("novashop_order_actions_total", action=action, decision="confirmed")
    return ActionResult(action=_to_action({**row, **changes}), order=order, message=message)


def decline(action_id: str) -> ActionResult:
    with orders_store().transaction() as tx:
        row, error = _pending(tx, action_id)
        if not error:
            message = f"Okay, order {row['order_id']} stays as it is."
            changes = {"status": "declined", "decided_at": now_iso(), "detail": "the customer kept the order"}
            tx.table("actions").update({"action_id": row["action_id"]}, changes)
            order = orders_service._load(tx, row["order_id"])
    if error:
        raise error
    metrics.inc("novashop_order_actions_total", action=row["action"], decision="declined")
    return ActionResult(action=_to_action({**row, **changes}), order=order, message=message)


def list_actions(limit: int = 100) -> list[PendingAction]:
    """The action log, newest first."""
    with orders_store().transaction() as tx:
        rows = tx.table("actions").all()
    # newest first; rows written later win ties (created_at has one-second precision)
    ordered = sorted(enumerate(rows), key=lambda ir: (ir[1]["created_at"], ir[0]), reverse=True)
    return [_to_action(r) for _, r in ordered[:limit]]


def pending_count() -> int:
    with orders_store().transaction() as tx:
        return sum(1 for r in tx.table("actions").all() if r.get("status") == "pending" and not _expired(r))
