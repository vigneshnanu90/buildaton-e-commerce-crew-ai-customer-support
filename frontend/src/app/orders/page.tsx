"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { MessageCircle, RotateCcw, Search, Truck } from "lucide-react";
import { Card, PaymentPill, SectionTitle, Skeleton, StatusPill } from "@/components/ui";
import { OrderTimeline } from "@/components/order-timeline";
import { useChat } from "@/components/providers";
import { api } from "@/lib/api";
import { dayOnly, etaDay, money } from "@/lib/format";
import type { Order } from "@/lib/types";

function OrdersView() {
  const params = useSearchParams();
  const router = useRouter();
  const { send, setDrawerOpen } = useChat();
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [query, setQuery] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);
  const selectedId = params.get("id");

  useEffect(() => {
    const load = () => api.listOrders().then(setOrders).catch(() => setOrders([]));
    load();
    window.addEventListener("nova:orders-changed", load); // a cancel/delete confirmed in the chat
    return () => window.removeEventListener("nova:orders-changed", load);
  }, []);
  const selected = orders?.find((o) => o.order_id === selectedId) ?? orders?.[0] ?? null;

  const lookup = async (e: React.FormEvent) => {
    e.preventDefault();
    setLookupError(null);
    try {
      const o = await api.getOrder(query.trim().replace(/^#/, ""));
      router.replace(`/orders?id=${o.order_id}`);
    } catch {
      setLookupError("We couldn't find that order. IDs look like NV558721.");
    }
  };

  const ask = (prompt: string) => { setDrawerOpen(true); send(prompt); };

  return (
    <>
      <SectionTitle eyebrow="Orders" title="Your orders" sub="Track deliveries, make changes before shipping, or start a return." />
      <div className="grid gap-5 lg:grid-cols-[360px_1fr]">
        <div className="space-y-4">
          <form onSubmit={lookup} className="glass flex items-center gap-2 rounded-2xl p-2">
            <Search className="ml-2 size-4 text-muted" />
            <label htmlFor="order-lookup" className="sr-only">Find order by ID</label>
            <input id="order-lookup" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find by order ID, e.g. NV558721" className="flex-1 bg-transparent py-2 text-sm placeholder:text-muted/70 focus:outline-none" />
            <button className="rounded-xl bg-white/10 px-3 py-2 text-sm hover:bg-white/15">Find</button>
          </form>
          {lookupError && <p role="alert" className="text-sm text-red-300">{lookupError}</p>}
          <ul className="space-y-2">
            {!orders ? [0, 1, 2].map((i) => <Skeleton key={i} className="h-20" />) : orders.map((o) => (
              <li key={o.order_id}>
                <button onClick={() => router.replace(`/orders?id=${o.order_id}`)} aria-current={selected?.order_id === o.order_id}
                  className={`glass flex w-full items-center gap-3 rounded-2xl p-3 text-left transition ${selected?.order_id === o.order_id ? "border-violet/60 bg-violet/10" : "hover:bg-white/[0.06]"}`}>
                  <span className="grid size-12 place-items-center rounded-xl bg-white/10 text-2xl">{o.product_image}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium">#{o.order_id}</span>
                    <span className="block truncate text-xs text-muted">{o.product_name} · {dayOnly(o.ordered_at)}</span>
                  </span>
                  <StatusPill status={o.status} />
                </button>
              </li>
            ))}
          </ul>
        </div>

        {!selected ? <Skeleton className="h-96" /> : (
          <Card className="p-5 sm:p-6">
            <div className="flex flex-wrap items-start gap-4">
              <span className="grid size-20 place-items-center rounded-2xl bg-white/10 text-5xl">{selected.product_image}</span>
              <div className="flex-1">
                <h2 className="text-xl font-semibold">Order #{selected.order_id}</h2>
                <p className="text-muted">{selected.product_name} × {selected.quantity}</p>
                <p className="mt-1 text-sm text-muted">Ordered {dayOnly(selected.ordered_at)} · Total {money(selected.total, selected.currency)}</p>
                {selected.product_description && <p className="mt-2 max-w-xl text-sm text-[#d8d6f5]">{selected.product_description}</p>}
              </div>
              {selected.status !== "delivered" && selected.eta && (
                <div className="rounded-xl border border-mint/30 bg-mint/10 px-4 py-2.5 text-sm">
                  <p className="flex items-center gap-2 font-medium text-mint"><Truck className="size-4" /> Arriving {etaDay(selected.eta)}</p>
                  <p className="text-xs text-muted">Estimated delivery day</p>
                </div>
              )}
            </div>
            <dl className="mt-5 grid gap-3 text-sm sm:grid-cols-3">
              <div className="rounded-xl border border-line bg-white/[0.03] p-3">
                <dt className="text-xs text-muted">Payment</dt>
                <dd className="mt-1 flex flex-wrap items-center gap-2">{selected.payment_method ?? "—"}{selected.payment_status && <PaymentPill status={selected.payment_status} />}</dd>
              </div>
              <div className="rounded-xl border border-line bg-white/[0.03] p-3">
                <dt className="text-xs text-muted">Tracking</dt>
                <dd className="mt-1">{selected.tracking_number ? <>{selected.carrier} · <span className="font-mono text-xs">{selected.tracking_number}</span></> : <span className="text-muted">Added when it ships</span>}</dd>
              </div>
              <div className="rounded-xl border border-line bg-white/[0.03] p-3">
                <dt className="text-xs text-muted">Ship to</dt>
                <dd className="mt-1">{selected.shipping_address ?? "—"}</dd>
              </div>
            </dl>
            <div className="my-8 overflow-x-auto"><div className="min-w-[480px]"><OrderTimeline order={selected} horizontal /></div></div>
            <div className="grid gap-2 sm:grid-cols-3">
              <button onClick={() => ask(`Where is order ${selected.order_id}?`)} className="btn-primary flex items-center justify-center gap-2 rounded-xl py-2.5 text-sm font-medium"><MessageCircle className="size-4" /> Ask Nova about this</button>
              <button onClick={() => ask(`Can I change or cancel order ${selected.order_id}?`)} disabled={["shipped", "out_for_delivery", "delivered"].includes(selected.status)} title={["shipped", "out_for_delivery", "delivered"].includes(selected.status) ? "Already shipped" : undefined} className="rounded-xl border border-line py-2.5 text-sm hover:bg-white/5 disabled:opacity-40">Change or cancel</button>
              <button onClick={() => ask(`How do I return order ${selected.order_id}?`)} className="flex items-center justify-center gap-2 rounded-xl border border-line py-2.5 text-sm hover:bg-white/5"><RotateCcw className="size-4" /> Return or exchange</button>
            </div>
          </Card>
        )}
      </div>
    </>
  );
}

export default function OrdersPage() {
  return <Suspense fallback={<Skeleton className="h-96" />}><OrdersView /></Suspense>;
}
