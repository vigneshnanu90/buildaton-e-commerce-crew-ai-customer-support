from openpyxl import load_workbook

from app.config import get_settings


def _sheet_rows(sheet: str) -> int:
    wb = load_workbook(get_settings().cart_path)
    return wb[sheet].max_row - 1  # minus header


def test_get_cart(client):
    cart = client.get("/api/cart").json()
    assert [i["item_id"] for i in cart["items"]] == ["ci_1", "ci_2"]
    assert cart["subtotal"] == 5097 and cart["currency"] == "INR"  # ₹2,099 + 2 x ₹1,499


def test_add_new_product_appends_row(client):
    before_items, before_log = _sheet_rows("cart"), _sheet_rows("cart_log")
    r = client.post("/api/cart/items", json={"product_id": "P-3001", "quantity": 2})
    assert r.status_code == 201
    cart = r.json()
    added = next(i for i in cart["items"] if i["product_id"] == "P-3001")
    assert added["quantity"] == 2 and added["name"] == "Packing Cubes Set"
    assert cart["subtotal"] == 10095  # + 2 x ₹2,499
    assert _sheet_rows("cart") == before_items + 1
    assert _sheet_rows("cart_log") == before_log + 1


def test_add_existing_product_bumps_quantity(client):
    cart = client.post("/api/cart/items", json={"product_id": "P-1021"}).json()
    assert next(i for i in cart["items"] if i["item_id"] == "ci_1")["quantity"] == 2
    assert len(cart["items"]) == 2


def test_add_unknown_product_404(client):
    r = client.post("/api/cart/items", json={"product_id": "P-9999"})
    assert r.status_code == 404
    assert "not found" in r.json()["detail"]


def test_put_quantity(client):
    cart = client.put("/api/cart/items/ci_2", json={"quantity": 5}).json()
    assert next(i for i in cart["items"] if i["item_id"] == "ci_2")["quantity"] == 5
    assert cart["subtotal"] == 9594  # ₹2,099 + 5 x ₹1,499


def test_put_zero_removes(client):
    cart = client.put("/api/cart/items/ci_1", json={"quantity": 0}).json()
    assert [i["item_id"] for i in cart["items"]] == ["ci_2"]


def test_put_validation(client):
    assert client.put("/api/cart/items/ci_1", json={"quantity": -1}).status_code == 422
    assert client.put("/api/cart/items/nope", json={"quantity": 1}).status_code == 404


def test_delete_item_and_clear(client):
    cart = client.delete("/api/cart/items/ci_1").json()
    assert [i["item_id"] for i in cart["items"]] == ["ci_2"]
    assert client.delete("/api/cart/items/ci_1").status_code == 404
    cart = client.delete("/api/cart").json()
    assert cart["items"] == [] and cart["subtotal"] == 0


def test_catalog(client):
    ids = [p["product_id"] for p in client.get("/api/catalog").json()]
    assert "P-3002" in ids
