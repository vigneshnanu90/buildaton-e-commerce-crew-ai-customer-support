import { expect, test } from "@playwright/test";
import { cartRows, readSheet, resetData } from "../../helpers/data";
import { API_URL } from "../../helpers/env";
import { tc } from "../../helpers/tc";
import { askNova, cartLink, chatPanel, flowNode, openChat } from "../../helpers/ui";

test.beforeEach(async ({ page }) => {
  resetData();
  await page.goto("/");
});

tc("UI-HOME-01", "Home page loads the hero, the closed chat launcher, the live route and the live order from the backend", {
  type: "positive", req: ["REQ-UI"],
  expected: "Heading and quick actions; chat closed behind 'Ask Nova' and greets on open; Live Route diagram; tracker shows #NV549870; cart badge (3) from the API",
}, async ({ page }) => {
  await expect(page.getByRole("heading", { name: /Your AI support assistant/ })).toBeVisible();
  await expect(page.getByText("Quick actions")).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Chat with Nova" })).toHaveCount(0);
  await expect(page.getByLabel("Ask Nova", { exact: true })).toBeVisible();
  await expect(flowNode(page, "router")).toBeAttached();
  await expect(page.getByTestId("tracked-order")).toContainText("#NV549870");
  await expect(cartLink(page)).toContainText("3");
  await expect(await openChat(page)).toContainText("I'm Nova");
  await page.getByRole("button", { name: "Close chat" }).click();
  await expect(page.getByRole("dialog", { name: "Chat with Nova" })).toHaveCount(0);
});

tc("UI-CHAT-01", "Order question shows the agent's answer, an order card and the Order Agent route", {
  type: "positive", req: ["REQ-UI", "REQ-MANAGE", "REQ-ORDERS"],
  expected: "Order card #NV558721 with 'Out for delivery', 'Payment paid' and Delhivery tracking; Live Route lights Order specialist + orders.xlsx; the tracker switches to NV558721",
}, async ({ page }) => {
  const reply = await askNova(page, "Where is order NV558721?");
  await expect(reply).toContainText("Order Agent");
  await expect(reply.getByText("Order #NV558721")).toBeVisible();
  await expect(reply).toContainText("Out for delivery");
  await expect(reply).toContainText("Payment paid");
  await expect(reply).toContainText("Delhivery · 14902103456784");
  await expect(flowNode(page, "order")).toHaveAttribute("data-on", "true");
  await expect(flowNode(page, "orders")).toHaveAttribute("data-on", "true");
  // the chat's mini Live Route shows the same path next to the conversation
  await expect(page.getByTestId("mini-agent")).toHaveAttribute("data-on", "true");
  await expect(page.getByTestId("mini-data")).toContainText("orders.xlsx");
  // an order reply switches the live tracker to that order (without scrolling the page)
  await expect(page.getByTestId("tracked-order")).toContainText("#NV558721");
});

tc("UI-CHAT-02", "Add to cart from chat: cart card, badge and /cart page update; row appended to cart.xlsx", {
  type: "positive", req: ["REQ-UI", "REQ-CART"],
  expected: "Cart card lists Bluetooth Speaker; badge 3 -> 4; /cart shows it; cart.xlsx last row is P-1005",
}, async ({ page }) => {
  const reply = await askNova(page, "Add a bluetooth speaker to my cart");
  await expect(reply).toContainText("Bluetooth Speaker");
  await expect(cartLink(page)).toContainText("4");
  expect((await cartRows()).at(-1)?.product_id).toBe("P-1005");
  await cartLink(page).click();
  await expect(page.getByText("Bluetooth Speaker").first()).toBeVisible();
});

tc("UI-CHAT-03", "FAQ question shows the knowledge-base card and the RAG step", {
  type: "positive", req: ["REQ-UI", "REQ-FAQ"],
  expected: "'Retrieved from the knowledge base' card with a match %, and the FAQ vector store lit in the Live Route",
}, async ({ page }) => {
  const reply = await askNova(page, "Can I bring your power bank on my flight?");
  await expect(reply).toContainText("Support Agent");
  await expect(reply).toContainText("Retrieved from the knowledge base");
  await expect(reply).toContainText(/\d+% match/);
  await expect(flowNode(page, "faq")).toHaveAttribute("data-on", "true");
});

tc("UI-CHAT-04", "New question: saved for review, approved in the Help center, then listed", {
  type: "positive", req: ["REQ-UI", "REQ-FAQ", "REQ-GOVERN"],
  expected: "'New answer saved for review' card; Live Route lights the FAQ store; /faqs review queue shows it; after Approve it is listed with 'Learned from chat' and '1 learned from chat'",
}, async ({ page }) => {
  const reply = await askNova(page, "How do I clean white leather sneakers?");
  await expect(reply).toContainText("New answer saved for review");
  await expect(flowNode(page, "faq")).toHaveAttribute("data-on", "true");
  await reply.getByRole("link", { name: "Review queue in Help center" }).click();
  await expect(page).toHaveURL(/\/faqs#review/);
  const queue = page.getByTestId("faq-review");
  await expect(queue).toContainText(/sneakers/i);
  await expect(page.getByText(/0\s*learned from chat/)).toBeVisible();
  await queue.getByRole("button", { name: "Approve" }).click();
  await expect(queue).toBeHidden();
  await expect(page.getByText("Learned from chat").first()).toBeVisible();
  await expect(page.getByText(/1\s*learned from chat/)).toBeVisible();
});

tc("UI-CHAT-05", "Ask for a human, fill the form in the chat and send it", {
  type: "positive", req: ["REQ-UI", "REQ-GMAIL"],
  expected: "Escalation form appears under the reply; after Send it becomes 'Form sent: ticket created' with the subject, and escalations.xlsx has the ticket",
}, async ({ page }) => {
  const reply = await askNova(page, "I want to talk to a human");
  await expect(reply.getByRole("button", { name: "Send to support" })).toBeVisible();
  await reply.getByLabel("Subject").fill("Need help with my order");
  await reply.getByLabel("Message").fill("My parcel is late, please check.");
  await reply.getByRole("button", { name: "Send to support" }).click();
  await expect(reply.getByText("Form sent: ticket created")).toBeVisible();
  await expect(reply.getByText("Need help with my order")).toBeVisible();
  await expect(reply.getByText(/email notification couldn.t be sent/)).toBeVisible(); // Gmail is off in the e2e run
  const ticketId = await reply.locator("span.font-mono").first().innerText();
  const rows = await readSheet("escalations.xlsx", "tickets");
  expect(rows.map((r) => r.ticket_id)).toContain(ticketId);
});

tc("UI-CHAT-06", "Empty or whitespace-only message can't be sent", {
  type: "negative", req: ["REQ-UI"],
  expected: "Send button disabled for '' and '   '; no request is made",
}, async ({ page }) => {
  const panel = await openChat(page);
  let calls = 0;
  page.on("request", (r) => { if (r.url().includes("/api/chat")) calls++; });
  await expect(panel.getByRole("button", { name: "Send" })).toBeDisabled();
  await panel.locator("#chat-input").fill("   ");
  await expect(panel.getByRole("button", { name: "Send" })).toBeDisabled();
  await panel.locator("#chat-input").press("Enter");
  expect(calls).toBe(0);
});

tc("UI-CHAT-07", "Backend error is shown to the user and the chat stays usable", {
  type: "negative", req: ["REQ-UI", "REQ-API"],
  expected: "A 500 from /api/chat/stream shows the API's detail message in an alert; the next message works",
}, async ({ page }) => {
  await page.route("**/api/chat/stream", (route) => route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Agents are unavailable" }) }));
  const panel = await openChat(page);
  await panel.locator("#chat-input").fill("Where is order NV558721?");
  await panel.getByRole("button", { name: "Send" }).click();
  await expect(panel.getByRole("alert")).toContainText("Agents are unavailable");
  await page.unroute("**/api/chat/stream");
  const reply = await askNova(page, "Hi!");
  await expect(reply).toContainText("Managing Agent");
});

tc("UI-CHAT-08", "Long message is accepted and the layout doesn't break", {
  type: "edge", req: ["REQ-UI"],
  expected: "A ~1500-character message is sent and answered; the input clears",
}, async ({ page }) => {
  const long = "I have a question about returns. " + "Please be detailed. ".repeat(75);
  const reply = await askNova(page, long.trim());
  await expect(reply).toBeVisible();
  await expect(chatPanel(page).locator("#chat-input")).toHaveValue("");
});

tc("UI-CHAT-09", "Suggestion chips send a message", {
  type: "positive", req: ["REQ-UI", "REQ-CART"],
  expected: "Clicking 'Show my cart' under the greeting answers with the cart card",
}, async ({ page }) => {
  const panel = await openChat(page);
  await panel.getByRole("button", { name: "Show my cart" }).click();
  await expect(panel.getByLabel("Nova is typing")).toBeHidden({ timeout: 120_000 });
  await expect(panel).toContainText("Insulated Water Bottle");
  await expect(panel.getByRole("link", { name: "Open cart" })).toBeVisible();
});

tc("UI-CHAT-10", "Delete an order from chat: Confirm on the card removes it from the Orders page", {
  type: "positive", req: ["REQ-UI", "REQ-ORDERS", "REQ-GOVERN"],
  expected: "The reply shows a confirm card; pressing Confirm delete shows 'deleted'; /orders lists 15 orders and not NV512985",
}, async ({ page }) => {
  const reply = await askNova(page, "Please delete order NV512985 from my order history");
  const card = reply.getByTestId("confirm-action");
  await expect(card).toContainText("NV512985");
  await card.getByRole("button", { name: "Confirm delete" }).click();
  await expect(card.getByRole("status")).toContainText(/deleted/i);
  await page.goto("/orders");
  const rows = page.locator("main ul > li");
  await expect(rows).toHaveCount(15);
  await expect(rows.first()).toContainText("#NV549870");
  await expect(rows.filter({ hasText: "#NV512985" })).toHaveCount(0);
});

tc("UI-CHAT-11", "A streamed reply is read from Server-Sent Events", {
  type: "positive", req: ["REQ-UI", "REQ-API"],
  expected: "step and delta events, then done: the chat shows the final reply with its agent badge; an error event shows an alert",
}, async ({ page }) => {
  const sse = (events: [string, unknown][]) => events.map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join("");
  await page.route("**/api/chat/stream", (route) => route.fulfill({
    status: 200, contentType: "text/event-stream",
    body: sse([
      ["step", { type: "step", gate: "passed" }],
      ["step", { type: "step", agent: "managing" }],
      ["step", { type: "step", agent: "managing", handoff: "support" }],
      ["step", { type: "step", agent: "support" }],
      ["step", { type: "step", agent: "support", tool: "search_faqs", source: "faq_docs", error: false }],
      ["delta", { type: "delta", text: "Returns are " }],
      ["delta", { type: "delta", text: "free within 30 days." }],
      ["done", { message_id: "m1", reply: "Returns are free within 30 days.", agent: "support", tool: "faq_docs", engine: "agents",
        route: ["managing_agent", "support_agent"], attachments: [], suggestions: ["Where is my order?"] }],
    ]),
  }));
  // the mocked stream arrives at once, so there's no typing indicator to wait for (askNova expects one)
  const panel = await openChat(page);
  await panel.locator("#chat-input").fill("What is your return policy?");
  await panel.getByRole("button", { name: "Send" }).click();
  await expect(panel).toContainText("Returns are free within 30 days.");
  await expect(panel).toContainText("Support Agent");
  await expect(panel.getByTestId("chat-draft")).toHaveCount(0); // the draft is replaced by the final message

  await page.route("**/api/chat/stream", (route) => route.fulfill({
    status: 200, contentType: "text/event-stream",
    body: sse([["step", { type: "step", gate: "passed" }], ["error", { type: "error", detail: "Sorry, something went wrong on our side." }]]),
  }));
  await panel.locator("#chat-input").fill("And shipping?");
  await panel.getByRole("button", { name: "Send" }).click();
  await expect(panel.getByRole("alert")).toContainText("something went wrong on our side");
});

tc("UI-CHAT-12", "Remove a product straight from the cart card in the chat", {
  type: "positive", req: ["REQ-UI", "REQ-CART"],
  expected: "The sample cart (water bottle ×1, socks ×2) shows a remove button per item; removing the bottle deletes its row in cart.xlsx, leaves one item on the card, the header badge drops from 3 to 2, and 'Removed …' is shown",
}, async ({ page, request }) => {
  const cart = await (await request.get(`${API_URL}/api/cart`)).json();
  expect(cart.items).toHaveLength(2);
  await expect(cartLink(page)).toContainText("3");
  const sse = `event: done\ndata: ${JSON.stringify({ message_id: "m1", reply: "Which item would you like to remove?", agent: "order",
    tool: "cart", engine: "agents", route: ["managing_agent", "order_agent"], attachments: [{ type: "cart", cart }], suggestions: [] })}\n\n`;
  await page.route("**/api/chat/stream", (route) => route.fulfill({ status: 200, contentType: "text/event-stream", body: sse }));
  const panel = await openChat(page);
  await panel.locator("#chat-input").fill("Remove an item");
  await panel.getByRole("button", { name: "Send" }).click();

  const card = panel.getByTestId("cart-card");
  const first = cart.items[0];
  await card.getByRole("button", { name: `Remove ${first.name}` }).click();
  await expect(card.getByRole("status")).toContainText(`Removed ${first.name}`);
  await expect(card.getByRole("listitem")).toHaveCount(1);
  await expect(cartLink(page)).toContainText("2");
  const rows = await cartRows();
  expect(rows).toHaveLength(1);
  expect(rows.some((r) => r.item_id === first.item_id)).toBe(false);
});
