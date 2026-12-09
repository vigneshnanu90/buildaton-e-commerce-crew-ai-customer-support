import type {
  ActionResult, Cart, ChatRequest, ChatResponse, ChatStreamEvent, EscalationRequest, EscalationTicket, Faq, KnowledgeStats, Order, Product, UploadedFile,
} from "../types";
import { ENDPOINTS } from "./endpoints";
import type { SupportApi } from "./index";

const BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  /** `body` is the full JSON error, e.g. {detail, ticket} for a duplicate escalation or {detail, substitutes}. */
  constructor(public status: number, message: string, public body: Record<string, unknown> = {}) {
    super(message);
  }
}

// Fired on window whenever reachability changes, so the app shell can show an "API offline" banner.
export const API_STATUS_EVENT = "nova:api-status";
let online: boolean | null = null;
function setOnline(next: boolean) {
  if (online === next || typeof window === "undefined") return;
  online = next;
  window.dispatchEvent(new CustomEvent(API_STATUS_EVENT, { detail: { online: next, base: BASE } }));
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    const form = init?.body instanceof FormData; // the browser sets the multipart boundary itself
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { ...(form ? {} : { "Content-Type": "application/json" }), ...(init?.headers ?? {}) },
    });
  } catch {
    // Network failure (backend not running, wrong URL, CORS): no HTTP status to report.
    setOnline(false);
    throw new ApiError(0, `Can't reach the NovaShop API at ${BASE}. Is the backend running?`);
  }
  setOnline(true);
  if (!res.ok) {
    let detail: unknown = res.statusText;
    let body: Record<string, unknown> = {};
    try {
      body = await res.json();
      detail = body.detail ?? detail; // FastAPI puts errors in `detail`
    } catch {}
    throw new ApiError(res.status, typeof detail === "string" ? detail : "Please check the form and try again.", body);
  }
  return res;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await send(path, init)).json() as Promise<T>;
}

/**
 * POST /api/chat/stream: Server-Sent Events ("step", "delta", then "done" with the ChatResponse or
 * "error"). Errors before the stream starts (422, 404, 429) come back as normal HTTP errors.
 */
async function streamChat(req: ChatRequest, onEvent: (e: ChatStreamEvent) => void): Promise<ChatResponse> {
  const res = await send(ENDPOINTS.chatStream, { method: "POST", body: json(req), headers: { Accept: "text/event-stream" } });
  if (!res.body) return res.json() as Promise<ChatResponse>;
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let end: number;
    buffer = buffer.replace(/\r\n/g, "\n");
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message", data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (!data) continue;
      const payload = JSON.parse(data);
      if (event === "done") { reader.cancel().catch(() => {}); return payload as ChatResponse; }
      if (event === "error") throw new ApiError(500, payload.detail ?? "Something went wrong. Please try again.");
      onEvent(payload as ChatStreamEvent);
    }
  }
  throw new ApiError(0, "The reply was cut off. Please try again.");
}

const json = (body: unknown) => JSON.stringify(body);

export const httpApi: SupportApi = {
  sendMessage: (req: ChatRequest) => request<ChatResponse>(ENDPOINTS.chat, { method: "POST", body: json(req) }),
  streamMessage: streamChat,
  listOrders: () => request<Order[]>(ENDPOINTS.orders),
  getOrder: (id) => request<Order>(ENDPOINTS.order(id)),
  getCart: () => request<Cart>(ENDPOINTS.cart),
  addToCart: (product_id, quantity = 1) =>
    request<Cart>(ENDPOINTS.cartItems, { method: "POST", body: json({ product_id, quantity }) }),
  updateCartItem: (item_id, quantity) =>
    request<Cart>(ENDPOINTS.cartItem(item_id), { method: "PUT", body: json({ quantity }) }),
  removeCartItem: (item_id) => request<Cart>(ENDPOINTS.cartItem(item_id), { method: "DELETE" }),
  searchFaqs: (q = "") => request<Faq[]>(`${ENDPOINTS.faqs}?q=${encodeURIComponent(q)}`),
  faqStats: () => request<KnowledgeStats>(ENDPOINTS.faqStats),
  escalate: (req: EscalationRequest) =>
    request<EscalationTicket>(ENDPOINTS.escalations, { method: "POST", body: json(req) }),
  searchProducts: ({ q = "", category = "", inStock } = {}) => {
    const params = new URLSearchParams({ q });
    if (category) params.set("category", category);
    if (inStock !== undefined) params.set("in_stock", String(inStock));
    return request<Product[]>(`${ENDPOINTS.catalog}?${params}`);
  },
  substitutes: (product_id) => request<Product[]>(ENDPOINTS.substitutes(product_id)),
  uploadAttachment: (file, conversation_id) => {
    const body = new FormData();
    body.append("file", file);
    if (conversation_id) body.append("conversation_id", conversation_id);
    return request<UploadedFile>(ENDPOINTS.attachments, { method: "POST", body });
  },
  confirmAction: (id) => request<ActionResult>(ENDPOINTS.confirmAction(id), { method: "POST" }),
  declineAction: (id) => request<ActionResult>(ENDPOINTS.declineAction(id), { method: "POST" }),
  pendingFaqs: () => request<Faq[]>(ENDPOINTS.faqsPending),
  approveFaq: (id) => request<Faq>(ENDPOINTS.faqApprove(id), { method: "POST" }),
  rejectFaq: (id) => request<Faq>(ENDPOINTS.faq(id), { method: "DELETE" }),
};
