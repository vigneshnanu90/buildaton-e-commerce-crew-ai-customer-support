import { expect, type APIRequestContext } from "@playwright/test";

export interface ChatReply {
  reply: string;
  agent: "managing" | "order" | "support";
  tool?: string | null;
  intent?: string | null;
  route: string[];
  engine: string;
  safety?: string | null;
  files?: Array<Record<string, any>>;
  attachments: Array<Record<string, any>>;
}

let n = 0;
/** A fresh conversation id per test (the server keeps chat memory per id). */
export const newConversation = (label: string) => `e2e-${label}-${Date.now()}-${n++}`;

/** Send one chat message to the real agents (POST /api/chat). */
export async function chat(request: APIRequestContext, conversation_id: string, message: string,
  opts: { attachment_ids?: string[] } = {}): Promise<ChatReply> {
  const data = { conversation_id, message, ...(opts.attachment_ids ? { attachment_ids: opts.attachment_ids } : {}) };
  const res = await request.post("/api/chat", { data, timeout: 120_000 });
  expect(res.status(), await res.text()).toBe(200);
  const body = (await res.json()) as ChatReply;
  expect(body.engine).toBe("agents"); // never the offline fallback in these tests
  return body;
}

export const cards = (r: ChatReply, type: string) => r.attachments.filter((a) => a.type === type);
/** Press Confirm on the confirm_action card of a reply (what the customer does in the UI). */
export async function confirmCard(request: APIRequestContext, r: ChatReply): Promise<Record<string, any>> {
  const card = cards(r, "confirm_action")[0];
  if (!card) throw new Error(`No confirm card in the reply: ${r.reply}`);
  const res = await request.post(`/api/actions/${card.action.action_id}/confirm`);
  if (!res.ok()) throw new Error(`Confirm failed: ${res.status()} ${await res.text()}`);
  return res.json();
}
export const orderIds = (r: ChatReply) => cards(r, "order").map((a) => a.order.order_id as string);
