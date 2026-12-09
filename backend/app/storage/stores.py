"""Workbook layouts. Each function returns a store for the current settings (cheap to build)."""

from app.config import get_settings
from app.storage.xlsx_store import XlsxStore

ORDERS_SCHEMA = {
    "orders": [
        "order_id", "customer_email", "product_id", "product_name", "product_image", "product_description",
        "quantity", "unit_price", "total", "currency", "ordered_at", "status", "eta", "shipping_address",
        "payment_method", "payment_status", "carrier", "tracking_number", "updated_at",
    ],
    "order_events": ["order_id", "status", "label", "at", "estimated"],
    "catalog": ["product_id", "name", "image", "price", "category", "description", "brand", "product_type", "stock"],
}

CART_SCHEMA = {
    # current cart contents: adding a new product appends a row
    "cart": ["item_id", "product_id", "name", "image", "price", "quantity", "added_at", "updated_at"],
    # append-only history of every cart change
    "cart_log": ["at", "action", "item_id", "product_id", "quantity", "subtotal"],
}

ESCALATIONS_SCHEMA = {
    "tickets": [
        "ticket_id", "created_at", "status", "channel", "expected_response",
        "name", "email", "subject", "message", "order_id", "conversation_id", "error", "attachments",
    ],
    # files uploaded in chat (proof such as a photo of a damaged item); the bytes are in data/uploads/
    "attachments": ["attachment_id", "conversation_id", "filename", "content_type", "size", "stored_as",
                    "created_at", "ticket_id"],
}

SAFETY_SCHEMA = {
    # chat messages refused by the safety gate (personal data in the excerpt is masked)
    "blocked": ["at", "conversation_id", "category", "rule", "excerpt"],
}


def orders_store() -> XlsxStore:
    return XlsxStore(get_settings().orders_path, ORDERS_SCHEMA)


def cart_store() -> XlsxStore:
    return XlsxStore(get_settings().cart_path, CART_SCHEMA)


def escalations_store() -> XlsxStore:
    return XlsxStore(get_settings().escalations_path, ESCALATIONS_SCHEMA)


def safety_store() -> XlsxStore:
    return XlsxStore(get_settings().safety_log_path, SAFETY_SCHEMA)
