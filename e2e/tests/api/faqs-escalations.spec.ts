import { existsSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { learnedFaqPath, readSheet, resetData } from "../../helpers/data";
import { API_URL, UI_URL } from "../../helpers/env";
import { tc } from "../../helpers/tc";

test.beforeEach(() => resetData());

/** Meaning-based search needs OpenAI embeddings. Without a key (e.g. GitHub CI) the API falls back to keyword
 * search, so the tests that check meaning are skipped there; they run wherever backend/.env has the key. */
async function needsOpenAIEmbeddings(request: import("@playwright/test").APIRequestContext) {
  const health = await (await request.get("/api/health")).json();
  test.skip(!String(health.faq?.embedder ?? "").startsWith("openai"), "needs OpenAI embeddings (no OPENAI_API_KEY)");
}

// ---- FAQ documents (RAG) ------------------------------------------------------------------------

tc("API-FAQ-01", "List all FAQs from the documents", {
  type: "positive", req: ["REQ-API", "REQ-FAQ"],
  expected: "200; 50 FAQs in 7 categories, each with its source document",
}, async ({ request }) => {
  const faqs = await (await request.get("/api/faqs")).json();
  expect(faqs).toHaveLength(50);
  expect(new Set(faqs.map((f: { category: string }) => f.category))).toEqual(
    new Set(["Orders", "Shipping", "Returns", "Payments", "Cart", "Account", "Products"]));
  for (const f of faqs) expect(f.source).toMatch(/\.md$/);
});

tc("API-FAQ-02", "Category filter", {
  type: "positive", req: ["REQ-API", "REQ-FAQ"],
  expected: "?category=Returns returns only the Returns FAQs",
}, async ({ request }) => {
  const faqs = await (await request.get("/api/faqs", { params: { category: "Returns" } })).json();
  expect(faqs.length).toBeGreaterThan(0);
  for (const f of faqs) expect(f.category).toBe("Returns");
});

tc("API-FAQ-11", "Unknown or wrongly cased category is a validation error", {
  type: "negative", req: ["REQ-API", "REQ-FAQ"],
  expected: "422 for ?category=Weather and ?category=returns (categories are an exact enum)",
}, async ({ request }) => {
  expect((await request.get("/api/faqs", { params: { category: "Weather" } })).status()).toBe(422);
  expect((await request.get("/api/faqs", { params: { category: "returns" } })).status()).toBe(422);
});

tc("API-FAQ-03", "Semantic (vector) search matches meaning, not just words", {
  type: "positive", req: ["REQ-API", "REQ-FAQ"],
  expected: "'how many days until I get my money back' -> top result is the refund-timing FAQ, with a similarity score, best first",
}, async ({ request }) => {
  await needsOpenAIEmbeddings(request);
  const hits = await (await request.get("/api/faqs", { params: { q: "how many days until I get my money back" } })).json();
  expect(hits[0].question).toMatch(/refund/i);
  const scores = hits.map((h: { score: number }) => h.score);
  expect(scores[0]).toBeGreaterThan(0.4);
  expect(scores).toEqual([...scores].sort((a, b) => b - a));
});

tc("API-FAQ-04", "Search with no related FAQ returns an empty list", {
  type: "edge", req: ["REQ-API", "REQ-FAQ"],
  expected: "200 [] for an unrelated query (below the 'related' similarity threshold)",
}, async ({ request }) => {
  const hits = await (await request.get("/api/faqs", { params: { q: "quantum chromodynamics lattice gauge theory" } })).json();
  expect(hits).toEqual([]);
});

tc("API-FAQ-05", "Knowledge base stats show the vector index", {
  type: "positive", req: ["REQ-API", "REQ-FAQ"],
  expected: "total 50, learned 0, indexed 50, vector_store chromadb",
}, async ({ request }) => {
  expect(await (await request.get("/api/faqs/stats")).json()).toMatchObject({
    total: 50, documents: 50, learned: 0, indexed: 50, vector_store: "chromadb" });
});

tc("API-FAQ-06", "Add a learned answer: written to learned_faq.md, indexed and searchable", {
  type: "positive", req: ["REQ-API", "REQ-FAQ"],
  expected: "201 created=true, origin learned; stats learned=1; a reworded search finds it first",
}, async ({ request }) => {
  const res = await request.post("/api/faqs", {
    data: { question: "Do you offer student discounts?", answer: "We don't have a student discount, but NovaPoints help you save.", category: "Payments" } });
  expect(res.status()).toBe(201);
  const saved = await res.json();
  expect(saved).toMatchObject({ created: true, faq: { origin: "learned", category: "Payments" } });
  expect(existsSync(learnedFaqPath())).toBe(true);
  expect((await (await request.get("/api/faqs/stats")).json()).learned).toBe(1);
  const hits = await (await request.get("/api/faqs", { params: { q: "discount for students" } })).json();
  expect(hits[0].id).toBe(saved.faq.id);
});

tc("API-FAQ-07", "The same question (reworded) is not saved twice", {
  type: "edge", req: ["REQ-API", "REQ-FAQ"],
  expected: "Second POST returns created=false with the existing FAQ; learned count stays 1",
}, async ({ request }) => {
  await needsOpenAIEmbeddings(request);
  const data = { question: "Do you offer student discounts?", answer: "No student discount yet.", category: "Payments" };
  const first = await (await request.post("/api/faqs", { data })).json();
  const second = await (await request.post("/api/faqs", { data: { ...data, question: "Do you have a student discount?" } })).json();
  expect(second.created).toBe(false);
  expect(second.faq.id).toBe(first.faq.id);
  expect((await (await request.get("/api/faqs/stats")).json()).learned).toBe(1);
});

tc("API-FAQ-08", "A question that already exists in the documents is not added", {
  type: "edge", req: ["REQ-API", "REQ-FAQ"],
  expected: "created=false and the document FAQ is returned",
}, async ({ request }) => {
  const r = await (await request.post("/api/faqs", { data: { question: "When will I receive my refund?", answer: "Soon.", category: "Returns" } })).json();
  expect(r.created).toBe(false);
  expect(r.faq.origin).toBe("document");
});

tc("API-FAQ-09", "Invalid FAQ bodies are rejected", {
  type: "negative", req: ["REQ-API", "REQ-FAQ"],
  expected: "422 for a too-short question/answer and for an unknown category",
}, async ({ request }) => {
  expect((await request.post("/api/faqs", { data: { question: "Hi?", answer: "A valid answer", category: "Orders" } })).status()).toBe(422);
  expect((await request.post("/api/faqs", { data: { question: "A valid question?", answer: "No", category: "Orders" } })).status()).toBe(422);
  expect((await request.post("/api/faqs", { data: { question: "A valid question?", answer: "A valid answer", category: "Weather" } })).status()).toBe(422);
});

tc("API-FAQ-10", "Delete a learned answer; document FAQs can't be deleted", {
  type: "negative", req: ["REQ-API", "REQ-FAQ"],
  expected: "DELETE learned -> 200 and gone from search; DELETE a document FAQ -> 409; unknown id -> 404",
}, async ({ request }) => {
  const saved = await (await request.post("/api/faqs", {
    data: { question: "Can I pay with a gift voucher from another shop?", answer: "Only NovaShop gift cards work at checkout.", category: "Payments" } })).json();
  expect((await request.delete(`/api/faqs/${saved.faq.id}`)).status()).toBe(200);
  expect((await (await request.get("/api/faqs/stats")).json()).learned).toBe(0);
  const docFaq = (await (await request.get("/api/faqs")).json())[0];
  expect((await request.delete(`/api/faqs/${docFaq.id}`)).status()).toBe(409);
  expect((await request.delete("/api/faqs/learned-missing")).status()).toBe(404);
});

// ---- Gmail escalation ---------------------------------------------------------------------------

const ticket = { name: "Vignesh", email: "vignesh@example.com", subject: "Package late", message: "My order is late", order_id: "NV558721" };

tc("API-ESC-01", "Create an escalation ticket (Gmail off in tests -> queued)", {
  type: "positive", req: ["REQ-API", "REQ-GMAIL"],
  expected: "201; ticket id, channel gmail, status queued (no Gmail credentials), 24h response; a row in escalations.xlsx",
}, async ({ request }) => {
  const res = await request.post("/api/escalations", { data: ticket });
  expect(res.status()).toBe(201);
  const t = await res.json();
  expect(t).toMatchObject({ channel: "gmail", status: "queued" });
  expect(t.expected_response).toMatch(/24 hours/);
  const rows = await readSheet("escalations.xlsx", "tickets");
  expect(rows.at(-1)).toMatchObject({ ticket_id: t.ticket_id, subject: "Package late", order_id: "NV558721" });
});

tc("API-ESC-02", "Get and list tickets", {
  type: "positive", req: ["REQ-API", "REQ-GMAIL"],
  expected: "GET /api/escalations/{id} returns the ticket; ?email= lists it",
}, async ({ request }) => {
  const t = await (await request.post("/api/escalations", { data: ticket })).json();
  expect((await (await request.get(`/api/escalations/${t.ticket_id}`)).json()).ticket_id).toBe(t.ticket_id);
  const list = await (await request.get("/api/escalations", { params: { email: "vignesh@example.com" } })).json();
  expect(list.map((x: { ticket_id: string }) => x.ticket_id)).toContain(t.ticket_id);
});

tc("API-ESC-03", "Ticket validation: missing fields and invalid email", {
  type: "negative", req: ["REQ-API", "REQ-GMAIL"],
  expected: "422 for empty subject, empty message, missing name and 'not-an-email'; nothing written",
}, async ({ request }) => {
  for (const bad of [{ subject: "" }, { message: "" }, { name: undefined }, { email: "not-an-email" }]) {
    expect((await request.post("/api/escalations", { data: { ...ticket, ...bad } })).status()).toBe(422);
  }
  expect(await readSheet("escalations.xlsx", "tickets")).toHaveLength(0);
});

tc("API-ESC-04", "Unknown ticket returns 404", {
  type: "negative", req: ["REQ-API", "REQ-GMAIL"],
  expected: "404",
}, async ({ request }) => {
  expect((await request.get("/api/escalations/TCK-NOPE")).status()).toBe(404);
});

tc("API-ESC-05", "Ticket without an order ID is accepted", {
  type: "edge", req: ["REQ-API", "REQ-GMAIL"],
  expected: "201 when order_id is omitted",
}, async ({ request }) => {
  const { order_id: _, ...noOrder } = ticket;
  expect((await request.post("/api/escalations", { data: noOrder })).status()).toBe(201);
});

// ---- platform -----------------------------------------------------------------------------------

tc("API-SYS-01", "Health check and active chat engine", {
  type: "positive", req: ["REQ-API"],
  expected: "/health -> {status: ok}; /api/chat/engine reports the CrewAI agents",
}, async ({ request }) => {
  expect(await (await request.get("/health")).json()).toEqual({ status: "ok" });
  expect(JSON.stringify(await (await request.get("/api/chat/engine")).json())).toContain("agents");
});

tc("API-SYS-02", "CORS allows the UI origin", {
  type: "positive", req: ["REQ-API", "REQ-UI"],
  expected: "Preflight from the UI origin is allowed (access-control-allow-origin echoes it)",
}, async ({ request }) => {
  const res = await request.fetch(`${API_URL}/api/chat`, {
    method: "OPTIONS",
    headers: { Origin: UI_URL, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type" },
  });
  expect(res.status()).toBe(200);
  expect(res.headers()["access-control-allow-origin"]).toBe(UI_URL);
});

tc("API-SYS-03", "CORS rejects an unknown origin", {
  type: "negative", req: ["REQ-API"],
  expected: "Preflight from http://evil.example gets no allow-origin header (400)",
}, async ({ request }) => {
  const res = await request.fetch(`${API_URL}/api/chat`, {
    method: "OPTIONS",
    headers: { Origin: "http://evil.example", "Access-Control-Request-Method": "POST" },
  });
  expect(res.headers()["access-control-allow-origin"]).toBeUndefined();
});

tc("API-SYS-04", "Chat request validation", {
  type: "negative", req: ["REQ-API", "REQ-MANAGE"],
  expected: "422 for an empty message, a missing conversation_id and a message over 4000 characters (no LLM call)",
}, async ({ request }) => {
  expect((await request.post("/api/chat", { data: { conversation_id: "v", message: "" } })).status()).toBe(422);
  expect((await request.post("/api/chat", { data: { message: "hi" } })).status()).toBe(422);
  expect((await request.post("/api/chat", { data: { conversation_id: "v", message: "x".repeat(4001) } })).status()).toBe(422);
});

tc("API-SYS-05", "Unknown route and wrong method", {
  type: "negative", req: ["REQ-API"],
  expected: "404 for /api/nothing, 405 for PATCH /api/cart",
}, async ({ request }) => {
  expect((await request.get("/api/nothing")).status()).toBe(404);
  expect((await request.patch("/api/cart", { data: {} })).status()).toBe(405);
});
