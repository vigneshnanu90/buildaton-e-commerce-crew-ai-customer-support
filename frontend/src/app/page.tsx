"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { CircleHelp, Headset, Package, ShoppingCart } from "lucide-react";
import { useCart, useChat } from "@/components/providers";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import type { Order } from "@/lib/types";
import { NovaHero } from "@/components/home/nova-hero";
import { LiveAgentFlow } from "@/components/home/live-agent-flow";
import { ParcelTracker, scrollTrackerToOrder } from "@/components/home/parcel-tracker";
import { TRACK_ORDER_EVENT } from "@/components/chat/attachments";
import { CartShowcase } from "@/components/home/cart-showcase";
import { HelpSearch } from "@/components/home/help-search";
import { MarqueeFooter } from "@/components/home/marquee-footer";

const QUICK_SUPPORT = [
  { href: "/orders", title: "Orders", sub: "Track, change, or return orders", icon: Package },
  { href: "/cart", title: "Cart", sub: "Review items and checkout", icon: ShoppingCart },
  { href: "/faqs", title: "FAQs", sub: "Answers from our help docs", icon: CircleHelp },
  { href: "/support", title: "Contact support", sub: "Email a person on our team", icon: Headset },
];

/** An order that is still on its way (delivered / cancelled ones have nothing to follow). */
const isMoving = (o: Order) => o.status !== "delivered" && o.status !== "cancelled";

export default function AssistantHome() {
  const { messages, pending } = useChat();
  const { count } = useCart();
  const [orders, setOrders] = useState<Order[] | null>(null);

  useEffect(() => {
    // Failures (backend down) are reported by the offline banner in the app shell.
    api.listOrders().then(setOrders).catch(() => {});
  }, []);

  // The order the tracker follows: the latest reply about exactly one order, or the order picked with
  // "View on tracker", whichever came last.
  const [loadedCount] = useState(messages.length); // replies already on screen at load don't count
  const replyFocus = (() => {
    for (let i = messages.length - 1; i >= loadedCount; i--) {
      const m = messages[i];
      if (m.role !== "assistant") continue;
      const cards = m.attachments?.filter((a) => a.type === "order") ?? [];
      if (cards.length === 1 && cards[0].type === "order" && cards[0].order.timeline.length > 1) return { order: cards[0].order, at: i };
    }
    return null;
  })();
  const [picked, setPicked] = useState<{ order: Order; at: number } | null>(null);
  const focus = picked && (!replyFocus || picked.at > replyFocus.at) ? picked.order : replyFocus?.order ?? null;

  const tracked = focus ?? orders?.find(isMoving) ?? orders?.[0] ?? null;

  // A question goes out → bring the Live Route into view so the user watches it travel through the agents.
  // One scroll only, and only when the diagram isn't already fully on screen.
  const wasPending = useRef(pending);
  useEffect(() => {
    if (pending && !wasPending.current) {
      const map = document.getElementById("agents-map");
      const r = map?.getBoundingClientRect();
      if (map && r && (r.top < 64 || r.bottom > window.innerHeight)) {
        const smooth = document.visibilityState === "visible" && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        map.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "center" });
      }
    }
    wasPending.current = pending;
  }, [pending]);

  // "View on tracker" on an order card in the chat: show that order on the road and glide there (user-initiated).
  const latest = useRef(messages.length);
  useEffect(() => { latest.current = messages.length; });
  useEffect(() => {
    const onTrack = (e: Event) => {
      const order = (e as CustomEvent<Order>).detail;
      setPicked({ order, at: latest.current });
      requestAnimationFrame(() => requestAnimationFrame(() => scrollTrackerToOrder(order))); // after the tracker re-renders
    };
    window.addEventListener(TRACK_ORDER_EVENT, onTrack);
    return () => window.removeEventListener(TRACK_ORDER_EVENT, onTrack);
  }, []);

  return (
    <div>
      <NovaHero stats={[
        { k: orders == null ? "–" : String(orders.length), v: "orders on file" },
        { k: String(count), v: "items in your cart" },
        { k: "3", v: "AI specialists" },
        { k: "24/7", v: "always on" },
      ]} />

      <LiveAgentFlow />
      {tracked && tracked.timeline.length > 1 && <ParcelTracker order={tracked} highlight={!!focus} />}
      <CartShowcase />
      <HelpSearch />

      <Card className="grid gap-2 p-4 sm:grid-cols-2 lg:grid-cols-[220px_repeat(4,1fr)] lg:items-center">
        <div className="px-2 sm:col-span-2 lg:col-span-1">
          <h2 className="text-lg font-semibold">Quick support</h2>
          <p className="text-sm text-muted">Jump to what you need.</p>
        </div>
        {QUICK_SUPPORT.map(({ href, title, sub, icon: Icon }) => (
          <Link key={href} href={href} className="group flex items-center gap-3 rounded-xl p-3 hover:bg-white/[0.05] lg:flex-col lg:text-center">
            <Icon className="size-6 text-[#c9bcff] transition group-hover:scale-110" />
            <span><span className="block font-medium">{title}</span><span className="block text-xs text-muted">{sub}</span></span>
          </Link>
        ))}
      </Card>
      <MarqueeFooter />
    </div>
  );
}
