/**
 * In-browser stand-in for the FastAPI backend. It imitates the Managing Agent's routing with
 * simple keyword rules so the UI can show which agent and tool would answer.
 * Delete this file's use (NEXT_PUBLIC_USE_MOCK=false) once the real backend is up.
 */
import { CATALOG, CUSTOMER, FAQS, INITIAL_CART, ORDERS } from "../mock-data";
import type { ActionResult, Cart, ChatResponse, Faq, Product } from "../types";
import { dayOnly, money, STATUS_LABEL, uid } from "../format";
import type { SupportApi } from "./index";

const delay = (ms = 450 + Math.random() * 500) => new Promise((r) => setTimeout(r, ms));
const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));

const cart: Cart = recalc(clone(INITIAL_CART));
function recalc(c: Cart): Cart {
  c.subtotal = Math.round(c.items.reduce((s, i) => s + i.price * i.quantity, 0) * 100) / 100;
  return c;
}

function searchFaqs(q: string): Faq[] {
  const words = q.toLowerCase().split(/\W+/).filter((w) => w.length > 2);
  if (!words.length) return FAQS;
  return FAQS.map((f) => ({ f, score: words.filter((w) => (f.question + " " + f.answer + " " + f.category).toLowerCase().includes(w)).length }))
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .map((x) => x.f);
}

function route(message: string): ChatResponse {
  const m = message.toLowerCase();
  const id = message.toUpperCase().match(/NV\d{6}/)?.[0];
  const base = { message_id: uid() };

  // Support Agent → Gmail escalation
  if (/(human|agent|person|escalat|complain|speak|talk to|contact support|email support)/.test(m)) {
    return {
      ...base, agent: "support", tool: "gmail_escalation", intent: "escalate",
      reply: "I can pass this to our support team. They'll get the full chat by email and reply within 24 hours. Check the details below and send when ready.",
      attachments: [{ type: "escalation_form", order_id: id }],
    };
  }

  // Order Agent → cart (append)
  if (/(cart|basket|add .* to|checkout)/.test(m)) {
    const pick = CATALOG.find((p) => m.includes(p.name.toLowerCase().split(" ")[0].toLowerCase()) || m.includes(p.name.toLowerCase()));
    if (pick && /add/.test(m)) {
      const existing = cart.items.find((i) => i.product_id === pick.product_id);
      if (existing) existing.quantity += 1;
      else cart.items.push({ item_id: "ci_" + uid(), ...pick, quantity: 1 });
      recalc(cart);
      return {
        ...base, agent: "order", tool: "cart", intent: "cart_add",
        reply: `Added ${pick.name} to your cart. Your subtotal is now ${money(cart.subtotal)}.`,
        attachments: [{ type: "cart", cart: clone(cart) }],
        suggestions: ["Checkout help", "Remove an item", "Where is my order?"],
      };
    }
    return {
      ...base, agent: "order", tool: "cart", intent: "cart_view",
      reply: `You have ${cart.items.reduce((s, i) => s + i.quantity, 0)} items in your cart (${money(cart.subtotal)}).`,
      attachments: [{ type: "cart", cart: clone(cart) }],
      suggestions: ["Add packing cubes to my cart", "Add a power bank to my cart", "Shipping cost?"],
    };
  }

  // Order Agent → orders (.xlsx)
  if (id || /(order|track|deliver|shipping status|where is my|package|arriv)/.test(m)) {
    const order = id ? ORDERS.find((o) => o.order_id === id) : ORDERS.find((o) => o.status !== "delivered");
    if (!order) {
      return { ...base, agent: "order", tool: "orders_xlsx", intent: "order_status",
        reply: `I couldn't find order ${id}. Order IDs look like NV558721. Could you check it?`,
        suggestions: ["Show my orders", "Talk to a human"] };
    }
    const when = order.status === "delivered"
      ? `It was delivered on ${dayOnly(order.timeline.at(-1)?.at ?? null)}.`
      : `It's ${STATUS_LABEL[order.status].toLowerCase()} and expected ${dayOnly(order.eta)}.`;
    return {
      ...base, agent: "order", tool: "orders_xlsx", intent: "order_status",
      reply: `Your order #${order.order_id} (${order.product_name}). ${when}`,
      attachments: [{ type: "order", order: clone(order) }],
      suggestions: ["Change my address", "Return this item", "Talk to a human"],
    };
  }

  // Support Agent → FAQ documents
  const hits = searchFaqs(m).slice(0, 3);
  if (hits.length && !/^(hi|hello|hey)\b/.test(m)) {
    return {
      ...base, agent: "support", tool: "faq_docs", intent: "faq",
      reply: hits[0].answer,
      attachments: [{ type: "faq", faqs: hits }],
      suggestions: ["That didn't help, talk to a human", "Where is my order?"],
    };
  }

  // Managing Agent fallback
  return {
    ...base, agent: "managing", tool: "router", intent: "smalltalk",
    reply: `Hi ${CUSTOMER.name}! I can track orders, manage your cart, answer questions from our help docs, or hand you to a person. What do you need?`,
    suggestions: ["Is my order on the way?", "Show my cart", "Return policy", "Talk to a human"],
  };
}

export const mockApi: SupportApi = {
  async sendMessage(req) { await delay(700 + Math.random() * 700); return route(req.message); },
  async streamMessage(req, onEvent) {
    // play the reply back the way the real stream does: the route, then the text a few words at a time
    await delay(300);
    const res = route(req.message);
    onEvent({ type: "step", gate: "passed" });
    onEvent({ type: "step", agent: "managing" });
    if (res.agent !== "managing") {
      await delay(250);
      onEvent({ type: "step", agent: res.agent });
      const source = res.tool && res.tool !== "router" && res.tool !== "safety_gate" ? res.tool : null;
      if (source) onEvent({ type: "step", agent: res.agent, tool: res.intent ?? "lookup", source, error: false });
    }
    for (const word of res.reply.split(/(?<= )/)) { await delay(25); onEvent({ type: "delta", text: word }); }
    return res;
  },
  async listOrders() { await delay(); return clone(ORDERS); },
  async getOrder(id) {
    await delay();
    const o = ORDERS.find((x) => x.order_id === id.toUpperCase());
    if (!o) throw new Error(`Order ${id} not found`);
    return clone(o);
  },
  async getCart() { await delay(250); return clone(cart); },
  async addToCart(product_id, quantity = 1) {
    await delay(300);
    const p = CATALOG.find((x) => x.product_id === product_id);
    if (!p) throw new Error("Unknown product");
    const ex = cart.items.find((i) => i.product_id === product_id);
    if (ex) ex.quantity += quantity; else cart.items.push({ item_id: "ci_" + uid(), ...p, quantity });
    return clone(recalc(cart));
  },
  async updateCartItem(item_id, quantity) {
    await delay(200);
    cart.items = cart.items.map((i) => (i.item_id === item_id ? { ...i, quantity } : i)).filter((i) => i.quantity > 0);
    return clone(recalc(cart));
  },
  async removeCartItem(item_id) {
    await delay(200);
    cart.items = cart.items.filter((i) => i.item_id !== item_id);
    return clone(recalc(cart));
  },
  async searchFaqs(q = "") { await delay(200); return clone(searchFaqs(q)); },
  async faqStats() {
    await delay(150);
    return { total: FAQS.length, documents: FAQS.length, learned: 0, indexed: 0, embedder: "mock (keyword search)", vector_store: "none" };
  },
  async escalate() {
    await delay(900);
    return { ticket_id: "ESC-" + Math.floor(100000 + Math.random() * 900000), status: "sent", channel: "gmail",
      created_at: new Date().toISOString(), expected_response: "within 24 hours" };
  },
  async searchProducts({ q = "" } = {}) {
    await delay(200);
    const words = q.toLowerCase().split(/\W+/).filter(Boolean);
    const all: Product[] = CATALOG.map((p) => ({ ...p, in_stock: true }));
    return all.filter((p) => words.every((w) => p.name.toLowerCase().includes(w)));
  },
  async substitutes() { await delay(200); return []; },
  async uploadAttachment(file, conversation_id) {
    await delay(300);
    return { attachment_id: "att_" + uid(), filename: file.name, size: file.size, conversation_id,
      content_type: file.type as "image/png" | "image/jpeg" | "application/pdf", created_at: new Date().toISOString() };
  },
  async confirmAction(action_id) { await delay(300); return mockDecision(action_id, true); },
  async declineAction(action_id) { await delay(300); return mockDecision(action_id, false); },
  async pendingFaqs() { await delay(150); return []; },
  async approveFaq(id) { await delay(150); return { ...FAQS[0], id, status: "approved" }; },
  async rejectFaq(id) { await delay(150); return { ...FAQS[0], id }; },
};

function mockDecision(action_id: string, confirmed: boolean): ActionResult {
  const now = new Date().toISOString();
  return { action: { action_id, action: "cancel_order", order_id: "", status: confirmed ? "confirmed" : "declined", created_at: now, decided_at: now },
    order: null, message: confirmed ? "Done." : "Okay, nothing changed." };
}

export { CATALOG };
