# Frontend performance

Run: **2026-12-09** · production build (`next build` + `next start`) · script: [frontend_perf.cjs](frontend_perf.cjs)

Question from review: does the three.js hero on the home page slow down the chat? Measured in two settings.

## No usable GPU (worst case)

Headless Chromium draws WebGL in software (SwiftShader), like a virtual machine, a remote desktop or a
blocked graphics driver. CPU slowed 4×, 10 Mbit/s network, median of 3 loads.

| Page | First paint | Main thread blocked | JavaScript | three.js downloaded | Open the chat and type |
|---|---|---|---|---|---|
| Home, **before** the fix | 0.9 s | 11.7 s | 1,148 KB | yes (568 KB) | **9.5 s** |
| Home, after the fix | 1.0 s | 1.9 s | 581 KB | no | **2.4 s** |
| Home, reduced motion | 0.9 s | 1.3 s | 581 KB | no | 1.7 s |
| Contact (`/support`) | 0.7 s | 1.8 s | 581 KB | no | 2.2 s |
| Orders | 0.5 s | 0.9 s | 581 KB | no | 1.4 s |

The fix (`frontend/src/lib/webgl.ts`, `components/home/nova-hero.tsx`, `components/three/nova-scene.ts`):
- the scene starts only once the browser is idle after first paint (`requestIdleCallback`, at most 2 s);
- with software WebGL the page shows the static gradient and three.js is never downloaded;
- if frames stay slow even at the lowest resolution, the scene stops and the gradient takes its place
  (pauses of a covered or background window don't count as slow);
- as before: reduced motion → gradient; the scene pauses when scrolled out of view and caps at 60 fps.

Numbers on this machine vary by about ±0.5 s between runs (it was also running other work).

## With a GPU

The developer laptop's integrated GPU (AMD Radeon, Direct3D 11), no slowdown, in the app's browser pane:
the scene runs at **60 fps** with **34 ms** of long tasks over 3 s, so typing in the chat is unaffected.
(Measured before the fallback was added; the drawing code itself did not change.)
