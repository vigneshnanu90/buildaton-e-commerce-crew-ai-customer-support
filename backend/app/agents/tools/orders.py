"""Order Agent tools: the customer's orders in the orders workbook."""

from app.customer import CUSTOMER
from app.schemas.actions import OrderAction
from app.schemas.orders import STATUS_RANK, OrderCreate, OrderStatus, OrderUpdate, PaymentStatus
from app.services import actions_service, orders_service

from .common import CONVERSATION, _dump, _product_id, _run


def get_order(order_id: str) -> str:
    """Get one order with its status, ETA, shipping address and timeline. order_id looks like NV558721."""
    return _run(lambda: orders_service.get_order(order_id))


OPEN_STATUSES = ("placed", "processing", "shipped", "out_for_delivery")


def list_my_orders() -> str:
    """List the customer's orders. Open orders come first, the one furthest along first (out for
    delivery, then shipped, ...; ties: the one due soonest), then the rest newest first. The first open
    order has furthest_along = true: when the customer just says "my order", that's the one they mean."""
    def action():
        orders = orders_service.list_orders()  # newest first
        open_ = sorted((o for o in orders if o.status in OPEN_STATUSES),
                       key=lambda o: (-STATUS_RANK.get(o.status, 0), o.eta or "9999"))
        ranked = [_dump(o) for o in open_ + [o for o in orders if o.status not in OPEN_STATUSES]]
        if open_:
            ranked[0]["furthest_along"] = True
        return ranked
    return _run(action)


def find_orders(query: str = "", status: list[OrderStatus] | None = None,
                payment_status: list[PaymentStatus] | None = None) -> str:
    """Search the customer's orders in the orders workbook when they don't give an order ID:
    by product ("my headphones order"), product description, tracking number, carrier or payment method,
    and/or filter by one or more order statuses or payment statuses. Examples: on the way = status
    ["shipped", "out_for_delivery"]; not paid yet = payment_status ["pending", "failed"]; payment
    problem = ["failed", "pending"]; open orders = ["placed", "processing", "shipped", "out_for_delivery"].
    Returns matching orders (with product description, payment and tracking details), best match first."""
    return _run(lambda: orders_service.search_orders(query, status, payment_status))


def place_order(product: str, quantity: int = 1, shipping_address: str | None = None) -> str:
    """Place a new order for a product (product ID like P-3001, or its name). Only when the customer clearly
    asks to buy. Out-of-stock products return an error with substitutes from other brands."""
    return _run(lambda: orders_service.create_order(OrderCreate(
        product_id=_product_id(product), quantity=quantity,
        customer_email=CUSTOMER.email, shipping_address=shipping_address)))


def update_shipping_address(order_id: str, address: str) -> str:
    """Change the shipping address of an order. Only possible before the order ships."""
    return _run(lambda: orders_service.update_order(order_id, OrderUpdate(shipping_address=address)))


def _ask_to_confirm(action: OrderAction, order_id: str) -> str:
    def run():
        pending, order = actions_service.request(action, order_id, CONVERSATION.get())
        verb = actions_service.VERB[action]
        return {
            "needs_confirmation": True, "action": pending.model_dump(), "order": _dump(order),
            "next_step": (f"Nothing has changed yet. Tell the customer to press Confirm on the card below to "
                          f"{verb} order {pending.order_id} (or Keep my order). Don't say it was {verb}ed."
                          + (" Deleting only removes the record: it doesn't stop or refund an open order."
                             if action == "delete_order" else "")),
        }
    return _run(run)


def cancel_order(order_id: str) -> str:
    """Cancel an order (stops it and refunds a paid order). Only possible before it ships; after that the
    customer must refuse the delivery or start a return. Nothing changes until the customer presses
    Confirm on the card this shows."""
    return _ask_to_confirm("cancel_order", order_id)


def delete_order(order_id: str) -> str:
    """Delete an order record from the order history. Only when the customer explicitly asks to remove or
    delete the order; to stop an order, use cancel_order. Nothing changes until the customer presses
    Confirm on the card this shows."""
    return _ask_to_confirm("delete_order", order_id)
