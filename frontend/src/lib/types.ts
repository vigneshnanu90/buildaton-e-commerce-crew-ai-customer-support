// Shared types. These mirror the JSON the FastAPI backend is expected to return.
// GUESS: field names are proposals; align them with the Pydantic models when the backend is built.

export type AgentName = "managing" | "order" | "support";
export type AgentTool = "cart" | "orders_xlsx" | "faq_docs" | "gmail_escalation" | "router" | "safety_gate";
/** Why the safety gate refused a message (no agent saw it). */
export type SafetyCategory = "invalid" | "prompt_injection" | "abuse" | "pii";

/** The demo customer (lib/customer.ts). */
export interface Profile {
  name: string;
  email: string;
  city: string;
  address: string;
  avatar: string;
}

export interface Product {
  product_id: string;
  name: string;
  image: string;
  price: number;
  category?: string | null;
  description?: string | null;
  brand?: string | null;
  product_type?: string | null;
  stock?: number | null;
  in_stock: boolean;
}

/** A file attached in chat as proof (PNG, JPG or PDF, max 5 MB). */
export interface UploadedFile {
  attachment_id: string;
  filename: string;
  content_type: "image/png" | "image/jpeg" | "application/pdf";
  size: number;
  conversation_id?: string | null;
  created_at: string;
}

export type OrderStatus = "placed" | "processing" | "shipped" | "out_for_delivery" | "delivered" | "cancelled";
export type PaymentStatus = "paid" | "pending" | "refunded" | "failed";

export interface OrderEvent {
  status: OrderStatus;
  label: string;
  at: string | null; // ISO time; null = not reached yet
  estimated?: boolean;
}

export interface Order {
  order_id: string;
  customer_email: string;
  product_name: string;
  product_image: string; // emoji placeholder in phase 1
  product_description?: string | null;
  quantity: number;
  total: number;
  currency: string;
  ordered_at: string;
  status: OrderStatus;
  eta: string | null;
  shipping_address?: string | null;
  payment_method?: string | null;
  payment_status?: PaymentStatus | null;
  carrier?: string | null;          // set once the order ships
  tracking_number?: string | null;
  timeline: OrderEvent[];
}

export interface CartItem {
  item_id: string;
  product_id: string;
  name: string;
  image: string;
  price: number;
  quantity: number;
}

export interface Cart {
  items: CartItem[];
  subtotal: number;
  currency: string;
}

export type FaqCategory = "Orders" | "Shipping" | "Returns" | "Payments" | "Cart" | "Account" | "Products";

export interface Faq {
  id: string;
  category: FaqCategory;
  question: string;
  answer: string;
  source: string; // which FAQ document the answer came from
  origin?: "document" | "learned"; // "learned" = the Support Agent added it from a chat answer
  learned_at?: string | null;
  status?: "approved" | "pending"; // "pending" = learned in chat, waiting for review (not used in search yet)
  score?: number | null; // vector similarity to the search query (0-1), only in searches
}

/** Size of the FAQ knowledge base and its vector index (RAG). */
export interface KnowledgeStats {
  total: number;
  documents: number;
  learned: number;
  pending_review?: number; // learned answers waiting for approval
  indexed: number;
  embedder: string;
  vector_store: string;
}

export interface EscalationRequest {
  name: string;
  email: string;
  subject: string;
  message: string;
  order_id?: string;
  conversation_id?: string;
  attachment_ids?: string[];
}

export interface EscalationTicket {
  ticket_id: string;
  // queued = waiting for an email (re)try; sending = going out now; failed = gave up after retries;
  // needs_check = a send was cut off, the team checks its inbox before sending again
  status: "sent" | "queued" | "sending" | "failed" | "needs_check";
  channel: "gmail";
  created_at: string;
  expected_response: string;
  attachments?: string[]; // file names emailed with the ticket
  attempts?: number;
}

export type OrderAction = "cancel_order" | "delete_order";

/** A cancel/delete waiting for the customer's Confirm, and its outcome (orders.xlsx → actions). */
export interface PendingAction {
  action_id: string;
  action: OrderAction;
  order_id: string;
  status: "pending" | "confirmed" | "declined" | "expired" | "done";
  source?: "chat" | "api";
  conversation_id?: string | null;
  created_at: string;
  expires_at?: string | null;
  decided_at?: string | null;
  detail?: string | null;
}

export interface ActionResult {
  action: PendingAction;
  order: Order | null; // null once deleted
  message: string;
}

/** Rich content the assistant can attach under a text reply. */
export type ChatAttachment =
  | { type: "order"; order: Order }
  | { type: "cart"; cart: Cart }
  | { type: "faq"; faqs: Faq[]; match?: "strong" | "weak" | "none" | null; retrieval?: "vector" | "keyword" | null; used?: boolean }
  | { type: "knowledge_saved"; faq: Faq; created: boolean }
  | { type: "escalation_form"; order_id?: string }
  | { type: "escalation_ticket"; ticket: EscalationTicket; duplicate?: boolean }
  | { type: "products"; products: Product[]; out_of_stock?: Product | null }
  | { type: "confirm_action"; action: PendingAction; order: Order };

export interface ChatRequest {
  conversation_id: string;
  message: string;
  attachment_ids?: string[];
}

export interface ChatResponse {
  message_id: string;
  reply: string;
  agent: AgentName;      // which agent produced the answer (from the managing agent's routing)
  tool?: AgentTool;      // which data source / action it used
  intent?: string;
  attachments?: ChatAttachment[];
  suggestions?: string[];
  engine?: "agents" | "rules"; // CrewAI crew, or the backend's offline keyword router
  route?: string[];            // agents that took part, e.g. ["managing_agent", "order_agent"]
  safety?: SafetyCategory | null; // set when the safety gate refused the message
  files?: UploadedFile[];         // attachments that came with the message
  usage?: TokenUsage | null;      // LLM tokens for this reply (agents engine only)
}

/** What POST /api/chat/stream reports while the agents work (before the final ChatResponse). */
export type ChatStreamEvent =
  | {
      type: "step";
      gate?: "passed";            // the safety gate let the message through
      agent?: AgentName;          // an agent's turn started (alone), or the agent that called a tool / handed off
      tool?: string;              // a tool call: its name, data source and whether it failed
      source?: AgentTool | null;
      error?: boolean;
      handoff?: AgentName;        // the agent the message was handed to
    }
  | { type: "delta"; text: string };

export interface TokenUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  llm_calls: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  at: string;
  agent?: AgentName;
  tool?: AgentTool;
  attachments?: ChatAttachment[];
  suggestions?: string[];
  files?: UploadedFile[];        // user message: files sent with it
  safety?: SafetyCategory | null; // assistant message: the safety gate refused the user's message
  usage?: TokenUsage | null;      // assistant message: LLM tokens spent on it
}
