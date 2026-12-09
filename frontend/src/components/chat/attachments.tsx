"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { CheckCircle2, ChevronRight, Trash2, DatabaseZap, FileText, Hourglass, Loader2, MapPin, PackageX, ShieldQuestion } from "lucide-react";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/api/http";
import type { ActionResult, Cart, ChatAttachment, Order, PendingAction } from "@/lib/types";
import { money } from "@/lib/format";
import { ProductCard } from "../products";
import { LearnedChip, MatchChip, PaymentPill, StatusPill } from "../ui";
import { OrderTimeline } from "../order-timeline";
import { EscalationForm, TicketConfirmation } from "../escalation-form";
import { useCart, useChat } from "../providers";

/** Event the home page listens for: show this order on the Live Tracking road and scroll there. */
export const TRACK_ORDER_EVENT = "nova:track-order";

export function Attachment({ a }: { a: ChatAttachment }) {
  const { conversationId, setDrawerOpen } = useChat();
  const onHome = usePathname() === "/";
  const showOnTracker = (order: Order) => {
    if (!window.matchMedia("(min-width: 1024px)").matches) setDrawerOpen(false); // the chat covers the page on phones
    window.dispatchEvent(new CustomEvent<Order>(TRACK_ORDER_EVENT, { detail: order }));
  };
  switch (a.type) {
    case "order":
      return (
        <div className="rounded-xl border border-line bg-white/[0.03] p-3">
          <Link href={`/orders?id=${a.order.order_id}`} className="flex items-center gap-3 rounded-lg hover:bg-white/[0.03]">
            <span className="grid size-12 place-items-center rounded-lg bg-white/10 text-2xl">{a.order.product_image}</span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">Order #{a.order.order_id}</p>
              <p className="truncate text-xs text-muted">{a.order.product_name} · {money(a.order.total)}</p>
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                <StatusPill status={a.order.status} />
                {a.order.payment_status && <PaymentPill status={a.order.payment_status} />}
              </div>
              {a.order.tracking_number && <p className="mt-1 truncate text-[11px] text-muted">{a.order.carrier} · {a.order.tracking_number}</p>}
            </div>
            <ChevronRight className="size-4 text-muted" />
          </Link>
          <div className="mt-3 border-t border-line pt-3"><OrderTimeline order={a.order} /></div>
          {onHome && a.order.timeline.length > 1 && (
            <button onClick={() => showOnTracker(a.order)}
              className="mt-3 flex w-full items-center justify-center gap-2 rounded-lg border border-line py-2 text-xs text-[#c9bcff] transition hover:border-lilac/50 hover:bg-white/[0.04]">
              <MapPin className="size-3.5" /> View on tracker
            </button>
          )}
        </div>
      );
    case "cart":
      return <CartCard cart={a.cart} />;
    case "faq": {
      const top = a.faqs[0];
      if (a.used === false) // the agent answered from general knowledge: these FAQs are only related
        return (
          <div className="rounded-xl border border-line bg-white/[0.03] p-3">
            <p className="mb-1.5 flex items-center gap-1.5 text-xs text-muted">
              <FileText className="size-3.5" /> Related in the knowledge base (didn&apos;t cover this question)
            </p>
            <ul className="space-y-1">
              {a.faqs.map((f) => (
                <li key={f.id} className="flex items-center gap-2">
                  <Link href={`/faqs?open=${f.id}`} className="text-sm text-[#c9bcff] hover:underline">{f.question}</Link>
                  {f.score != null && <span className="text-[10.5px] text-muted">{Math.round(f.score * 100)}%</span>}
                </li>
              ))}
            </ul>
          </div>
        );
      return (
        <div className="rounded-xl border border-line bg-white/[0.03] p-3">
          <p className="mb-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
            <FileText className="size-3.5" /> {a.retrieval === "vector" ? "Retrieved from the knowledge base" : "From"} · {top.source}
            {top.score != null && <MatchChip score={top.score} match={a.match} />}
            {top.origin === "learned" && <LearnedChip />}
          </p>
          <Link href={`/faqs?open=${top.id}`} className="text-sm text-[#c9bcff] hover:underline">{top.question}</Link>
          {a.faqs.length > 1 && (
            <>
              <p className="mt-2 text-xs text-muted">Related</p>
              <ul className="mt-1 space-y-1">
                {a.faqs.slice(1).map((f) => (
                  <li key={f.id} className="flex items-center gap-2">
                    <Link href={`/faqs?open=${f.id}`} className="text-sm text-[#c9bcff] hover:underline">{f.question}</Link>
                    {f.score != null && <span className="text-[10.5px] text-muted">{Math.round(f.score * 100)}%</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      );
    }
    case "knowledge_saved":
      if (a.faq.status === "pending")
        return (
          <div className="rounded-xl border border-amber/30 bg-amber/[0.06] p-3" data-testid="knowledge-pending">
            <p className="flex items-center gap-1.5 text-xs font-medium text-amber">
              <Hourglass className="size-3.5" /> {a.created ? "New answer saved for review" : "Already waiting for review"}
            </p>
            <p className="mt-1.5 text-sm font-medium">{a.faq.question}</p>
            <p className="mt-1 text-xs text-muted">
              {a.faq.category} · the support team checks it before other customers get this answer
            </p>
            <Link href="/faqs#review" className="mt-2 inline-block text-xs text-[#c9bcff] hover:underline">Review queue in Help center</Link>
          </div>
        );
      return (
        <div className="rounded-xl border border-mint/40 bg-mint/[0.06] p-3">
          <p className="flex items-center gap-1.5 text-xs font-medium text-mint">
            <DatabaseZap className="size-3.5" /> {a.created ? "New answer added to the FAQ knowledge base" : "Already in the FAQ knowledge base"}
          </p>
          <p className="mt-1.5 text-sm font-medium">{a.faq.question}</p>
          <p className="mt-1 text-xs text-muted">
            {a.faq.category} · {a.created ? "embedded into the vector store; the next customer who asks gets this answer from RAG" : "nothing new was added"}
          </p>
          <Link href={`/faqs?open=${a.faq.id}`} className="mt-2 inline-block text-xs text-[#c9bcff] hover:underline">View in Help center</Link>
        </div>
      );
    case "confirm_action":
      return <ConfirmActionCard action={a.action} order={a.order} />;
    case "escalation_form":
      return <EscalationForm compact orderId={a.order_id} conversationId={conversationId} />;
    case "escalation_ticket":
      return <TicketConfirmation compact ticket={a.ticket} duplicate={a.duplicate} />;
    case "products":
      return (
        <div className="rounded-xl border border-line bg-white/[0.03] p-3" data-testid="products-card">
          {a.out_of_stock && (
            <p className="mb-2 flex items-center gap-1.5 text-xs text-amber">
              <PackageX className="size-3.5" /> {a.out_of_stock.name} ({a.out_of_stock.brand}) is out of stock · in stock from other brands:
            </p>
          )}
          <ul className="space-y-2">
            {a.products.map((p) => <li key={p.product_id}><ProductCard product={p} compact /></li>)}
          </ul>
        </div>
      );
  }
}

const VERB: Record<PendingAction["action"], string> = { cancel_order: "cancel", delete_order: "delete" };

/** Cancel/delete asked for in chat: nothing changes until the customer presses Confirm. */
function ConfirmActionCard({ action, order }: { action: PendingAction; order: Order }) {
  const [busy, setBusy] = useState<"confirm" | "decline" | null>(null);
  const [result, setResult] = useState<ActionResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const verb = VERB[action.action];
  const decide = async (confirm: boolean) => {
    setBusy(confirm ? "confirm" : "decline");
    setError(null);
    try {
      setResult(await (confirm ? api.confirmAction(action.action_id) : api.declineAction(action.action_id)));
      window.dispatchEvent(new CustomEvent("nova:orders-changed"));
    } catch (e) {
      setError(e instanceof ApiError && e.status !== 0 ? e.message : "Couldn't reach the store. Please try again.");
    } finally {
      setBusy(null);
    }
  };
  const done = result?.action.status === "confirmed";
  return (
    <div className={`rounded-xl border p-3 ${done ? "border-mint/40 bg-mint/[0.06]" : "border-amber/30 bg-amber/[0.06]"}`} data-testid="confirm-action">
      <p className={`flex items-center gap-1.5 text-xs font-medium ${done ? "text-mint" : "text-amber"}`}>
        {done ? <CheckCircle2 className="size-3.5" /> : <ShieldQuestion className="size-3.5" />}
        {result ? (done ? (verb === "cancel" ? "Cancelled" : "Deleted") : "Kept as it is") : `Confirm: ${verb} this order?`}
      </p>
      <div className="mt-2 flex items-center gap-3">
        <span className="grid size-10 place-items-center rounded-lg bg-white/10 text-xl">{order.product_image}</span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">Order #{order.order_id}</p>
          <p className="truncate text-xs text-muted">{order.product_name} · {money(order.total)}</p>
        </div>
        <StatusPill status={result?.order?.status ?? order.status} />
      </div>
      {result ? (
        <p className="mt-2 text-sm text-[#d8d6f5]" role="status">{result.message}</p>
      ) : (
        <>
          <p className="mt-2 text-xs text-muted">
            {action.action === "cancel_order"
              ? "The order stops and a paid order is refunded to the original payment method."
              : "The order is removed from your order history. This doesn't stop or refund an open order."}
          </p>
          <div className="mt-3 grid grid-cols-2 gap-2">
            <button onClick={() => decide(true)} disabled={busy !== null}
              className="flex items-center justify-center gap-1.5 rounded-lg bg-[#e5484d]/90 py-2 text-sm font-medium text-white hover:bg-[#e5484d] disabled:opacity-50">
              {busy === "confirm" && <Loader2 className="size-3.5 animate-spin" />} Confirm {verb}
            </button>
            <button onClick={() => decide(false)} disabled={busy !== null}
              className="flex items-center justify-center gap-1.5 rounded-lg border border-line py-2 text-sm hover:bg-white/5 disabled:opacity-50">
              {busy === "decline" && <Loader2 className="size-3.5 animate-spin" />} Keep my order
            </button>
          </div>
        </>
      )}
      {error && <p className="mt-2 text-xs text-amber" role="alert">{error}</p>}
    </div>
  );
}

/** The cart under a reply. Each item has a remove button, so the customer can take it out with one click
 *  (same DELETE /api/cart/items/{id} as the Cart page; the header badge and Cart page update too). */
function CartCard({ cart: initial }: { cart: Cart }) {
  const { setCart } = useCart();
  const [cart, setLocal] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [removed, setRemoved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const remove = async (item_id: string, name: string) => {
    setBusy(item_id);
    setError(null);
    try {
      const next = await api.removeCartItem(item_id);
      setLocal(next); setCart(next); setRemoved(name);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) { // already gone (removed on another page): show the cart as it is
        const next = await api.getCart().catch(() => null);
        if (next) { setLocal(next); setCart(next); }
      } else setError(e instanceof ApiError && e.status !== 0 ? e.message : "Couldn't reach the store. Please try again.");
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="rounded-xl border border-line bg-white/[0.03] p-3" data-testid="cart-card">
      {cart.items.length === 0 ? (
        <p className="text-sm text-muted">Your cart is empty.</p>
      ) : (
        <ul className="space-y-2">
          {cart.items.map((i) => (
            <li key={i.item_id} className="flex items-center gap-2 text-sm">
              <span className="text-lg">{i.image}</span>
              <span className="flex-1 truncate">{i.name} <span className="text-muted">× {i.quantity}</span></span>
              <span>{money(i.price * i.quantity)}</span>
              <button onClick={() => remove(i.item_id, i.name)} disabled={busy !== null}
                aria-label={`Remove ${i.name}`} title="Remove from cart"
                className="grid size-7 place-items-center rounded-lg text-muted transition hover:bg-[#e5484d]/15 hover:text-[#ff8a8d] disabled:opacity-40">
                {busy === i.item_id ? <Loader2 className="size-3.5 animate-spin" /> : <Trash2 className="size-3.5" />}
              </button>
            </li>
          ))}
        </ul>
      )}
      {removed && <p className="mt-2 text-xs text-mint" role="status">Removed {removed} from your cart.</p>}
      {error && <p className="mt-2 text-xs text-amber" role="alert">{error}</p>}
      <div className="mt-3 flex items-center justify-between border-t border-line pt-2 text-sm">
        <span className="text-muted">Subtotal</span><span className="font-semibold">{money(cart.subtotal)}</span>
      </div>
      <Link href="/cart" className="mt-2 block text-center text-sm text-violet hover:underline">Open cart</Link>
    </div>
  );
}
