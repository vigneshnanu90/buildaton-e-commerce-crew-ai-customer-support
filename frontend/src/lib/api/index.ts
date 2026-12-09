import type {
  ActionResult, Cart, ChatRequest, ChatResponse, ChatStreamEvent, EscalationRequest, EscalationTicket, Faq, KnowledgeStats, Order, Product, UploadedFile,
} from "../types";
import { httpApi } from "./http";
import { mockApi } from "./mock";

/** Everything the UI needs from the backend. Components only ever import `api` from here. */
export interface SupportApi {
  sendMessage(req: ChatRequest): Promise<ChatResponse>;
  /** Same as sendMessage, reporting progress (agent steps, reply text as it is written) through onEvent. */
  streamMessage(req: ChatRequest, onEvent: (e: ChatStreamEvent) => void): Promise<ChatResponse>;
  listOrders(): Promise<Order[]>;
  getOrder(id: string): Promise<Order>;
  getCart(): Promise<Cart>;
  addToCart(product_id: string, quantity?: number): Promise<Cart>;
  updateCartItem(item_id: string, quantity: number): Promise<Cart>;
  removeCartItem(item_id: string): Promise<Cart>;
  searchFaqs(q?: string): Promise<Faq[]>;
  faqStats(): Promise<KnowledgeStats>;
  escalate(req: EscalationRequest): Promise<EscalationTicket>;
  searchProducts(opts?: { q?: string; category?: string; inStock?: boolean }): Promise<Product[]>;
  substitutes(product_id: string): Promise<Product[]>;
  uploadAttachment(file: File, conversation_id?: string): Promise<UploadedFile>;
  /** Cancel/delete from chat only happens when the customer presses Confirm on the card. */
  confirmAction(action_id: string): Promise<ActionResult>;
  declineAction(action_id: string): Promise<ActionResult>;
  /** Answers learned in chat wait for review before search uses them. */
  pendingFaqs(): Promise<Faq[]>;
  approveFaq(id: string): Promise<Faq>;
  rejectFaq(id: string): Promise<Faq>;
}

export const USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK !== "false";
export const api: SupportApi = USE_MOCK ? mockApi : httpApi;
