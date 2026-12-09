def test_list_orders_newest_first(client):
    orders = client.get("/api/orders").json()
    assert len(orders) == 16
    assert orders[0]["order_id"] == "NV549870"
    dates = [o["ordered_at"] for o in orders]
    assert dates == sorted(dates, reverse=True)


def test_get_order_with_timeline(client):
    o = client.get("/api/orders/nv558721").json()  # case-insensitive id
    assert o["order_id"] == "NV558721"
    assert o["status"] == "out_for_delivery"
    assert [e["status"] for e in o["timeline"]] == ["placed", "processing", "out_for_delivery", "delivered"]
    assert o["timeline"][-1]["estimated"] is True


def test_get_missing_order_404(client):
    r = client.get("/api/orders/NV000000")
    assert r.status_code == 404
    assert r.json()["detail"] == "Order NV000000 not found"


def test_create_order(client):
    r = client.post("/api/orders", json={"product_id": "P-3002", "quantity": 2, "shipping_address": "1 Main St"})
    assert r.status_code == 201
    o = r.json()
    assert o["order_id"].startswith("NV") and len(o["order_id"]) == 8
    assert o["total"] == 6798 and o["currency"] == "INR" and o["status"] == "placed"  # 2 x ₹3,399
    assert o["customer_email"] == "vignesh@example.com"
    assert client.get(f"/api/orders/{o['order_id']}").status_code == 200


def test_create_order_unknown_product(client):
    assert client.post("/api/orders", json={"product_id": "P-9999"}).status_code == 404


def test_update_status_adds_event(client):
    o = client.put("/api/orders/NV549870", json={"status": "shipped"}).json()
    assert o["status"] == "shipped"
    shipped = next(e for e in o["timeline"] if e["status"] == "shipped")
    assert shipped["at"] is not None


def test_update_quantity_and_address_before_shipping(client):
    o = client.put("/api/orders/NV549870", json={"quantity": 2, "shipping_address": "New address"}).json()
    assert o["quantity"] == 2 and o["total"] == 15198  # 2 x ₹7,599
    assert o["shipping_address"] == "New address"


def test_update_address_after_shipping_409(client):
    r = client.put("/api/orders/NV558721", json={"shipping_address": "Too late"})
    assert r.status_code == 409


def test_deliver_clears_eta(client):
    o = client.put("/api/orders/NV558721", json={"status": "delivered"}).json()
    assert o["eta"] is None
    delivered = next(e for e in o["timeline"] if e["status"] == "delivered")
    assert delivered["estimated"] is False


def test_cancel_before_shipping(client):
    o = client.delete("/api/orders/NV549870").json()
    assert o["status"] == "cancelled" and o["eta"] is None
    assert [e["status"] for e in o["timeline"]] == ["placed", "processing", "cancelled"]
    assert client.put("/api/orders/NV549870", json={"status": "processing"}).status_code == 409


def test_cancel_after_shipping_409(client):
    assert client.delete("/api/orders/NV558721").status_code == 409


def test_hard_delete(client):
    assert client.delete("/api/orders/NV553104", params={"hard": True}).json()["order_id"] == "NV553104"
    assert client.get("/api/orders/NV553104").status_code == 404


def test_sample_orders_have_product_payment_and_tracking(client):
    orders = client.get("/api/orders").json()
    assert {o["status"] for o in orders} == {"placed", "processing", "shipped", "out_for_delivery", "delivered", "cancelled"}
    assert {o["payment_status"] for o in orders} == {"paid", "pending", "refunded", "failed"}
    for o in orders:
        assert o["product_description"] and o["payment_method"]
        assert bool(o["tracking_number"]) == (o["status"] in ("shipped", "out_for_delivery", "delivered"))


def test_search_orders_by_product_status_and_payment(client):
    from app.services import orders_service as svc
    assert {o.order_id for o in svc.search_orders(query="my headphones")} == {"NV509731", "NV553104"}
    assert [o.order_id for o in svc.search_orders(query="DHL parcel", status="shipped")] == ["NV561230"]
    assert [o.order_id for o in svc.search_orders(payment_status="pending")] == ["NV525617"]
    assert {o.order_id for o in svc.search_orders(payment_status=["pending", "failed"])} == {"NV525617", "NV522340"}
    assert {o.order_id for o in svc.search_orders(status=["shipped", "out_for_delivery"])} == {"NV558721", "NV561230", "NV547812"}
    assert [o.order_id for o in svc.search_orders(query="4930229107")] == ["NV561230"]
    assert svc.search_orders(query="noise cancelling")[0].product_name == "Wireless Headphones"  # description


def test_cancel_refunds_and_shipping_adds_tracking(client):
    o = client.put("/api/orders/NV509731", json={"status": "shipped"}).json()
    assert o["carrier"] == "Delhivery" and o["tracking_number"].startswith("149")
    o = client.delete("/api/orders/NV549870").json()  # cancel (soft delete)
    assert o["status"] == "cancelled" and o["payment_status"] == "refunded"
    o = client.post("/api/orders", json={"product_id": "P-1005", "payment_method": "Cash on delivery"}).json()
    assert o["payment_status"] == "pending" and o["product_description"].startswith("Portable")


def test_list_my_orders_puts_the_order_furthest_along_first(client):
    """'Where's my order?' means the open order furthest along: the tool marks it, so the agent doesn't
    have to compare statuses and dates itself."""
    import json

    from app.agents.tools import for_model, list_my_orders

    orders = json.loads(for_model(list_my_orders()))
    assert orders[0]["order_id"] == "NV558721" and orders[0]["status"] == "out_for_delivery"
    assert orders[0]["furthest_along"] is True
    assert sum(1 for o in orders if o.get("furthest_along")) == 1
    open_ = [o["status"] for o in orders if o["status"] in ("placed", "processing", "shipped", "out_for_delivery")]
    assert [o["status"] for o in orders[:len(open_)]] == open_  # open orders first
    rank = {"placed": 0, "processing": 1, "shipped": 2, "out_for_delivery": 3}
    assert [rank[s] for s in open_] == sorted((rank[s] for s in open_), reverse=True)  # furthest along first
