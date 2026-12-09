import { test, type TestDetails } from "@playwright/test";

/** Requirements from the assignment diagram: UI -> FastAPI -> Managing Agent -> Order / Support Agents. */
export const REQUIREMENTS = {
  "REQ-UI": "UI (Next.js) shows the agents' answers, orders, cart, FAQs and escalation",
  "REQ-API": "FastAPI layer: POST / PUT / GET / DELETE routes, validation and error codes",
  "REQ-MANAGE": "Managing Agent routes every message to the Order Agent or the Support Agent",
  "REQ-CART": "Order Agent - Cart queries (append): adding appends a row to cart.xlsx, removing deletes it",
  "REQ-ORDERS": "Order Agent - Order queries (xlsx): answers from orders.xlsx; cancel / delete change the workbook once confirmed",
  "REQ-FAQ": "Support Agent - FAQ documents: answers from the FAQ knowledge base (RAG) and learns new answers",
  "REQ-GMAIL": "Support Agent - Gmail escalation: hand-off to a human support ticket",
  "REQ-ATTACH": "File attachments in chat: PNG/JPG/PDF up to 5 MB, type and size checks, emailed with the escalation",
  "REQ-CUSTOMER": "One demo customer (Vignesh, Chennai): every order, the cart and tickets are theirs, prices in rupees",
  "REQ-SAFETY": "Safety gate 'valid & safe?': prompt injection, abuse and personal data refused and logged",
  "REQ-DEDUPE": "Duplicate escalations: a second ticket for the same issue within 24 hours is refused",
  "REQ-GOVERN": "Safeguards: confirm before cancel/delete (action log), review before a learned answer is reused, email retries, /metrics",
  "REQ-CATALOG": "200-product catalog with brands and stock; out-of-stock items get substitutes from other brands",
} as const;

export type Req = keyof typeof REQUIREMENTS;
export type CaseType = "positive" | "negative" | "edge";

interface Meta {
  type: CaseType;
  req: Req[];
  expected: string;
}

/** A test case with an ID and the metadata the report (TEST_REPORT.md) is built from. */
export function tc(id: string, title: string, meta: Meta, body: Parameters<typeof test>[2]) {
  const details: TestDetails = {
    tag: [`@${meta.type}`, ...meta.req.map((r) => `@${r}`)],
    annotation: [{ type: "expected", description: meta.expected }],
  };
  test(`${id} ${title}`, details, body);
}
