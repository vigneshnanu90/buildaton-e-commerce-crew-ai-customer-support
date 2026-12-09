"""Sample data written into the xlsx workbooks and Markdown FAQ documents: the 200-product catalog
(app/catalog_seed.py) and 16 orders for the demo customer (app/customer.py) covering every order status
and payment status, all in rupees. The first three orders and the cart match the UI's mock mode
(frontend/src/lib/mock-data.ts)."""

from datetime import datetime, timedelta

from app.catalog_seed import CATALOG
from app.config import Settings, get_settings
from app.customer import CUSTOMER
from app.faq_seed import FAQ_DOCS
from app.schemas.orders import STATUS_LABEL, STATUS_RANK
from app.storage.stores import cart_store, escalations_store, orders_store, safety_store

EMAIL = CUSTOMER.email
HOME = CUSTOMER.address

ORDERS: list[dict] = []
ORDER_EVENTS: list[dict] = []


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _event(order_id, status, at, estimated=False):
    return {"order_id": order_id, "status": status, "label": STATUS_LABEL[status], "at": at, "estimated": estimated}


def _add(order_id, product_id, qty, ordered_at, status, *, eta=None, delivered_at=None, cancelled_at=None,
         payment=("Visa •••• 4242", "paid"), tracking=(None, None), address=HOME, events=None, email=EMAIL):
    """One order row plus its timeline. Unless `events` is given, the timeline is built from the status:
    steps already reached get times, the next ones stay open and delivery shows the ETA."""
    p = next(c for c in CATALOG if c["product_id"] == product_id)
    ORDERS.append({
        "order_id": order_id, "customer_email": email, "product_id": product_id, "product_name": p["name"],
        "product_image": p["image"], "product_description": p["description"], "quantity": qty,
        "unit_price": p["price"], "total": round(p["price"] * qty, 2), "currency": "INR", "ordered_at": ordered_at,
        "status": status, "eta": eta, "shipping_address": address, "payment_method": payment[0],
        "payment_status": payment[1], "carrier": tracking[0], "tracking_number": tracking[1],
        "updated_at": cancelled_at or delivered_at or ordered_at,
    })
    if events is not None:
        ORDER_EVENTS.extend(_event(order_id, *e) for e in events)
        return
    t = datetime.fromisoformat(ordered_at.replace("Z", ""))
    ORDER_EVENTS.append(_event(order_id, "placed", ordered_at))
    if status == "cancelled":
        ORDER_EVENTS.append(_event(order_id, "cancelled", cancelled_at))
        return
    rank = STATUS_RANK[status]
    end = datetime.fromisoformat((delivered_at or eta).replace("Z", ""))
    steps = {
        "processing": _iso(t + timedelta(minutes=25)),
        "shipped": _iso(t + timedelta(days=1, hours=2)),
        "out_for_delivery": _iso(end.replace(hour=8, minute=5)),
        "delivered": delivered_at,
    }
    for s in ("processing", "shipped", "out_for_delivery", "delivered"):
        if STATUS_RANK[s] <= rank:
            ORDER_EVENTS.append(_event(order_id, s, steps[s]))
        elif s == "delivered":
            ORDER_EVENTS.append(_event(order_id, s, eta, estimated=True))
        elif s == "shipped":
            ORDER_EVENTS.append(_event(order_id, s, None))


# The three orders the UI's mock mode also has (fixed timelines).
_add("NV558721", "P-1001", 1, "2026-12-02T17:02:00Z", "out_for_delivery", eta="2026-12-07T20:00:00Z",
     tracking=("UPS", "1Z999AA10123456784"), events=[
         ("placed", "2026-12-02T17:02:00Z"), ("processing", "2026-12-02T17:10:00Z"),
         ("out_for_delivery", "2026-12-06T08:17:00Z"), ("delivered", "2026-12-07T20:00:00Z", True)])
_add("NV553104", "P-1002", 1, "2026-11-25T10:14:00Z", "delivered", delivered_at="2026-11-28T15:40:00Z",
     tracking=("FedEx", "771234567890"), events=[
         ("placed", "2026-11-25T10:14:00Z"), ("processing", "2026-11-25T10:32:00Z"),
         ("shipped", "2026-11-26T09:00:00Z"), ("delivered", "2026-11-28T15:40:00Z")])
_add("NV549870", "P-1003", 1, "2026-12-05T13:20:00Z", "processing", eta="2026-12-10T20:00:00Z",
     payment=("PayPal", "paid"), events=[
         ("placed", "2026-12-05T13:20:00Z"), ("processing", "2026-12-05T14:02:00Z"),
         ("shipped", None), ("delivered", "2026-12-10T20:00:00Z", True)])

# More order history: every status and payment status.
_add("NV525617", "P-1010", 1, "2026-12-05T08:10:00Z", "placed", eta="2026-12-11T20:00:00Z",
     payment=("Cash on delivery", "pending"))
_add("NV522340", "P-3001", 1, "2026-12-04T22:40:00Z", "placed", eta="2026-12-10T20:00:00Z",
     payment=("Mastercard •••• 5521", "failed"))
_add("NV561230", "P-1004", 1, "2026-12-04T09:30:00Z", "shipped", eta="2026-12-08T20:00:00Z",
     payment=("Mastercard •••• 5521", "paid"), tracking=("DHL", "4930229107"))
_add("NV547812", "P-1005", 2, "2026-12-03T19:45:00Z", "shipped", eta="2026-12-09T20:00:00Z",
     payment=("Apple Pay", "paid"), tracking=("USPS", "9400111899223344556677"))
_add("NV509731", "P-1002", 1, "2026-12-03T12:00:00Z", "processing", eta="2026-12-09T20:00:00Z",
     payment=("Mastercard •••• 5521", "paid"), address="Flat 4B, 22 MG Road, Bengaluru 560001")
_add("NV542095", "P-1006", 1, "2026-12-01T11:05:00Z", "cancelled", cancelled_at="2026-12-01T15:30:00Z",
     payment=("Visa •••• 4242", "refunded"))
_add("NV512985", "P-3003", 1, "2026-11-30T10:00:00Z", "cancelled", cancelled_at="2026-11-30T10:45:00Z",
     payment=("PayPal", "refunded"))
_add("NV538764", "P-1007", 1, "2026-11-29T16:20:00Z", "delivered", delivered_at="2026-12-02T13:05:00Z",
     payment=("PayPal", "paid"), tracking=("UPS", "1Z999AA10198765432"))
_add("NV536201", "P-3002", 1, "2026-11-28T09:15:00Z", "delivered", delivered_at="2026-12-01T11:20:00Z",
     tracking=("UPS", "1Z999AA10155501234"))
_add("NV531458", "P-1008", 1, "2026-11-22T18:40:00Z", "delivered", delivered_at="2026-11-26T16:10:00Z",
     payment=("Mastercard •••• 5521", "refunded"), tracking=("DHL", "4930117722"))  # returned
_add("NV528903", "P-1009", 2, "2026-11-20T12:25:00Z", "delivered", delivered_at="2026-11-24T10:45:00Z",
     payment=("Cash on delivery", "paid"), tracking=("Royal Mail", "RM482913377GB"))
_add("NV519876", "P-1021", 2, "2026-11-18T08:50:00Z", "delivered", delivered_at="2026-11-21T14:30:00Z",
     payment=("Apple Pay", "paid"), tracking=("FedEx", "771298765432"))
_add("NV516402", "P-2210", 3, "2026-11-15T20:05:00Z", "delivered", delivered_at="2026-11-19T12:00:00Z",
     payment=("PayPal", "paid"), tracking=("USPS", "9400111899223300112233"))

CART = [
    {"item_id": "ci_1", "product_id": "P-1021", "name": "Insulated Water Bottle", "image": "🧴",
     "price": 2099, "quantity": 1, "added_at": "2026-12-05T09:00:00Z", "updated_at": "2026-12-05T09:00:00Z"},
    {"item_id": "ci_2", "product_id": "P-2210", "name": "Merino Wool Socks (3-pack)", "image": "🧦",
     "price": 1499, "quantity": 2, "added_at": "2026-12-05T09:05:00Z", "updated_at": "2026-12-05T09:05:00Z"},
]


def _write_faqs(settings: Settings, reset: bool) -> None:
    folder = settings.faqs_dir
    folder.mkdir(parents=True, exist_ok=True)
    for filename, (title, category, entries) in FAQ_DOCS.items():
        path = folder / filename
        if path.exists() and not reset:
            continue
        body = [f"# {title}", f"Category: {category}", ""]
        for q, a in entries:
            body += [f"## {q}", a, ""]
        path.write_text("\n".join(body), encoding="utf-8")
    if reset:  # forget answers learned from chat
        settings.learned_faqs_path.unlink(missing_ok=True)


def _upgrade() -> list[str]:
    """Bring data files from before the 200-product catalog up to date, keeping every existing row:
    missing catalog products (and brand / type / stock on the original ones) and missing sample orders.
    New columns are added by the store itself."""
    written = []
    with orders_store().transaction() as tx:
        catalog, orders, events = tx.table("catalog"), tx.table("orders"), tx.table("order_events")
        have = {r["product_id"]: r for r in catalog.all()}
        for p in CATALOG:
            row = have.get(p["product_id"])
            if row is None:
                catalog.append(p)
                tx.dirty = True
            elif row.get("brand") is None or row.get("stock") is None:
                catalog.update({"product_id": p["product_id"]},
                               {k: p[k] for k in ("brand", "product_type", "stock")})
                tx.dirty = True
        known = {r["order_id"] for r in orders.all()}
        new = {o["order_id"] for o in ORDERS if o["order_id"] not in known}
        for o in ORDERS:
            if o["order_id"] in new:
                orders.append(o)
        for e in ORDER_EVENTS:
            if e["order_id"] in new:
                events.append(e)
        if new:
            tx.dirty = True
        if tx.dirty:
            written.append(orders_store().path.name)
    return written


def _in_dollars() -> bool:
    with orders_store().transaction() as tx:
        return any(r.get("currency") == "USD" for r in tx.table("orders").all())


def ensure_data(reset: bool = False) -> list[str]:
    """Create any missing data file with sample data (or rebuild all of them with reset=True).
    Returns the names of the files written."""
    settings = get_settings()
    written = []
    # data from before prices moved to rupees: the sample orders and cart are rewritten in rupees
    orders, cart = orders_store(), cart_store()
    dollars = not reset and orders.exists() and _in_dollars()
    money_stores = (orders, cart)
    for store, seed in (
        (orders, {"orders": ORDERS, "order_events": ORDER_EVENTS, "catalog": CATALOG}),
        (cart, {"cart": CART}),
        (escalations_store(), {}),
        (safety_store(), {}),
    ):
        if reset or not store.exists() or (store in money_stores and dollars):
            store.create(seed)
            written.append(store.path.name)
            if "orders" in seed:
                from app import sample_dates
                sample_dates.reset_marker()  # freshly written: the orders are back at their sample day
    if not reset:
        written += _upgrade()
    missing = [f for f in FAQ_DOCS if not (settings.faqs_dir / f).exists()]
    if reset and settings.uploads_dir.exists():  # files attached in chat belong to the tickets just cleared
        for f in settings.uploads_dir.iterdir():
            if f.is_file():
                f.unlink()
    if reset or missing:
        _write_faqs(settings, reset)  # without reset, only missing documents are written
        written.append("faqs/")
    return written
