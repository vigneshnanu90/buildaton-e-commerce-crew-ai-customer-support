"""The one demo customer, and customer actions saved to the workbooks.

Every workbook check reads the .xlsx file itself with openpyxl, so it proves what is in Excel, not just
what the API returns.
"""

import json

from openpyxl import load_workbook

from app.config import get_settings
from app.customer import CUSTOMER


def sheet_rows(path, sheet: str) -> list[dict]:
    wb = load_workbook(path, read_only=True)
    try:  # close it: an open read-only workbook blocks the app's atomic save on Windows
        rows = list(wb[sheet].iter_rows(values_only=True))
    finally:
        wb.close()
    return [dict(zip(rows[0], r, strict=False)) for r in rows[1:] if any(v is not None for v in r)]


# ---- the customer -----------------------------------------------------------------------------------

def test_the_api_serves_the_one_customer(client):
    me = client.get("/api/customer").json()
    assert me == CUSTOMER.model_dump()
    assert (me["name"], me["city"], me["email"]) == ("Vignesh", "Chennai", "vignesh@example.com")


def test_the_old_profile_endpoints_are_gone(client):
    assert client.get("/api/users").status_code == 404
    assert client.get("/api/users/me").status_code == 404
    assert not (get_settings().resolved_data_dir / "customers.xlsx").exists()


def test_every_order_is_the_customers_in_rupees(client):
    orders = client.get("/api/orders").json()
    assert len(orders) == 16
    assert {o["customer_email"] for o in orders} == {CUSTOMER.email}
    assert {o["currency"] for o in orders} == {"INR"}


def test_an_x_user_id_header_changes_nothing(client):
    """The header the profile switcher used to send is ignored now."""
    assert client.get("/api/orders", headers={"X-User-Id": "u02"}).json() == client.get("/api/orders").json()
    assert client.get("/api/cart", headers={"X-User-Id": "u99"}).status_code == 200


# ---- cart and orders --------------------------------------------------------------------------------

def test_adding_to_the_cart_adds_a_row_in_excel(client):
    before = sheet_rows(get_settings().cart_path, "cart")
    cart = client.post("/api/cart/items", json={"product_id": "P-3001", "quantity": 2}).json()
    item = next(i for i in cart["items"] if i["product_id"] == "P-3001")
    rows = sheet_rows(get_settings().cart_path, "cart")
    assert len(rows) == len(before) + 1
    row = next(r for r in rows if r["item_id"] == item["item_id"])
    assert (row["product_id"], row["quantity"], row["price"]) == ("P-3001", 2, 2499)
    assert "user_id" not in row
    log = sheet_rows(get_settings().cart_path, "cart_log")
    assert log[-1]["action"] == "add" and log[-1]["subtotal"] == cart["subtotal"]


def test_removing_from_the_cart_deletes_the_row_in_excel(client):
    cart = client.post("/api/cart/items", json={"product_id": "P-3001"}).json()
    item_id = next(i["item_id"] for i in cart["items"] if i["product_id"] == "P-3001")
    client.delete(f"/api/cart/items/{item_id}")
    assert item_id not in {r["item_id"] for r in sheet_rows(get_settings().cart_path, "cart")}
    assert sheet_rows(get_settings().cart_path, "cart_log")[-1]["action"] == "remove"


def test_delete_order_tool_changes_nothing_until_confirmed(client):
    """The Order Agent's delete_order tool only asks: the order stays until the customer confirms."""
    from app.agents.tools import delete_order

    order_id = client.get("/api/orders").json()[-1]["order_id"]
    result = json.loads(delete_order(order_id))
    assert result["needs_confirmation"] and result["action"]["status"] == "pending"
    assert client.get(f"/api/orders/{order_id}").status_code == 200
    log = {r["action_id"]: r for r in sheet_rows(get_settings().orders_path, "actions")}
    assert log[result["action"]["action_id"]]["status"] == "pending"


def test_hard_delete_through_the_api_is_a_logged_soft_delete(client):
    order_id = client.get("/api/orders").json()[-1]["order_id"]
    assert client.delete(f"/api/orders/{order_id}?hard=true").status_code == 200
    assert order_id not in {o["order_id"] for o in client.get("/api/orders").json()}
    row = next(r for r in sheet_rows(get_settings().orders_path, "orders") if r["order_id"] == order_id)
    assert row["deleted_at"]
    log = sheet_rows(get_settings().orders_path, "actions")
    assert any(r["order_id"] == order_id and r["source"] == "api" and r["status"] == "done" for r in log)


def test_cancelling_keeps_the_order_row_marked_cancelled(client):
    orders = client.get("/api/orders").json()
    order_id = next(o["order_id"] for o in orders if o["status"] in ("placed", "processing"))
    client.delete(f"/api/orders/{order_id}")  # default: cancel, not delete
    row = next(r for r in sheet_rows(get_settings().orders_path, "orders") if r["order_id"] == order_id)
    assert row["status"] == "cancelled"


def test_concurrent_writers_lose_no_rows_and_never_leave_a_half_saved_file(tmp_path):
    """8 threads append to and update the same workbook at once (as parallel API requests do): every
    row arrives, the counter is exact, and the file is always a readable workbook (atomic saves)."""
    import threading

    from openpyxl import load_workbook

    from app.storage.xlsx_store import XlsxStore

    path = tmp_path / "busy.xlsx"
    store = XlsxStore(path, {"rows": ["writer", "n"], "counter": ["name", "value"]})
    store.create({"counter": [{"name": "total", "value": 0}]})
    errors: list[BaseException] = []

    def writer(w: int) -> None:
        try:
            for n in range(10):
                with store.transaction() as tx:
                    tx.table("rows").append({"writer": w, "n": n})
                    total = tx.table("counter").find(name="total")[0]["value"]
                    tx.table("counter").update({"name": "total"}, {"value": int(total) + 1})
                load_workbook(path, read_only=True).close()  # readable at any moment
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append(e)

    threads = [threading.Thread(target=writer, args=(w,)) for w in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with store.transaction() as tx:
        rows = tx.table("rows").all()
        total = tx.table("counter").find(name="total")[0]["value"]
    assert len(rows) == 80 and int(total) == 80
    assert {(int(r["writer"]), int(r["n"])) for r in rows} == {(w, n) for w in range(8) for n in range(10)}
    assert not list(tmp_path.glob("*.tmp"))  # no temp files left behind
