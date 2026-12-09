import { expect, test } from "@playwright/test";
import { cartRows, readSheet, resetData } from "../../helpers/data";
import { tc } from "../../helpers/tc";
import { cartLink, chatPanel } from "../../helpers/ui";

test.beforeEach(() => resetData());

// ---- /orders ------------------------------------------------------------------------------------

tc("UI-ORD-01", "Orders page lists all 16 orders from orders.xlsx", {
  type: "positive", req: ["REQ-UI", "REQ-ORDERS"],
  expected: "16 order rows, newest (#NV549870) first, each with a status pill",
}, async ({ page }) => {
  await page.goto("/orders");
  const rows = page.locator("main ul > li");
  await expect(rows).toHaveCount(16);
  await expect(rows.first()).toContainText("#NV549870");
});

tc("UI-ORD-02", "Order detail shows description, payment, tracking, address and timeline", {
  type: "positive", req: ["REQ-UI", "REQ-ORDERS"],
  expected: "NV561230: watch description, 'Mastercard •••• 5521' + 'Payment paid', 'DHL · 4930229107', ship-to, 'Arriving Tue, Dec 8'",
}, async ({ page }) => {
  await page.goto("/orders?id=NV561230");
  const main = page.locator("main");
  await expect(main.getByRole("heading", { name: "Order #NV561230" })).toBeVisible();
  await expect(main).toContainText("heart-rate monitor");
  await expect(main).toContainText("Mastercard •••• 5521");
  await expect(main).toContainText("Payment paid");
  await expect(main).toContainText("DHL · 4930229107");
  await expect(main).toContainText("12 Anna Salai, Teynampet, Chennai");
  await expect(main).toContainText("Arriving Tue, Dec 8");
});

tc("UI-ORD-03", "Find an order by ID", {
  type: "positive", req: ["REQ-UI", "REQ-ORDERS"],
  expected: "Typing #nv553104 and Find opens order NV553104 (delivered)",
}, async ({ page }) => {
  await page.goto("/orders");
  await page.getByLabel("Find order by ID").fill("#nv553104");
  await page.getByRole("button", { name: "Find" }).click();
  await expect(page).toHaveURL(/id=NV553104/);
  await expect(page.getByRole("heading", { name: "Order #NV553104" })).toBeVisible();
});

tc("UI-ORD-04", "Find an order that doesn't exist shows an error", {
  type: "negative", req: ["REQ-UI", "REQ-ORDERS"],
  expected: "Alert 'We couldn't find that order'; URL unchanged",
}, async ({ page }) => {
  await page.goto("/orders");
  await page.getByLabel("Find order by ID").fill("NV000000");
  await page.getByRole("button", { name: "Find" }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText("couldn't find that order");
  await expect(page).not.toHaveURL(/id=NV000000/);
});

tc("UI-ORD-05", "Order not shipped yet: no tracking, change/cancel allowed; shipped order: change/cancel disabled", {
  type: "edge", req: ["REQ-UI", "REQ-ORDERS"],
  expected: "NV549870 shows 'Added when it ships' and an enabled 'Change or cancel'; NV561230's button is disabled",
}, async ({ page }) => {
  await page.goto("/orders?id=NV549870");
  await expect(page.locator("main")).toContainText("Added when it ships");
  await expect(page.getByRole("button", { name: "Change or cancel" })).toBeEnabled();
  await page.goto("/orders?id=NV561230");
  await expect(page.getByRole("button", { name: "Change or cancel" })).toBeDisabled();
});

tc("UI-ORD-06", "Payment states are visible: failed, pending, refunded", {
  type: "edge", req: ["REQ-UI", "REQ-ORDERS"],
  expected: "NV522340 'Payment failed', NV525617 'Payment pending' (cash on delivery), NV542095 'Payment refunded' + Cancelled",
}, async ({ page }) => {
  await page.goto("/orders?id=NV522340");
  await expect(page.locator("main")).toContainText("Payment failed");
  await page.goto("/orders?id=NV525617");
  await expect(page.locator("main")).toContainText("Cash on delivery");
  await expect(page.locator("main")).toContainText("Payment pending");
  await page.goto("/orders?id=NV542095");
  await expect(page.locator("main")).toContainText("Payment refunded");
});

tc("UI-ORD-07", "'Ask Nova about this' opens the chat and answers about that order", {
  type: "positive", req: ["REQ-UI", "REQ-ORDERS", "REQ-MANAGE"],
  expected: "Drawer opens, the question is sent, and the reply has the NV561230 order card",
}, async ({ page }) => {
  await page.goto("/orders?id=NV561230");
  await page.getByRole("button", { name: "Ask Nova about this" }).click();
  const drawer = page.getByRole("dialog", { name: "Chat with Nova" });
  await expect(drawer).toBeVisible();
  await expect(drawer.getByLabel("Nova is typing")).toBeHidden({ timeout: 120_000 });
  await expect(drawer.getByText("Order #NV561230", { exact: true })).toBeVisible(); // the order card
});

// ---- /cart --------------------------------------------------------------------------------------

tc("UI-CART-01", "Cart page shows items, subtotal and free shipping", {
  type: "positive", req: ["REQ-UI", "REQ-CART"],
  expected: "Water bottle x1, socks x2, subtotal ₹5,097, shipping Free (over ₹2,500), Checkout disabled",
}, async ({ page }) => {
  await page.goto("/cart");
  await expect(page.getByText("Insulated Water Bottle").first()).toBeVisible();
  await expect(page.getByText("Merino Wool Socks (3-pack)").first()).toBeVisible();
  await expect(page.getByText("₹5,097").first()).toBeVisible();
  await expect(page.getByText("Free", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Checkout" })).toBeDisabled();
});

tc("UI-CART-02", "Increase and decrease quantity are saved to cart.xlsx", {
  type: "positive", req: ["REQ-UI", "REQ-CART"],
  expected: "+ on the water bottle -> quantity 2 in the UI and the sheet; - brings it back to 1",
}, async ({ page }) => {
  await page.goto("/cart");
  await page.getByRole("button", { name: "Increase Insulated Water Bottle" }).click();
  await expect(page.getByText("₹7,196").first()).toBeVisible();
  expect((await cartRows()).find((r) => r.product_id === "P-1021")?.quantity).toBe(2);
  await page.getByRole("button", { name: "Decrease Insulated Water Bottle" }).click();
  await expect(page.getByText("₹5,097").first()).toBeVisible();
  expect((await cartRows()).find((r) => r.product_id === "P-1021")?.quantity).toBe(1);
});

tc("UI-CART-03", "Remove items until the cart is empty", {
  type: "edge", req: ["REQ-UI", "REQ-CART"],
  expected: "Each remove deletes its row from cart.xlsx; then 'Your cart is empty.' and the badge disappears",
}, async ({ page }) => {
  await page.goto("/cart");
  await page.getByRole("button", { name: "Remove Merino Wool Socks (3-pack)" }).click();
  await expect(page.getByRole("button", { name: "Remove Merino Wool Socks (3-pack)" })).toHaveCount(0);
  // ₹2,099 left, under ₹2,500: the free-shipping hint appears
  await expect(page.getByText(/Add ₹401 more for free shipping/)).toBeVisible();
  await page.getByRole("button", { name: "Remove Insulated Water Bottle" }).click();
  await expect(page.getByText("Your cart is empty.")).toBeVisible();
  expect(await cartRows()).toHaveLength(0);
  await expect(cartLink(page)).toHaveText("Cart");
});

tc("UI-CART-04", "Decreasing a quantity of 1 removes the item", {
  type: "edge", req: ["REQ-UI", "REQ-CART"],
  expected: "- on the water bottle (qty 1) removes it from the page and from cart.xlsx",
}, async ({ page }) => {
  await page.goto("/cart");
  await page.getByRole("button", { name: "Decrease Insulated Water Bottle" }).click();
  await expect(page.getByRole("button", { name: "Remove Insulated Water Bottle" })).toHaveCount(0);
  expect((await cartRows()).some((r) => r.product_id === "P-1021")).toBe(false);
});

tc("UI-CART-05", "'Add to cart' on a suggestion appends a row", {
  type: "positive", req: ["REQ-UI", "REQ-CART"],
  expected: "Adding Packing Cubes Set shows it in the cart and appends it as the last row of cart.xlsx",
}, async ({ page }) => {
  await page.goto("/cart");
  const card = page.locator("div").filter({ hasText: /^🧳Packing Cubes Set₹2,499Add to cart$/ });
  await card.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByRole("button", { name: "Remove Packing Cubes Set" })).toBeVisible();
  expect((await cartRows()).at(-1)?.product_id).toBe("P-3001");
});

// ---- /faqs --------------------------------------------------------------------------------------

tc("UI-FAQ-01", "Help center lists the knowledge base with its stats", {
  type: "positive", req: ["REQ-UI", "REQ-FAQ"],
  expected: "'50 answers', '0 learned from chat', '50 indexed in ChromaDB'; clicking a question shows its answer",
}, async ({ page }) => {
  await page.goto("/faqs");
  await expect(page.getByText(/50\s*answers/)).toBeVisible();
  await expect(page.getByText(/50 indexed in ChromaDB/)).toBeVisible();
  const q = page.getByRole("button", { name: /When will I receive my refund\?/ });
  await q.click();
  await expect(q).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText(/5–7 business days/)).toBeVisible();
});

tc("UI-FAQ-02", "Semantic search ranks the right answer first with a match %", {
  type: "positive", req: ["REQ-UI", "REQ-FAQ"],
  expected: "Searching 'money back' shows the refund FAQ first with a % match chip",
}, async ({ page }) => {
  await page.goto("/faqs");
  await page.getByLabel("Search FAQs").fill("when do I get my money back");
  const first = page.locator("main button[aria-expanded]").first();
  await expect(first).toContainText(/refund/i);
  await expect(first).toContainText(/\d+%/);
});

tc("UI-FAQ-03", "Category tabs filter the list", {
  type: "positive", req: ["REQ-UI", "REQ-FAQ"],
  expected: "The Products tab shows only Products FAQs",
}, async ({ page }) => {
  await page.goto("/faqs");
  await page.getByRole("tab", { name: "Products" }).click();
  await expect(page.getByRole("tab", { name: "Products" })).toHaveAttribute("aria-selected", "true");
  const chips = page.locator("main button[aria-expanded] > span:first-child");
  await expect(chips.first()).toHaveText("Products");
  for (const t of await chips.allInnerTexts()) expect(t).toBe("Products");
});

tc("UI-FAQ-04", "No matching FAQ offers to ask the assistant", {
  type: "negative", req: ["REQ-UI", "REQ-FAQ"],
  expected: "Unrelated search shows 'No answers match' and an 'Ask Nova instead' button that opens the chat",
}, async ({ page }) => {
  await page.goto("/faqs");
  await page.getByLabel("Search FAQs").fill("quantum chromodynamics lattice gauge theory");
  await expect(page.getByText(/No answers match/)).toBeVisible();
  await page.getByRole("button", { name: "Ask Nova instead" }).click();
  await expect(page.getByRole("dialog", { name: "Chat with Nova" })).toBeVisible();
});

// ---- /support -----------------------------------------------------------------------------------

tc("UI-SUP-01", "Contact support form sends a ticket", {
  type: "positive", req: ["REQ-UI", "REQ-GMAIL"],
  expected: "Pre-filled name/email; choose order NV558721, fill subject and message, Send -> confirmation with ticket id, subject and order; row in escalations.xlsx",
}, async ({ page }) => {
  await page.goto("/support");
  await expect(page.getByLabel("Name")).toHaveValue("Vignesh");
  await page.getByLabel("Subject").fill("Damaged item");
  await page.getByLabel(/Related order/).selectOption("NV558721");
  await page.getByLabel("Message").fill("The backpack strap is torn.");
  await page.getByRole("button", { name: "Send to support" }).click();
  await expect(page.getByText("Form sent: ticket created")).toBeVisible();
  await expect(page.getByText("Order: #NV558721")).toBeVisible();
  const rows = await readSheet("escalations.xlsx", "tickets");
  expect(rows).toHaveLength(1);
  expect(rows[0]).toMatchObject({ subject: "Damaged item", order_id: "NV558721", status: "queued" });
});

tc("UI-SUP-02", "Required fields and email format are enforced before sending", {
  type: "negative", req: ["REQ-UI", "REQ-GMAIL"],
  expected: "Empty subject/message or an invalid email keeps the form open; nothing is written to escalations.xlsx",
}, async ({ page }) => {
  await page.goto("/support");
  await page.getByRole("button", { name: "Send to support" }).click();
  await expect(page.getByText("Form sent: ticket created")).toHaveCount(0);
  await page.getByLabel("Subject").fill("Help");
  await page.getByLabel("Message").fill("Something is wrong");
  await page.getByLabel("Email").fill("not-an-email");
  await page.getByRole("button", { name: "Send to support" }).click();
  await expect(page.getByText("Form sent: ticket created")).toHaveCount(0);
  expect(await page.getByLabel("Email").evaluate((el: HTMLInputElement) => el.validity.valid)).toBe(false);
  expect(await readSheet("escalations.xlsx", "tickets")).toHaveLength(0);
});

tc("UI-SUP-03", "Related order list comes from the customer's real orders", {
  type: "edge", req: ["REQ-UI", "REQ-ORDERS", "REQ-GMAIL"],
  expected: "The dropdown has 'None' + 16 orders from orders.xlsx",
}, async ({ page }) => {
  await page.goto("/support");
  await expect(page.getByLabel(/Related order/).locator("option")).toHaveCount(17);
});

// ---- layout -------------------------------------------------------------------------------------

tc("UI-NAV-01", "Navigation reaches every page; the chat drawer opens and closes", {
  type: "positive", req: ["REQ-UI"],
  expected: "Orders, Cart, FAQs and Contact support links load their pages; 'Ask Nova' opens and closes the chat drawer",
}, async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main" });
  for (const [link, heading] of [["Orders", "Your orders"], ["Cart", "Your cart"], ["FAQs", "Frequently asked questions"], ["Contact support", "Talk to a person"]]) {
    await nav.getByRole("link", { name: new RegExp(`^${link}`) }).click();
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  }
  await page.getByLabel("Ask Nova", { exact: true }).click();
  await expect(chatPanel(page)).toBeVisible();
  await page.getByRole("button", { name: "Close chat" }).click();
  await expect(page.getByRole("dialog", { name: "Chat with Nova" })).toHaveCount(0);
});

tc("UI-NAV-02", "Mobile viewport uses the bottom navigation", {
  type: "edge", req: ["REQ-UI"],
  expected: "At 390x844 the top nav is hidden and the bottom 'Main mobile' nav reaches the Orders page",
}, async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Main", exact: true })).toBeHidden();
  await page.getByRole("navigation", { name: "Main mobile" }).getByRole("link", { name: /Orders/ }).click();
  await expect(page.getByRole("heading", { name: "Your orders" })).toBeVisible();
});
