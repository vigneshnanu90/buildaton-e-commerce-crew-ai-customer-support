"use client";

import { Minus, Plus, ShoppingBag, Trash2 } from "lucide-react";
import { useState } from "react";
import { Card, SectionTitle, Skeleton } from "@/components/ui";
import { CatalogBrowser } from "@/components/products";
import { useCart } from "@/components/providers";
import { api } from "@/lib/api";
import { CATALOG } from "@/lib/mock-data";
import { money } from "@/lib/format";

/** Standard shipping is free from this subtotal (the shipping FAQ says the same). */
const FREE_SHIPPING_FROM = 2500;

export default function CartPage() {
  const { cart, setCart } = useCart();
  const [busy, setBusy] = useState<string | null>(null);
  const run = async (key: string, fn: () => ReturnType<typeof api.getCart>) => {
    setBusy(key);
    try { setCart(await fn()); } finally { setBusy(null); }
  };

  const shipping = cart && cart.subtotal >= FREE_SHIPPING_FROM ? 0 : 99;

  return (
    <>
      <SectionTitle eyebrow="Cart" title="Your cart" sub="Changes here and items the assistant adds for you stay in sync." />
      <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
        <div className="space-y-5">
          <Card className="p-2">
            {!cart ? <Skeleton className="m-2 h-40" /> : cart.items.length === 0 ? (
              <div className="grid place-items-center gap-2 py-14 text-center text-muted">
                <ShoppingBag className="size-10" /> Your cart is empty.
              </div>
            ) : (
              <ul className="divide-y divide-line">
                {cart.items.map((i) => (
                  <li key={i.item_id} className="flex flex-wrap items-center gap-4 p-3">
                    <span className="grid size-14 place-items-center rounded-xl bg-white/10 text-3xl">{i.image}</span>
                    <div className="min-w-0 flex-1">
                      <p className="font-medium">{i.name}</p>
                      <p className="text-sm text-muted">{money(i.price)} each</p>
                    </div>
                    <div className="flex items-center rounded-xl border border-line">
                      <button aria-label={`Decrease ${i.name}`} disabled={!!busy} onClick={() => run(i.item_id, () => api.updateCartItem(i.item_id, i.quantity - 1))} className="p-2 hover:bg-white/5 disabled:opacity-40"><Minus className="size-4" /></button>
                      <span className="w-8 text-center text-sm" aria-live="polite">{i.quantity}</span>
                      <button aria-label={`Increase ${i.name}`} disabled={!!busy} onClick={() => run(i.item_id, () => api.updateCartItem(i.item_id, i.quantity + 1))} className="p-2 hover:bg-white/5 disabled:opacity-40"><Plus className="size-4" /></button>
                    </div>
                    <p className="w-20 text-right font-medium">{money(i.price * i.quantity)}</p>
                    <button aria-label={`Remove ${i.name}`} disabled={!!busy} onClick={() => run(i.item_id, () => api.removeCartItem(i.item_id))} className="rounded-lg p-2 text-muted hover:bg-white/5 hover:text-red-300"><Trash2 className="size-4" /></button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <div>
            <h2 className="mb-3 font-semibold">Goes well with your recent orders</h2>
            <div className="grid gap-3 sm:grid-cols-3">
              {CATALOG.map((p) => (
                <Card key={p.product_id} className="flex flex-col p-4">
                  <span className="text-4xl">{p.image}</span>
                  <p className="mt-3 font-medium">{p.name}</p>
                  <p className="text-sm text-muted">{money(p.price)}</p>
                  <button disabled={!!busy} onClick={() => run(p.product_id, () => api.addToCart(p.product_id))} className="mt-3 rounded-xl border border-line py-2 text-sm hover:border-violet/50 hover:bg-violet/10 disabled:opacity-50">
                    {busy === p.product_id ? "Adding…" : "Add to cart"}
                  </button>
                </Card>
              ))}
            </div>
          </div>

          <CatalogBrowser />
        </div>

        <Card className="h-fit p-5 lg:sticky lg:top-24">
          <h2 className="font-semibold">Summary</h2>
          {!cart ? <Skeleton className="mt-4 h-24" /> : (
            <dl className="mt-4 space-y-2 text-sm">
              <div className="flex justify-between"><dt className="text-muted">Subtotal</dt><dd>{money(cart.subtotal)}</dd></div>
              <div className="flex justify-between"><dt className="text-muted">Shipping</dt><dd>{shipping === 0 ? "Free" : money(shipping)}</dd></div>
              <div className="flex justify-between border-t border-line pt-3 text-base font-semibold"><dt>Total</dt><dd>{money(cart.subtotal + (cart.items.length ? shipping : 0))}</dd></div>
            </dl>
          )}
          {cart && cart.subtotal < FREE_SHIPPING_FROM && cart.items.length > 0 && <p className="mt-3 text-xs text-amber">Add {money(FREE_SHIPPING_FROM - cart.subtotal)} more for free shipping.</p>}
          <button disabled title="Checkout is outside this assignment's scope" className="btn-primary mt-5 w-full rounded-xl py-3 text-sm font-medium disabled:opacity-50">Checkout</button>
          <p className="mt-2 text-center text-xs text-muted">Checkout isn&apos;t part of the support demo.</p>
        </Card>
      </div>
    </>
  );
}
