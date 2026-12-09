"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { MessageCircle, MousePointerClick, Package, RotateCcw, ShoppingCart, Truck } from "lucide-react";
import { useChat } from "@/components/providers";
import { FIRST_NAME } from "@/lib/customer";
import type { HeroScene } from "@/components/three/nova-scene";
import { softwareWebGL } from "@/lib/webgl";

const QUICK_ACTIONS = [
  { label: "Track an order", prompt: "Where is my order?", icon: Truck },
  { label: "Modify or cancel", prompt: "Can I change or cancel my order?", icon: Package },
  { label: "Returns & refunds", prompt: "How do I return an item?", icon: RotateCcw },
  { label: "Cart help", prompt: "Show my cart", icon: ShoppingCart },
];

const d = (s: string) => ({ "--d": s }) as React.CSSProperties;

const REDUCED_MOTION = "(prefers-reduced-motion: reduce)";
const subscribeReducedMotion = (onChange: () => void) => {
  const mq = window.matchMedia(REDUCED_MOTION);
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
};
/** The visitor's "reduce motion" setting (false while server rendering). */
const useReducedMotion = () =>
  useSyncExternalStore(subscribeReducedMotion, () => window.matchMedia(REDUCED_MOTION).matches, () => false);

/** Full-bleed hero over the three.js parcel scene. Quick actions open the docked chat and send the question. */
export function NovaHero({ stats }: { stats: { k: string; v: string }[] }) {
  const { send, pending, setDrawerOpen } = useChat();
  const ask = (prompt: string) => { setDrawerOpen(true); send(prompt); };
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const reducedMotion = useReducedMotion();
  const [sceneFailed, setSceneFailed] = useState(false);
  const webgl = !reducedMotion && !sceneFailed; // otherwise a static gradient

  useEffect(() => {
    if (reducedMotion) return;
    let scene: HeroScene | null = null;
    let cancelled = false;
    // three.js is loaded on the client only, once the browser is idle after first paint, so opening the
    // chat and typing never wait for it. No usable GPU, or frames still slow at the lowest resolution:
    // the static gradient instead (the scene would otherwise block the page for seconds).
    const start = () => {
      if (softwareWebGL()) { setSceneFailed(true); return; } // checked before downloading three.js
      import("@/components/three/nova-scene")
        .then(({ mountHeroScene }) => {
          if (cancelled || !canvasRef.current) return;
          scene = mountHeroScene(canvasRef.current, () => { scene?.dispose(); scene = null; setSceneFailed(true); });
        })
        .catch(() => setSceneFailed(true));
    };
    const idle = window.requestIdleCallback ? window.requestIdleCallback(start, { timeout: 2000 }) : window.setTimeout(start, 300);
    const onScroll = () => {
      const el = sectionRef.current;
      if (el && scene) scene.setScroll(Math.min(1, Math.max(0, -el.getBoundingClientRect().top / el.offsetHeight)));
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      cancelled = true;
      if (window.cancelIdleCallback) window.cancelIdleCallback(idle); else window.clearTimeout(idle);
      window.removeEventListener("scroll", onScroll);
      scene?.dispose();
    };
  }, [reducedMotion]);

  return (
    <section ref={sectionRef} id="assistant" className="full-bleed relative -mt-6 overflow-hidden">
      {webgl ? (
        <canvas ref={canvasRef} className="absolute inset-0 h-full w-full" aria-hidden="true" />
      ) : (
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_75%_45%,rgba(124,92,255,.45),transparent_45%)]" aria-hidden="true" />
      )}
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_15%_45%,rgba(10,9,32,.92),rgba(10,9,32,.3)_55%,transparent_80%)]" />
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-32 bg-gradient-to-t from-ink to-transparent" />

      <div className="pointer-events-none relative z-10 mx-auto grid max-w-[1400px] grid-cols-1 items-center gap-10 px-4 pb-16 pt-10 sm:px-6 lg:min-h-[calc(100svh-4rem)] lg:pb-20">
        <div className="pointer-events-auto max-w-3xl">
          <p className="fade-up mb-6 inline-flex w-fit items-center gap-2 rounded-full glass px-3 py-1.5 text-xs text-white/80" style={d(".1s")}>
            <span className="relative flex size-2"><span className="absolute inline-flex size-full animate-ping rounded-full bg-mint opacity-70" /><span className="relative inline-flex size-2 rounded-full bg-mint" /></span>
            Hi {FIRST_NAME}, Nova is online and replies in seconds
          </p>

          <h1 className="font-display text-[clamp(2.2rem,4.4vw,4.2rem)] font-bold leading-[1.04] tracking-tight">
            <span className="block overflow-hidden pb-[0.08em]"><span className="line-up" style={d(".25s")}>Your AI support assistant</span></span>{" "}
            <span className="block overflow-hidden pb-[0.08em]"><span className="line-up text-grad" style={d(".4s")}>for a smoother shopping experience.</span></span>
          </h1>

          <p className="fade-up mt-5 max-w-xl text-base text-white/65 md:text-lg" style={d(".7s")}>
            Track a parcel, fix your cart, sort a return or reach a real person. Tap a quick action or open the chat, then watch your request travel through our agents.
          </p>

          <div className="fade-up mt-8" style={d(".9s")}>
            <p className="eyebrow">Quick actions</p>
            <ul className="mt-3 grid max-w-xl grid-cols-2 gap-2">
              {QUICK_ACTIONS.map(({ label, prompt, icon: Icon }) => (
                <li key={label}>
                  <button disabled={pending} onClick={() => ask(prompt)}
                    className="group flex w-full items-center gap-3 rounded-2xl border border-white/10 bg-[rgb(18_15_46/0.75)] px-4 py-3 text-left text-sm text-white/80 transition hover:-translate-y-0.5 hover:border-lilac/50 hover:text-white disabled:opacity-50">
                    <span className="grid size-8 shrink-0 place-items-center rounded-xl bg-violet/20 text-lilac transition group-hover:bg-violet group-hover:text-white"><Icon className="size-4" /></span>
                    {label}
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <button onClick={() => setDrawerOpen(true)} className="fade-up btn-primary mt-6 inline-flex items-center gap-2 rounded-full px-5 py-3 text-sm font-medium" style={d("1s")}>
            <MessageCircle className="size-4" /> Chat with Nova
          </button>

          <dl className="fade-up mt-10 grid max-w-xl grid-cols-2 gap-6 sm:grid-cols-4" style={d("1.1s")}>
            {stats.map((s) => (
              <div key={s.v}>
                <dt className="font-display text-2xl font-bold">{s.k}</dt>
                <dd className="text-xs text-white/50">{s.v}</dd>
              </div>
            ))}
          </dl>
        </div>

      </div>

      {webgl && (
        <p className="pointer-events-none absolute bottom-8 right-8 z-10 hidden items-center gap-2 text-xs text-white/45 md:flex">
          <MousePointerClick className="size-4" /> Click the parcel
        </p>
      )}
    </section>
  );
}
