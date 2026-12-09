"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { uid } from "@/lib/format";
import type { Cart, ChatMessage, ChatStreamEvent, UploadedFile } from "@/lib/types";
import { liveRouteOf, PENDING_ROUTE, type RouteNode } from "@/lib/route";
import { FIRST_NAME } from "@/lib/customer";

/* ---------- Cart ---------- */
interface CartCtx {
  cart: Cart | null;
  count: number;
  setCart: (c: Cart) => void;
  refresh: () => Promise<void>;
}
const CartContext = createContext<CartCtx | null>(null);

/* ---------- Chat ---------- */
interface ChatCtx {
  conversationId: string;
  messages: ChatMessage[];
  pending: boolean;
  draft: string;             // the reply text streamed so far (while pending)
  liveRoute: RouteNode[];    // how far the message in flight has got (while pending)
  error: string | null;
  send: (text: string, files?: UploadedFile[]) => Promise<void>;
  files: UploadedFile[]; // everything attached in this conversation (goes with an escalation)
  push: (m: Omit<ChatMessage, "id" | "at">) => void;
  reset: () => void;
  drawerOpen: boolean;
  setDrawerOpen: (v: boolean) => void;
}
const ChatContext = createContext<ChatCtx | null>(null);

const greeting = (name: string): ChatMessage => ({
  id: "welcome",
  role: "assistant",
  agent: "managing",
  tool: "router",
  at: new Date().toISOString(),
  text: `Hi ${name}! I'm Nova, your shopping support assistant. I can track orders, manage your cart, answer questions, or connect you with our team.`,
  suggestions: ["Is my order on the way?", "Show my cart", "How do returns work?", "Talk to a human"],
});

/** The cart and the chat with Nova, for the demo customer (lib/customer.ts). */
export function Providers({ children }: { children: React.ReactNode }) {
  const [cart, setCart] = useState<Cart | null>(null);
  const refresh = useCallback(async () => setCart(await api.getCart()), []);
  useEffect(() => { api.getCart().then(setCart).catch(() => {}); }, []); // offline: banner in the app shell
  const count = cart?.items.reduce((s, i) => s + i.quantity, 0) ?? 0;

  const [conversationId, setConversationId] = useState(() => "conv_" + uid());
  const [messages, setMessages] = useState<ChatMessage[]>(() => [greeting(FIRST_NAME)]);
  const [files, setFiles] = useState<UploadedFile[]>([]);
  const [pending, setPending] = useState(false);
  const [draft, setDraft] = useState("");
  const [steps, setSteps] = useState<ChatStreamEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const busy = useRef(false);

  const push = useCallback((m: Omit<ChatMessage, "id" | "at">) => {
    setMessages((prev) => [...prev, { ...m, id: uid(), at: new Date().toISOString() }]);
  }, []);

  const send = useCallback(async (text: string, attached: UploadedFile[] = []) => {
    const t = text.trim() || (attached.length ? `Attached: ${attached.map((f) => f.filename).join(", ")}` : "");
    if (!t || busy.current) return;
    busy.current = true;
    setError(null);
    push({ role: "user", text: t, files: attached.length ? attached : undefined });
    setPending(true);
    setDraft("");
    setSteps([]);
    try {
      const res = await api.streamMessage({ conversation_id: conversationId, message: t,
        ...(attached.length ? { attachment_ids: attached.map((f) => f.attachment_id) } : {}) },
        (e) => {
          if (e.type === "delta") setDraft((d) => d + e.text);
          else {
            setSteps((s) => [...s, e]);
            setDraft(""); // text written before a tool call or handoff wasn't the reply
          }
        });
      if (attached.length) setFiles((prev) => [...prev, ...attached]);
      push({ role: "assistant", text: res.reply, agent: res.agent, tool: res.tool, attachments: res.attachments,
        suggestions: res.suggestions, safety: res.safety, usage: res.usage });
      if (res.tool === "cart") refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Please try again.");
    } finally {
      setPending(false);
      setDraft("");
      setSteps([]);
      busy.current = false;
    }
  }, [conversationId, push, refresh]);

  const reset = useCallback(() => {
    setConversationId("conv_" + uid());
    setMessages([greeting(FIRST_NAME)]);
    setFiles([]);
    setError(null);
  }, []);

  // stable while only text streams in, so the route animation isn't restarted by every chunk
  const liveRoute = useMemo(() => (steps.length ? liveRouteOf(steps) : PENDING_ROUTE), [steps]);
  const chat = useMemo(() => ({ conversationId, messages, pending, draft, liveRoute, error, send, files, push, reset, drawerOpen, setDrawerOpen }),
    [conversationId, messages, pending, draft, liveRoute, error, send, files, push, reset, drawerOpen]);

  return (
    <CartContext.Provider value={{ cart, count, setCart, refresh }}>
      <ChatContext.Provider value={chat}>{children}</ChatContext.Provider>
    </CartContext.Provider>
  );
}

export const useCart = () => {
  const c = useContext(CartContext);
  if (!c) throw new Error("useCart outside Providers");
  return c;
};
export const useChat = () => {
  const c = useContext(ChatContext);
  if (!c) throw new Error("useChat outside Providers");
  return c;
};
