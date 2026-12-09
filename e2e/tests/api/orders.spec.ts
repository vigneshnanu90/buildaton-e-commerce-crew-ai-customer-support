import { expect, test } from "@playwright/test";
import { readSheet, resetData } from "../../helpers/data";
import { CUSTOMER_EMAIL } from "../../helpers/env";
import { tc } from "../../helpers/tc";

test.beforeEach(() => resetData());

tc("API-ORD-01", "List orders: 16 sample orders, newest first", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS"],
  expected: "200 with 16 orders sorted by ordered_at descending, all for the demo customer",
}, async ({ request }) => {
  const res = await request.get("/api/orders");
  expect(res.status()).toBe(200);
  const orders = await res.json();
  expect(orders).toHaveLength(16);
  const dates = orders.map((o: { ordered_at: string }) => o.ordered_at);
  expect(dates).toEqual([...dates].sort().reverse());
  expect(new Set(orders.map((o: { customer_email: string }) => o.customer_email))).toEqual(new Set([CUSTOMER_EMAIL]));
});

tc("API-ORD-02", "Order records hold product details, description, status, tracking and payment status", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS"],
  expected: "Every order has product name + description, status, payment method + status; shipped ones have carrier + tracking",
}, async ({ request }) => {
  const orders = await (await request.get("/api/orders")).json();
  expect(new Set(orders.map((o: { status: string }) => o.status))).toEqual(
    new Set(["placed", "processing", "shipped", "out_for_delivery", "delivered", "cancelled"]));
  expect(new Set(orders.map((o: { payment_status: string }) => o.payment_status))).toEqual(
    new Set(["paid", "pending", "refunded", "failed"]));
  for (const o of orders) {
    expect(o.product_name).toBeTruthy();
    expect(o.product_description).toBeTruthy();
    expect(o.payment_method).toBeTruthy();
    expect(Boolean(o.tracking_number)).toBe(["shipped", "out_for_delivery", "delivered"].includes(o.status));
    expect(o.timeline.length).toBeGreaterThan(0);
  }
});

tc("API-ORD-03", "Get one order by ID with its timeline", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS"],
  expected: "200; NV558721 is out for delivery with Delhivery tracking and a 4-step timeline ending in an estimated delivery",
}, async ({ request }) => {
  const o = await (await request.get("/api/orders/NV558721")).json();
  expect(o).toMatchObject({ order_id: "NV558721", status: "out_for_delivery", carrier: "Delhivery", tracking_number: "14902103456784" });
  expect(o.timeline.map((e: { status: string }) => e.status)).toEqual(["placed", "processing", "out_for_delivery", "delivered"]);
  expect(o.timeline.at(-1).estimated).toBe(true);
});

tc("API-ORD-04", "Order ID lookup is case-insensitive and trims spaces", {
  type: "edge", req: ["REQ-API", "REQ-ORDERS"],
  expected: "'nv558721' and ' NV558721 ' both return order NV558721",
}, async ({ request }) => {
  expect((await (await request.get("/api/orders/nv558721")).json()).order_id).toBe("NV558721");
  expect((await (await request.get("/api/orders/%20NV558721%20")).json()).order_id).toBe("NV558721");
});

tc("API-ORD-05", "Unknown order ID returns 404 with a message", {
  type: "negative", req: ["REQ-API", "REQ-ORDERS"],
  expected: "404 {detail: 'Order NV000000 not found'}",
}, async ({ request }) => {
  const res = await request.get("/api/orders/NV000000");
  expect(res.status()).toBe(404);
  expect((await res.json()).detail).toContain("NV000000 not found");
});

tc("API-ORD-06", "An email filter on the order list is ignored: there is one customer", {
  type: "edge", req: ["REQ-API", "REQ-ORDERS", "REQ-CUSTOMER"],
  expected: "200 with the same 16 orders as without the parameter",
}, async ({ request }) => {
  const res = await request.get("/api/orders", { params: { email: "nobody@example.com" } });
  expect(res.status()).toBe(200);
  expect(await res.json()).toEqual(await (await request.get("/api/orders")).json());
});

tc("API-ORD-07", "Place an order: appended to orders.xlsx with description and payment", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS"],
  expected: "201; new NV###### order, status placed, paid by card; a new row in the orders sheet and 'placed' in order_events",
}, async ({ request }) => {
  const before = await readSheet("orders.xlsx", "orders");
  const res = await request.post("/api/orders", { data: { product_id: "P-1005", quantity: 2, shipping_address: "1 Main St" } });
  expect(res.status()).toBe(201);
  const o = await res.json();
  expect(o.order_id).toMatch(/^NV\d{6}$/);
  expect(o).toMatchObject({ status: "placed", quantity: 2, total: 10198, currency: "INR", payment_status: "paid", tracking_number: null });
  expect(o.product_description).toContain("speaker");
  const after = await readSheet("orders.xlsx", "orders");
  expect(after).toHaveLength(before.length + 1);
  expect(after.at(-1)).toMatchObject({ order_id: o.order_id, product_id: "P-1005", quantity: 2 });
  const events = (await readSheet("orders.xlsx", "order_events")).filter((e) => e.order_id === o.order_id);
  expect(events.map((e) => e.status)).toContain("placed");
});

tc("API-ORD-08", "Cash on delivery order is created with payment pending", {
  type: "edge", req: ["REQ-API", "REQ-ORDERS"],
  expected: "201 with payment_status 'pending'",
}, async ({ request }) => {
  const o = await (await request.post("/api/orders", { data: { product_id: "P-3001", payment_method: "Cash on delivery" } })).json();
  expect(o.payment_status).toBe("pending");
});

tc("API-ORD-09", "Place an order for an unknown product is rejected", {
  type: "negative", req: ["REQ-API", "REQ-ORDERS"],
  expected: "404 'Product P-9999 not found'; no row added",
}, async ({ request }) => {
  const before = (await readSheet("orders.xlsx", "orders")).length;
  const res = await request.post("/api/orders", { data: { product_id: "P-9999" } });
  expect(res.status()).toBe(404);
  expect((await res.json()).detail).toContain("P-9999");
  expect((await readSheet("orders.xlsx", "orders")).length).toBe(before);
});

tc("API-ORD-10", "Quantity outside 1-99 and missing product are validation errors", {
  type: "negative", req: ["REQ-API"],
  expected: "422 for quantity 0, 100, -1 and for a body without product_id",
}, async ({ request }) => {
  for (const quantity of [0, 100, -1]) {
    expect((await request.post("/api/orders", { data: { product_id: "P-1001", quantity } })).status()).toBe(422);
  }
  expect((await request.post("/api/orders", { data: { quantity: 1 } })).status()).toBe(422);
});

tc("API-ORD-11", "Change the shipping address before the order ships", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS"],
  expected: "200; NV549870 (processing) gets the new address in the response and in orders.xlsx",
}, async ({ request }) => {
  const o = await (await request.put("/api/orders/NV549870", { data: { shipping_address: "45 Park Street, Kolkata 700016" } })).json();
  expect(o.shipping_address).toBe("45 Park Street, Kolkata 700016");
  const row = (await readSheet("orders.xlsx", "orders")).find((r) => r.order_id === "NV549870");
  expect(row?.shipping_address).toBe("45 Park Street, Kolkata 700016");
});

tc("API-ORD-12", "Address change after shipping is refused", {
  type: "negative", req: ["REQ-API", "REQ-ORDERS"],
  expected: "409 explaining the order has already shipped; address unchanged",
}, async ({ request }) => {
  const res = await request.put("/api/orders/NV558721", { data: { shipping_address: "Too late" } });
  expect(res.status()).toBe(409);
  expect((await res.json()).detail).toContain("already shipped");
  expect((await (await request.get("/api/orders/NV558721")).json()).shipping_address).not.toBe("Too late");
});

tc("API-ORD-13", "Shipping an order assigns a carrier and tracking number", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS"],
  expected: "PUT status=shipped on NV509731 adds carrier Delhivery and a 149... AWB number, and a 'shipped' timeline step",
}, async ({ request }) => {
  const o = await (await request.put("/api/orders/NV509731", { data: { status: "shipped" } })).json();
  expect(o.carrier).toBe("Delhivery");
  expect(o.tracking_number).toMatch(/^149\d{11}$/);
  expect(o.timeline.find((e: { status: string }) => e.status === "shipped").at).toBeTruthy();
});

tc("API-ORD-14", "Cancel an order before shipping: status cancelled and paid order refunded", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS"],
  expected: "DELETE (default = cancel) on NV549870 returns status cancelled, payment refunded; the row stays in orders.xlsx",
}, async ({ request }) => {
  const o = await (await request.delete("/api/orders/NV549870")).json();
  expect(o).toMatchObject({ status: "cancelled", payment_status: "refunded", eta: null });
  const row = (await readSheet("orders.xlsx", "orders")).find((r) => r.order_id === "NV549870");
  expect(row?.status).toBe("cancelled");
});

tc("API-ORD-15", "Cancelling a shipped order is refused with the alternatives", {
  type: "negative", req: ["REQ-API", "REQ-ORDERS"],
  expected: "409 mentioning refusing the delivery or starting a return; status unchanged",
}, async ({ request }) => {
  const res = await request.delete("/api/orders/NV561230");
  expect(res.status()).toBe(409);
  expect((await res.json()).detail).toMatch(/refuse the delivery|return/);
  expect((await (await request.get("/api/orders/NV561230")).json()).status).toBe("shipped");
});

tc("API-ORD-16", "Cancelling an already cancelled order is idempotent", {
  type: "edge", req: ["REQ-API", "REQ-ORDERS"],
  expected: "200 with the same cancelled order, no error and no duplicate timeline step",
}, async ({ request }) => {
  const first = await (await request.delete("/api/orders/NV542095")).json();
  expect(first.status).toBe("cancelled");
  const steps = first.timeline.filter((e: { status: string }) => e.status === "cancelled");
  expect(steps).toHaveLength(1);
});

tc("API-ORD-17", "Changing a cancelled order is refused", {
  type: "negative", req: ["REQ-API", "REQ-ORDERS"],
  expected: "409 'is cancelled and can't be changed'",
}, async ({ request }) => {
  const res = await request.put("/api/orders/NV542095", { data: { status: "processing" } });
  expect(res.status()).toBe(409);
});

tc("API-ORD-18", "Delete an order record: hidden from the app, kept in orders.xlsx and logged", {
  type: "positive", req: ["REQ-API", "REQ-ORDERS", "REQ-GOVERN"],
  expected: "DELETE ?hard=true returns the order; then GET is 404 and the list has 15; the row has deleted_at; the action log has it (source api)",
}, async ({ request }) => {
  const res = await request.delete("/api/orders/NV512985", { params: { hard: true } });
  expect(res.status()).toBe(200);
  expect((await request.get("/api/orders/NV512985")).status()).toBe(404);
  expect(await (await request.get("/api/orders")).json()).toHaveLength(15);
  expect((await readSheet("orders.xlsx", "orders")).find((r) => r.order_id === "NV512985")?.deleted_at).toBeTruthy();
  expect((await readSheet("orders.xlsx", "actions")).find((r) => r.order_id === "NV512985"))
    .toMatchObject({ action: "delete_order", source: "api", status: "done" });
});

tc("API-ORD-19", "Deleting an unknown order returns 404", {
  type: "negative", req: ["REQ-API", "REQ-ORDERS"],
  expected: "404 for both cancel and hard delete; row count unchanged",
}, async ({ request }) => {
  const before = (await readSheet("orders.xlsx", "orders")).length;
  expect((await request.delete("/api/orders/NV999999")).status()).toBe(404);
  expect((await request.delete("/api/orders/NV999999", { params: { hard: true } })).status()).toBe(404);
  expect((await readSheet("orders.xlsx", "orders")).length).toBe(before);
});
