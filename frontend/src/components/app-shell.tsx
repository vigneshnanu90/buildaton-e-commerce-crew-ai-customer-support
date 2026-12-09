"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bot, CloudOff, CircleHelp, Headset, Home, MessageCircle, Package, ShoppingCart, Sparkles, X } from "lucide-react";
import { useCart, useChat } from "./providers";
import { CUSTOMER } from "@/lib/customer";
import { ChatPanel } from "./chat/chat-panel";
import { MiniRoute } from "./chat/mini-route";
import { USE_MOCK } from "@/lib/api";
import { API_STATUS_EVENT } from "@/lib/api/http";

export const NAV = [
  { href: "/", label: "Assistant", icon: Home },
  { href: "/orders", label: "Orders", icon: Package },
  { href: "/cart", label: "Cart", icon: ShoppingCart },
  { href: "/faqs", label: "FAQs", icon: CircleHelp },
  { href: "/support", label: "Contact support", icon: Headset },
] as const;

export function isActive(path: string, href: string) {
  const p = path.replace(/\/$/, "") || "/";
  return href === "/" ? p === "/" : p.startsWith(href);
}

// Shown when a request to the FastAPI backend fails at the network level (backend not started).
function ApiOfflineBanner() {
  const [offline, setOffline] = useState<string | null>(null);
  useEffect(() => {
    const on = (e: Event) => {
      const { online, base } = (e as CustomEvent<{ online: boolean; base: string }>).detail;
      setOffline(online ? null : base);
    };
    window.addEventListener(API_STATUS_EVENT, on);
    return () => window.removeEventListener(API_STATUS_EVENT, on);
  }, []);
  if (!offline) return null;
  return (
    <div role="alert" className="border-b border-amber/30 bg-amber/10">
      <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-3 px-4 py-2.5 text-sm text-amber sm:px-6">
        <CloudOff className="size-4 shrink-0" />
        <span className="flex-1">
          Can&apos;t reach the support API at <code className="font-mono">{offline}</code>. Start the backend
          (<code className="font-mono">uvicorn app.main:app --port 8000</code> in <code className="font-mono">backend/</code>), then retry.
        </span>
        <button onClick={() => window.location.reload()} className="rounded-full border border-amber/40 px-3 py-1 text-xs font-medium hover:bg-amber/10">
          Retry
        </button>
      </div>
    </div>
  );
}

/** The demo customer (there is no login). */
function AccountBadge() {
  return (
    <div className="flex items-center gap-2 rounded-full py-1 pl-1 pr-3" title={`${CUSTOMER.email} · ${CUSTOMER.city}`}>
      <span className="grid size-8 place-items-center rounded-full bg-white/10 text-base" aria-hidden="true">{CUSTOMER.avatar}</span>
      <span className="hidden text-sm sm:inline" data-testid="current-user">{CUSTOMER.name}</span>
    </div>
  );
}

/** True on screens wide enough to show the chat docked beside the page (Tailwind's lg). */
function useIsDesktop() {
  const [desktop, setDesktop] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const on = () => setDesktop(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return desktop;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const { count } = useCart();
  const { drawerOpen, setDrawerOpen, pending } = useChat();
  const desktop = useIsDesktop();
  const docked = drawerOpen && desktop;

  // On wide screens the chat docks to the right and the page narrows beside it (--dock), so both stay usable.
  useEffect(() => {
    document.documentElement.style.setProperty("--dock", docked ? "440px" : "0px");
  }, [docked]);

  return (
    <div className="flex min-h-screen flex-col pr-[var(--dock,0px)]">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-violet focus:px-3 focus:py-2">Skip to content</a>
      <header className="sticky top-0 z-30 border-b border-line bg-ink/90">
        <div className="mx-auto flex h-16 max-w-[1400px] items-center gap-6 px-4 sm:px-6">
          <Link href="/" className="flex items-center gap-2.5">
            <span className="grid size-9 place-items-center rounded-xl bg-gradient-to-br from-violet to-violet-deep shadow-lg shadow-violet/30">
              <Sparkles className="size-5" />
            </span>
            <span className="leading-tight">
              <span className="block font-semibold tracking-tight">NovaShop</span>
              <span className="block text-xs text-muted">Support Assistant</span>
            </span>
          </Link>

          <nav aria-label="Main" className="ml-4 hidden items-center gap-1 md:flex">
            {NAV.map(({ href, label }) => {
              const active = isActive(path, href);
              return (
                <Link key={href} href={href} aria-current={active ? "page" : undefined}
                  className={`relative rounded-full px-4 py-2 text-sm transition ${active ? "bg-violet-deep text-white shadow-md shadow-violet/30" : "text-[#d8d6f5] hover:bg-white/5"}`}>
                  {label}
                  {href === "/cart" && count > 0 && (
                    <span className="absolute -right-0.5 -top-0.5 grid size-5 place-items-center rounded-full bg-violet text-[10px] font-semibold">{count}</span>
                  )}
                </Link>
              );
            })}
          </nav>

          <div className="ml-auto flex items-center gap-3">
            {USE_MOCK && (
              <span title="Phase 1: no backend connected, data is simulated" className="hidden rounded-full border border-amber/30 bg-amber/10 px-2.5 py-1 text-[11px] font-medium text-amber sm:inline">
                Demo data
              </span>
            )}
            <AccountBadge />
          </div>
        </div>
      </header>
      <ApiOfflineBanner />

      <main id="main" className="mx-auto w-full max-w-[1400px] flex-1 px-4 pb-24 pt-6 sm:px-6 md:pb-10">{children}</main>

      {/* Mobile bottom nav */}
      <nav aria-label="Main mobile" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-ink/90 backdrop-blur-xl md:hidden">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = isActive(path, href);
          return (
            <Link key={href} href={href} className={`relative flex flex-col items-center gap-1 py-2.5 text-[11px] ${active ? "text-white" : "text-muted"}`}>
              <Icon className={`size-5 ${active ? "text-violet" : ""}`} />
              {label.split(" ")[0]}
              {href === "/cart" && count > 0 && <span className="absolute right-[28%] top-1.5 size-2 rounded-full bg-violet" />}
            </Link>
          );
        })}
      </nav>

      {/* Chat everywhere: a launcher in the corner; open, it docks on the right (desktop) or covers the screen (mobile) */}
      {!drawerOpen && (
        <button onClick={() => setDrawerOpen(true)} aria-label="Ask Nova"
          className="chat-launcher btn-primary fixed bottom-20 right-5 z-40 flex items-center gap-2 rounded-full py-3 pl-3 pr-5 text-sm font-medium md:bottom-6">
          <span className="relative grid size-8 place-items-center rounded-full bg-white/15">
            <MessageCircle className="size-5" />
            {pending && <span className="absolute -right-0.5 -top-0.5 size-2.5 animate-ping rounded-full bg-mint" />}
          </span>
          Ask Nova
        </button>
      )}
      {drawerOpen && (
        <>
          {!desktop && <div className="fixed inset-0 z-40 bg-black/50" onClick={() => setDrawerOpen(false)} aria-hidden="true" />}
          <div role="dialog" aria-label="Chat with Nova" aria-modal={!desktop}
            className="chat-dock fixed inset-y-0 right-0 z-50 flex w-full flex-col border-l border-line bg-[#0f0d29] p-3 shadow-[-30px_0_80px_-30px_rgba(0,0,0,.7)] lg:w-[440px]">
            <div className="mb-2 flex items-center justify-between px-1">
              <span className="flex items-center gap-2 text-sm text-muted"><Bot className="size-4" /> Nova · your support assistant</span>
              <button onClick={() => setDrawerOpen(false)} aria-label="Close chat" className="rounded-full p-2 hover:bg-white/10"><X className="size-5" /></button>
            </div>
            <MiniRoute />
            <ChatPanel className="min-h-0 flex-1" />
          </div>
        </>
      )}
    </div>
  );
}
