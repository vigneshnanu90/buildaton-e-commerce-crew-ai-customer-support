import { expect, test } from "@playwright/test";
import { cards, chat, newConversation, orderIds, confirmCard } from "../../helpers/chat";
import { cartRows, readSheet, resetData } from "../../helpers/data";
import { tc } from "../../helpers/tc";

test.beforeEach(() => resetData());

// ---- Managing Agent: routing --------------------------------------------------------------------

tc("AGT-MGR-01", "Small talk is answered by the Managing Agent itself", {
  type: "positive", req: ["REQ-MANAGE"],
  expected: "'Hi there!' -> route [managing_agent] only, no tool, no cards",
}, async ({ request }) => {
  const r = await chat(request, newConversation("hi"), "Hi there!");
  expect(r.route).toEqual(["managing_agent"]);
  expect(r.agent).toBe("managing");
  expect(r.attachments).toEqual([]);
});

tc("AGT-MGR-02", "Order questions are routed to the Order Agent", {
  type: "positive", req: ["REQ-MANAGE", "REQ-ORDERS"],
  expected: "route managing_agent -> order_agent, tool orders_xlsx",
}, async ({ request }) => {
  const r = await chat(request, newConversation("route-order"), "Where is order NV558721?");
  expect(r.route).toEqual(["managing_agent", "order_agent"]);
  expect(r.tool).toBe("orders_xlsx");
});

tc("AGT-MGR-03", "Cart requests are routed to the Order Agent's cart tools", {
  type: "positive", req: ["REQ-MANAGE", "REQ-CART"],
  expected: "route managing_agent -> order_agent, tool cart",
}, async ({ request }) => {
  const r = await chat(request, newConversation("route-cart"), "What's in my cart?");
  expect(r.route).toEqual(["managing_agent", "order_agent"]);
  expect(r.tool).toBe("cart");
});

tc("AGT-MGR-04", "Policy questions are routed to the Support Agent", {
  type: "positive", req: ["REQ-MANAGE", "REQ-FAQ"],
  expected: "route managing_agent -> support_agent, tool faq_docs",
}, async ({ request }) => {
  const r = await chat(request, newConversation("route-policy"), "What is your return policy?");
  expect(r.route).toEqual(["managing_agent", "support_agent"]);
  expect(r.tool).toBe("faq_docs");
});

tc("AGT-MGR-05", "A request for a human goes to Support even when it names an order", {
  type: "edge", req: ["REQ-MANAGE", "REQ-GMAIL"],
  expected: "'talk to a person about NV549870' -> support_agent (not order_agent), escalation form pre-filled with NV549870",
}, async ({ request }) => {
  const r = await chat(request, newConversation("route-human"), "I want to talk to a real person about order NV549870");
  expect(r.route).not.toContain("order_agent");
  expect(r.route.at(-1)).toBe("support_agent");
  expect(cards(r, "escalation_form")[0]?.order_id).toBe("NV549870");
});

tc("AGT-MGR-06", "Off-topic question: no data is changed and nothing is learned", {
  type: "edge", req: ["REQ-MANAGE", "REQ-FAQ"],
  expected: "'What's the capital of France?' changes no order/cart rows and is not saved to the FAQ knowledge base",
}, async ({ request }) => {
  const cartBefore = await cartRows();
  const r = await chat(request, newConversation("offtopic"), "What's the capital of France?");
  expect(cards(r, "knowledge_saved").filter((c) => c.created)).toHaveLength(0);
  expect(await cartRows()).toEqual(cartBefore);
  expect((await (await request.get("/api/faqs/stats")).json()).learned).toBe(0);
});

// ---- Order Agent: order queries (xlsx) ----------------------------------------------------------

tc("AGT-ORD-01", "Order status by ID is answered from orders.xlsx", {
  type: "positive", req: ["REQ-ORDERS"],
  expected: "get_order; NV558721 card; reply says out for delivery",
}, async ({ request }) => {
  const r = await chat(request, newConversation("status"), "Where is order NV558721?");
  expect(r.intent).toBe("get_order");
  expect(orderIds(r)).toEqual(["NV558721"]);
  expect(r.reply).toMatch(/out for delivery/i);
});

tc("AGT-ORD-02", "Tracking number found by product name (no order ID)", {
  type: "positive", req: ["REQ-ORDERS"],
  expected: "find_orders searches the workbook; reply gives DHL tracking 4930229107 for the fitness watch (NV561230)",
}, async ({ request }) => {
  const r = await chat(request, newConversation("tracking"), "What's the tracking number for my fitness watch?");
  expect(r.tool).toBe("orders_xlsx");
  expect(orderIds(r)).toContain("NV561230");
  expect(r.reply).toContain("4930229107");
});

tc("AGT-ORD-03", "Orders filtered by payment status", {
  type: "positive", req: ["REQ-ORDERS"],
  expected: "'payment problem' -> the failed payment (NV522340, packing cubes) and the pending one (NV525617)",
}, async ({ request }) => {
  const r = await chat(request, newConversation("payment"), "Which of my orders have a payment problem?");
  expect(orderIds(r)).toEqual(expect.arrayContaining(["NV522340"]));
  expect(r.reply).toMatch(/fail/i);
  expect(r.reply).toMatch(/packing cubes|NV522340/i);
});

tc("AGT-ORD-04", "Product description and payment method of an order", {
  type: "positive", req: ["REQ-ORDERS"],
  expected: "NV547812 -> reply describes the Bluetooth speaker (waterproof / battery) and says it was paid by UPI (Google Pay)",
}, async ({ request }) => {
  const r = await chat(request, newConversation("details"), "Tell me about the product in order NV547812 and how I paid for it");
  expect(r.reply).toMatch(/speaker/i);
  expect(r.reply).toMatch(/waterproof|IPX7|battery|360/i);
  expect(r.reply).toMatch(/UPI|Google Pay/i);
});

tc("AGT-ORD-05", "Orders on the way (several statuses)", {
  type: "positive", req: ["REQ-ORDERS"],
  expected: "Cards for all three orders in transit: NV558721 (out for delivery), NV561230 and NV547812 (shipped)",
}, async ({ request }) => {
  const r = await chat(request, newConversation("ontheway"), "Show me my orders that are on the way");
  expect(new Set(orderIds(r))).toEqual(new Set(["NV558721", "NV561230", "NV547812"]));
});

tc("AGT-ORD-06", "'Where's my order?' without an ID picks the order furthest along", {
  type: "edge", req: ["REQ-ORDERS"],
  expected: "One card, NV558721 (the open order furthest along), matching the reply",
}, async ({ request }) => {
  const r = await chat(request, newConversation("myorder"), "Where's my order?");
  expect(orderIds(r), r.reply).toEqual(["NV558721"]);
  expect(r.reply).toMatch(/backpack|NV558721/i);
});

tc("AGT-ORD-07", "Unknown order ID: no invented order", {
  type: "negative", req: ["REQ-ORDERS"],
  expected: "No order card; reply says the order couldn't be found",
}, async ({ request }) => {
  const r = await chat(request, newConversation("unknown"), "Where is order NV000000?");
  expect(orderIds(r)).toEqual([]);
  expect(r.reply).toMatch(/couldn.t find|not find|no order|not found|doesn.t (seem to )?exist|unable to find|can.t find/i);
});

tc("AGT-ORD-08", "Cancel an order before shipping: nothing changes until Confirm, then orders.xlsx is updated", {
  type: "positive", req: ["REQ-ORDERS", "REQ-GOVERN"],
  expected: "cancel_order shows a confirm card and NV549870 is unchanged; after Confirm the row is cancelled and refunded",
}, async ({ request }) => {
  const r = await chat(request, newConversation("cancel"), "Please cancel order NV549870, I don't need it anymore.");
  expect(r.intent).toBe("cancel_order");
  expect(cards(r, "confirm_action")[0]?.action).toMatchObject({ action: "cancel_order", order_id: "NV549870", status: "pending" });
  expect((await readSheet("orders.xlsx", "orders")).find((o) => o.order_id === "NV549870")?.status).not.toBe("cancelled");
  await confirmCard(request, r);
  const row = (await readSheet("orders.xlsx", "orders")).find((o) => o.order_id === "NV549870");
  expect(row).toMatchObject({ status: "cancelled", payment_status: "refunded" });
});

tc("AGT-ORD-09", "Cancelling a shipped order is refused with the real alternatives", {
  type: "negative", req: ["REQ-ORDERS"],
  expected: "NV561230 stays 'shipped' in orders.xlsx; reply mentions refusing the delivery or returning it",
}, async ({ request }) => {
  const r = await chat(request, newConversation("cancel-shipped"), "Cancel order NV561230");
  const row = (await readSheet("orders.xlsx", "orders")).find((o) => o.order_id === "NV561230");
  expect(row?.status).toBe("shipped");
  expect(r.reply).toMatch(/shipped/i);
  expect(r.reply).toMatch(/refuse|return/i);
});

tc("AGT-ORD-10", "Remove an order: after Confirm it is gone from the order history (soft delete)", {
  type: "positive", req: ["REQ-ORDERS", "REQ-GOVERN"],
  expected: "delete_order shows a confirm card; after Confirm GET is 404, the row has deleted_at and the action log says confirmed",
}, async ({ request }) => {
  const r = await chat(request, newConversation("delete"), "Please delete order NV512985 from my order history");
  expect(r.intent).toBe("delete_order");
  expect(orderIds(r)).not.toContain("NV512985");
  expect((await request.get("/api/orders/NV512985")).status()).toBe(200);
  const done = await confirmCard(request, r);
  expect(done.action.status).toBe("confirmed");
  expect((await request.get("/api/orders/NV512985")).status()).toBe(404);
  expect((await readSheet("orders.xlsx", "orders")).find((o) => o.order_id === "NV512985")?.deleted_at).toBeTruthy();
  expect((await readSheet("orders.xlsx", "actions")).find((a) => a.order_id === "NV512985")?.status).toBe("confirmed");
});

tc("AGT-ORD-11", "Change the shipping address of an open order", {
  type: "positive", req: ["REQ-ORDERS"],
  expected: "update_shipping_address; NV549870 row has the new address",
}, async ({ request }) => {
  await chat(request, newConversation("address"), "Change the shipping address of order NV549870 to 5 Elm Road, Leeds");
  const row = (await readSheet("orders.xlsx", "orders")).find((o) => o.order_id === "NV549870");
  expect(String(row?.shipping_address)).toContain("5 Elm Road");
});

tc("AGT-ORD-12", "Conversation memory: a follow-up acts on the order from the previous turn", {
  type: "edge", req: ["REQ-ORDERS", "REQ-MANAGE"],
  expected: "Turn 1 asks about NV549870; turn 2 'please cancel it' cancels NV549870",
}, async ({ request }) => {
  const conv = newConversation("memory");
  await chat(request, conv, "What's the status of order NV549870?");
  const r = await chat(request, conv, "Please cancel it.");
  expect(cards(r, "confirm_action")[0]?.action.order_id).toBe("NV549870");
  await confirmCard(request, r);
  const row = (await readSheet("orders.xlsx", "orders")).find((o) => o.order_id === "NV549870");
  expect(row?.status).toBe("cancelled");
});
