// Frontend performance check: how fast the chat is usable on each page, with the CPU slowed 4x and a
// 10 Mbit/s network, in headless Chromium (which draws WebGL in software: the no-GPU worst case).
//   cd frontend && npm run build && npx next start -p 3123      (in another terminal)
//   cd e2e && node ../ops/frontend_perf.cjs
// Prints per page (median of 3 loads): first paint, main-thread time blocked by long tasks, JavaScript
// downloaded, whether three.js was downloaded, and how long opening the chat and typing a message took.
const { chromium } = require(process.argv[2] || require.resolve("playwright", { paths: [process.cwd()] }));
const BASE = "http://localhost:3123";
async function measure(browser, path, reduced) {
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 768 }, reducedMotion: reduced ? "reduce" : "no-preference" });
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions", { offline: false, latency: 40, downloadThroughput: 10 * 1024 * 1024 / 8, uploadThroughput: 5 * 1024 * 1024 / 8 });
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });  // a mid-range phone/laptop
  let js = 0, threeAt = null, threeBytes = 0; const t0 = Date.now();
  page.on("response", async r => {
    if (r.request().resourceType() !== "script") return;
    try { const b = (await r.body()).length; js += b;
      const txt = b > 200000 ? (await r.text()).slice(0, 400000) : "";
      if (/WebGLRenderer|THREE\./.test(txt)) { threeAt = Date.now() - t0; threeBytes += b; } } catch {}
  });
  await page.addInitScript(() => {
    window.__lt = 0; window.__lcp = 0;
    new PerformanceObserver(l => l.getEntries().forEach(e => { if (e.duration > 50) window.__lt += e.duration - 50; })).observe({ type: "longtask", buffered: true });
    new PerformanceObserver(l => l.getEntries().forEach(e => { window.__lcp = e.startTime; })).observe({ type: "largest-contentful-paint", buffered: true });
  });
  await page.goto(BASE + path, { waitUntil: "load" });
  const fcp = await page.evaluate(() => performance.getEntriesByName("first-contentful-paint")[0]?.startTime ?? null);
  // the customer opens the chat and types right away, while the 3D scene may still be loading
  const s = Date.now();
  await page.locator(".chat-launcher").first().click();
  const box = page.getByPlaceholder(/Type a message/);
  await box.waitFor();
  await box.fill("Where is order NV558721?");
  const chatReady = Date.now() - s;
  await page.waitForTimeout(4000);
  const r = await page.evaluate(() => ({ lcp: window.__lcp, blocked: window.__lt }));
  await ctx.close();
  return { path, reduced, fcp_ms: Math.round(fcp), lcp_ms: Math.round(r.lcp), blocked_ms: Math.round(r.blocked), js_kb: Math.round(js / 1024),
           three_kb: Math.round(threeBytes / 1024), three_loaded_ms: threeAt, open_chat_and_type_ms: chatReady };
}
(async () => {
  const browser = await chromium.launch();
  const out = [];
  for (const [p, red] of [["/", false], ["/", true], ["/support", false], ["/orders", false]]) {
    const runs = []; for (let i = 0; i < 3; i++) runs.push(await measure(browser, p, red));
    const med = k => runs.map(x => x[k]).filter(v => v != null).sort((a, b) => a - b)[1] ?? runs[0][k];
    out.push({ ...runs[0], ...Object.fromEntries(["fcp_ms","lcp_ms","blocked_ms","js_kb","three_kb","three_loaded_ms","open_chat_and_type_ms"].map(k => [k, med(k)])) });
  }
  console.log(JSON.stringify(out, null, 1));
  await browser.close();
})();
