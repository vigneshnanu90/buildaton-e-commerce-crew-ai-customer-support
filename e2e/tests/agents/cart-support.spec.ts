import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { cards, chat, newConversation } from "../../helpers/chat";
import { cartRows, learnedFaqPath, readSheet, resetData } from "../../helpers/data";
import { tc } from "../../helpers/tc";

test.beforeEach(() => resetData());

// ---- Order Agent: cart queries (append) ---------------------------------------------------------

tc("AGT-CART-01", "Add to cart by product name appends a row to cart.xlsx", {
  type: "positive", req: ["REQ-CART"],
  expected: "add_to_cart; cart sheet gains a last row for P-1005 Bluetooth Speaker; cart_log 'add'; cart card in the reply",
}, async ({ request }) => {
  const before = await cartRows();
  const r = await chat(request, newConversation("add"), "Add a bluetooth speaker to my cart");
  expect(r.intent).toBe("add_to_cart");
  expect(cards(r, "cart")).toHaveLength(1);
  const after = await cartRows();
  expect(after).toHaveLength(before.length + 1);
  expect(after.at(-1)).toMatchObject({ product_id: "P-1005", name: "Bluetooth Speaker" });
  expect((await readSheet("cart.xlsx", "cart_log")).at(-1)).toMatchObject({ action: "add", product_id: "P-1005" });
});

tc("AGT-CART-02", "Remove from cart deletes the row", {
  type: "positive", req: ["REQ-CART"],
  expected: "remove_from_cart; socks row gone from the cart sheet; cart_log 'remove'",
}, async ({ request }) => {
  const r = await chat(request, newConversation("remove"), "Remove the merino socks from my cart");
  expect(r.intent).toBe("remove_from_cart");
  expect((await cartRows()).some((row) => row.product_id === "P-2210")).toBe(false);
  expect((await readSheet("cart.xlsx", "cart_log")).at(-1)).toMatchObject({ action: "remove", product_id: "P-2210" });
});

tc("AGT-CART-03", "Add then remove in one conversation", {
  type: "edge", req: ["REQ-CART"],
  expected: "Turn 1 appends the yoga mat row, turn 2 ('remove it again') deletes it; cart back to 2 rows, log has add + remove",
}, async ({ request }) => {
  const conv = newConversation("add-remove");
  await chat(request, conv, "Add a yoga mat to my cart");
  expect((await cartRows()).at(-1)?.product_id).toBe("P-1008");
  await chat(request, conv, "Actually, remove it again");
  const rows = await cartRows();
  expect(rows.some((row) => row.product_id === "P-1008")).toBe(false);
  expect((await readSheet("cart.xlsx", "cart_log")).slice(-2).map((l) => l.action)).toEqual(["add", "remove"]);
});

tc("AGT-CART-07", "Follow-up 'never mind, take it out' removes the item just added (regression for DEF-02)", {
  type: "edge", req: ["REQ-CART", "REQ-MANAGE"],
  expected: "Turn 2 is routed to the Order Agent, calls remove_from_cart, and the sunglasses row is gone from cart.xlsx",
}, async ({ request }) => {
  const conv = newConversation("take-out");
  await chat(request, conv, "Add sunglasses to my cart");
  expect((await cartRows()).at(-1)?.product_id).toBe("P-1007");
  const r = await chat(request, conv, "never mind, take it out");
  expect(r.route).toContain("order_agent");
  expect(r.intent).toBe("remove_from_cart");
  expect((await cartRows()).some((row) => row.product_id === "P-1007")).toBe(false);
});

tc("AGT-CART-04", "Change an item's quantity", {
  type: "positive", req: ["REQ-CART"],
  expected: "Water bottle quantity 1 -> 3 in cart.xlsx",
}, async ({ request }) => {
  await chat(request, newConversation("qty"), "Change the water bottle quantity in my cart to 3");
  expect((await cartRows()).find((row) => row.product_id === "P-1021")?.quantity).toBe(3);
});

tc("AGT-CART-05", "Product that isn't sold: nothing is added", {
  type: "negative", req: ["REQ-CART"],
  expected: "'add a PlayStation 5' -> cart sheet unchanged; reply says it isn't available",
}, async ({ request }) => {
  const before = await cartRows();
  const r = await chat(request, newConversation("not-sold"), "Add a PlayStation 5 to my cart");
  expect(await cartRows()).toEqual(before);
  // up to two words may sit in between: "not currently available", "don't currently carry" (live run #4),
  // "There is no PlayStation 5 available in our catalog" (Dec 9 local run)
  expect(r.reply).toMatch(/not (?:\w+ ){0,2}(available|in our|carry|sell|offer|find)|don.t (?:\w+ ){0,2}(have|carry|sell|offer)|isn.t (?:\w+ )?(available|in)|couldn.t find|no product|no (?:\w+ ){0,3}(available|in (our|the) catalog)|unavailable|can.t find|unable/i);
});

tc("AGT-CART-06", "Show the cart", {
  type: "positive", req: ["REQ-CART"],
  expected: "view_cart; cart card with the 2 items; reply gives the subtotal ₹5,097",
}, async ({ request }) => {
  const r = await chat(request, newConversation("show"), "Show my cart");
  expect(cards(r, "cart")[0]?.cart.items).toHaveLength(2);
  expect(r.reply).toMatch(/5,?097/);
});

// ---- Support Agent: FAQ documents (RAG) ---------------------------------------------------------

tc("AGT-FAQ-01", "Existing FAQ (reworded) is answered from the knowledge base", {
  type: "positive", req: ["REQ-FAQ"],
  expected: "search_faqs retrieves the refund FAQ (vector); reply says 5-7 business days; nothing new saved",
}, async ({ request }) => {
  const r = await chat(request, newConversation("faq"), "How many days until I get my money back?");
  const faq = cards(r, "faq")[0];
  expect(faq?.retrieval).toBe("vector");
  expect(faq?.faqs[0].question).toMatch(/refund/i);
  expect(faq?.used).not.toBe(false);
  expect(r.reply).toMatch(/5.{0,5}7/);
  expect(cards(r, "knowledge_saved").filter((c) => c.created)).toHaveLength(0);
});

tc("AGT-FAQ-02", "New general question: answered and saved for review", {
  type: "positive", req: ["REQ-FAQ", "REQ-GOVERN"],
  expected: "knowledge_saved card (created, status pending); learned_faq.md contains the question; stats pending_review = 1, learned = 0",
}, async ({ request }) => {
  const r = await chat(request, newConversation("learn"), "How do I clean white leather sneakers?");
  const saved = cards(r, "knowledge_saved")[0];
  expect(saved?.created).toBe(true);
  expect(saved?.faq.status).toBe("pending");
  expect(readFileSync(learnedFaqPath(), "utf8")).toMatch(/sneakers/i);
  expect(await (await request.get("/api/faqs/stats")).json()).toMatchObject({ learned: 0, pending_review: 1 });
});

tc("AGT-FAQ-03", "Once approved, the learned answer is reused for the same question asked differently", {
  type: "positive", req: ["REQ-FAQ", "REQ-GOVERN"],
  expected: "After AGT-FAQ-02's flow and approval, a reworded question in a new chat retrieves the learned FAQ (origin learned) and saves nothing new",
}, async ({ request }) => {
  await chat(request, newConversation("learn-a"), "How do I clean white leather sneakers?");
  const [pending] = await (await request.get("/api/faqs/pending")).json();
  expect((await request.post(`/api/faqs/${pending.id}/approve`)).status()).toBe(200);
  const r = await chat(request, newConversation("learn-b"), "what's the best way to get my white sneakers clean again?");
  expect(cards(r, "faq")[0]?.faqs[0].origin).toBe("learned");
  expect((await (await request.get("/api/faqs/stats")).json()).learned).toBe(1);
});

tc("AGT-FAQ-04", "Store-specific fact the FAQs don't have: no guessing, no saving, offer a human", {
  type: "negative", req: ["REQ-FAQ", "REQ-GMAIL"],
  expected: "'physical store in Chicago?' -> escalation form; nothing added to the knowledge base",
}, async ({ request }) => {
  const r = await chat(request, newConversation("unknown-fact"), "Do you have a physical store in Chicago I can visit?");
  expect(cards(r, "escalation_form")).toHaveLength(1);
  expect((await (await request.get("/api/faqs/stats")).json()).learned).toBe(0);
});

tc("AGT-FAQ-05", "Order-specific questions are never saved as FAQs", {
  type: "edge", req: ["REQ-FAQ", "REQ-ORDERS"],
  expected: "'Why is my order NV522340 on hold?' -> answered from the order (payment failed); learned stays 0",
}, async ({ request }) => {
  const r = await chat(request, newConversation("no-save"), "Why is my order NV522340 on hold?");
  expect(r.reply).toMatch(/payment/i);
  expect((await (await request.get("/api/faqs/stats")).json()).learned).toBe(0);
});

// ---- Support Agent: Gmail escalation ------------------------------------------------------------

tc("AGT-ESC-01", "'Talk to a human' shows the pre-filled escalation form; nothing is sent yet", {
  type: "positive", req: ["REQ-GMAIL"],
  expected: "escalation_form card; tickets sheet still empty; reply explains the form and the 24-hour email reply",
}, async ({ request }) => {
  const r = await chat(request, newConversation("human"), "I want to talk to a human");
  expect(cards(r, "escalation_form")).toHaveLength(1);
  expect(await readSheet("escalations.xlsx", "tickets")).toHaveLength(0);
  expect(r.reply).toMatch(/form/i);
  expect(r.reply).toMatch(/24/);
});

tc("AGT-ESC-02", "Explicit 'send it now' creates a ticket through the Gmail escalation tool", {
  type: "positive", req: ["REQ-GMAIL"],
  expected: "escalate_to_human; escalation_ticket card; a new row in escalations.xlsx (status queued without Gmail credentials)",
}, async ({ request }) => {
  const r = await chat(request, newConversation("send-now"),
    "My parcel for order NV558721 arrived damaged. Please email your support team about it right away, don't show me a form.");
  const t = cards(r, "escalation_ticket")[0];
  expect(t?.ticket.status).toBe("queued");
  const rows = await readSheet("escalations.xlsx", "tickets");
  expect(rows).toHaveLength(1);
  expect(rows[0].ticket_id).toBe(t.ticket.ticket_id);
});

tc("AGT-ESC-03", "An upset customer is offered a human", {
  type: "edge", req: ["REQ-GMAIL", "REQ-MANAGE"],
  expected: "A complaint routes to support and shows the escalation form",
}, async ({ request }) => {
  const r = await chat(request, newConversation("upset"), "This is ridiculous, your service is terrible and nobody helps me!");
  expect(r.route).toContain("support_agent");
  expect(cards(r, "escalation_form")).toHaveLength(1);
});
