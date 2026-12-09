// Builds TEST_REPORT.md (repo root) from Playwright's JSON results (e2e/results/results.json).
// Every test is declared with tc(id, title, {type, req, expected}) so the case list, coverage
// matrix and results all come from the tests themselves.
import { execSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..", "..");
const results = JSON.parse(readFileSync(path.join(here, "..", "results", "results.json"), "utf8"));

const REQUIREMENTS = {
  "REQ-UI": "UI (Next.js): answers, orders, cart, FAQs, escalation",
  "REQ-API": "FastAPI: POST / PUT / GET / DELETE routes, validation and error codes",
  "REQ-MANAGE": "Managing Agent routes each message to the Order Agent or the Support Agent",
  "REQ-CART": "Order Agent · Cart queries (append): add appends a row to cart.xlsx, remove deletes it",
  "REQ-ORDERS": "Order Agent · Order queries (xlsx): answers from orders.xlsx; cancel / delete change it",
  "REQ-FAQ": "Support Agent · FAQ documents: answers from the FAQ knowledge base (RAG), learns new answers",
  "REQ-GMAIL": "Support Agent · Gmail escalation: hand-off to a human support ticket",
  "REQ-ATTACH": "Chat attachments: PNG/JPG/PDF ≤ 5 MB, type and size checks, emailed with the escalation",
  "REQ-CUSTOMER": "One demo customer (Vignesh, Chennai): every order, the cart and tickets are theirs, prices in rupees",
  "REQ-SAFETY": "Safety gate (valid & safe?): prompt injection, abuse and personal data refused and logged",
  "REQ-DEDUPE": "Duplicate escalations: a second ticket for the same issue within 24 hours is refused",
  "REQ-CATALOG": "200-product catalog with brands and stock; substitutes from other brands when out of stock",
};
const PROJECTS = {
  api: { title: "FastAPI (API automation)", note: "Playwright `request` against the real FastAPI on an isolated copy of the xlsx data. No LLM." },
  agents: { title: "CrewAI agents through the API (live OpenAI)", note: "Real messages to `POST /api/chat`; checks the route between agents, the tool used, the cards returned and the rows changed in the Excel files." },
  ui: { title: "UI (browser automation)", note: "Playwright drives the Next.js UI (production build) wired to the same FastAPI + agents." },
};

// ---- collect ------------------------------------------------------------------------------------
const cases = [];
const walk = (suite, file) => {
  for (const spec of suite.specs ?? []) {
    for (const t of spec.tests) {
      const m = spec.title.match(/^(\S+)\s+(.*)$/);
      const last = t.results.at(-1) ?? {};
      cases.push({
        id: m?.[1] ?? spec.title,
        title: m?.[2] ?? spec.title,
        file: file ?? suite.file,
        project: t.projectName,
        tags: spec.tags ?? [],
        expected: t.annotations?.find((a) => a.type === "expected")?.description ?? "",
        status: t.status, // expected | unexpected | flaky | skipped
        attempts: t.results.length,
        duration: t.results.reduce((s, r) => s + (r.duration ?? 0), 0),
        error: (last.error?.message ?? last.errors?.[0]?.message ?? "").replace(/\x1b\[[0-9;]*m/g, ""),
      });
    }
  }
  for (const s of suite.suites ?? []) walk(s, s.file ?? file);
};
for (const s of results.suites) walk(s, s.file);

const type = (c) => (c.tags.find((t) => ["positive", "negative", "edge"].includes(t)) ?? "-");
const reqs = (c) => c.tags.filter((t) => t.startsWith("REQ-"));
const RESULT = { expected: "✅ Pass", flaky: "⚠️ Pass on retry", unexpected: "❌ Fail", skipped: "⏭️ Skipped" };
const passed = (c) => c.status === "expected" || c.status === "flaky";
const secs = (ms) => `${(ms / 1000).toFixed(1)} s`;
const esc = (s) => String(s).replace(/\|/g, "\\|").replace(/\n/g, " ");

// ---- environment ----------------------------------------------------------------------------------
const sh = (cmd) => { try { return execSync(cmd, { cwd: root, stdio: ["ignore", "pipe", "ignore"] }).toString().trim(); } catch { return "?"; } };
const envModel = (() => {
  try { return readFileSync(path.join(root, "backend", ".env"), "utf8").match(/^OPENAI_MODEL=(.+)$/m)?.[1]?.trim(); } catch { return undefined; }
})() ?? "gpt-4.1-mini";
const started = new Date(results.stats.startTime);
const total = cases.length;
const count = (pred) => cases.filter(pred).length;

// ---- write ----------------------------------------------------------------------------------------
const L = [];
L.push("# End-to-end test report: NovaShop E-commerce Support Agent", "");
L.push("UI → FastAPI → Managing Agent → Order Agent (cart append · orders xlsx) / Support Agent (FAQ documents · Gmail escalation)", "");
L.push(`Run: **${started.toISOString().replace("T", " ").slice(0, 16)} UTC** · commit \`${sh("git rev-parse --short HEAD")}\`${sh("git status --porcelain -- backend frontend/src :!backend/data") ? " + the uncommitted changes committed with this report" : ""} · ${secs(results.stats.duration)} in total`, "");

L.push("## Summary", "");
L.push("| Total | ✅ Passed | ⚠️ Passed on retry | ❌ Failed | ⏭️ Skipped | Pass rate |", "|---|---|---|---|---|---|");
L.push(`| ${total} | ${count((c) => c.status === "expected")} | ${count((c) => c.status === "flaky")} | ${count((c) => c.status === "unexpected")} | ${count((c) => c.status === "skipped")} | ${((100 * count(passed)) / total).toFixed(1)}% |`, "");
L.push("| Suite | Cases | Positive | Negative | Edge | Passed | Failed |", "|---|---|---|---|---|---|---|");
for (const [p, info] of Object.entries(PROJECTS)) {
  const cs = cases.filter((c) => c.project === p);
  if (!cs.length) continue;
  L.push(`| ${info.title} | ${cs.length} | ${cs.filter((c) => type(c) === "positive").length} | ${cs.filter((c) => type(c) === "negative").length} | ${cs.filter((c) => type(c) === "edge").length} | ${cs.filter(passed).length} | ${cs.filter((c) => c.status === "unexpected").length} |`);
}
L.push("");

L.push("## Requirement coverage", "");
L.push("Each requirement is a box in the assignment diagram. A test case can cover several.", "");
L.push("| Requirement | What is verified | Cases | Positive / Negative / Edge | Passed |", "|---|---|---|---|---|");
for (const [r, text] of Object.entries(REQUIREMENTS)) {
  const cs = cases.filter((c) => reqs(c).includes(r));
  const by = (t) => cs.filter((c) => type(c) === t).length;
  L.push(`| **${r}** | ${text} | ${cs.length} | ${by("positive")} / ${by("negative")} / ${by("edge")} | ${cs.filter(passed).length}/${cs.length} ${cs.every(passed) ? "✅" : "❌"} |`);
}
L.push("");

L.push("## Environment", "");
L.push("| Item | Value |", "|---|---|");
L.push(`| Test tool | Playwright ${sh("npx playwright --version").replace("Version ", "")} (UI + API automation), exceljs to read the workbooks |`);
L.push(`| Browser | ${results.config.metadata?.browser ?? (process.env.PW_CHANNEL ? `Google Chrome (channel ${process.env.PW_CHANNEL})` : "Chromium (Playwright)")}, 1440×1000 desktop + 390×844 mobile case |`);
L.push(`| UI | Next.js 16 production build on http://localhost:3100, \`NEXT_PUBLIC_USE_MOCK=false\` |`);
L.push(`| API | FastAPI (uvicorn) on http://localhost:8100 |`);
L.push(`| Agents | CrewAI 1.15.50 (3 agents, one-task crews, routed by a Flow) on OpenAI \`${envModel}\` (real calls, no mocks) |`);
L.push(`| RAG | ChromaDB vector store, OpenAI \`text-embedding-3-small\` embeddings |`);
L.push(`| Data | Isolated copy in \`e2e/.data\`, reset to the sample data before every test (16 orders, 2 cart items, 50 FAQs) |`);
L.push(`| Gmail | Credentials switched off for the run, so tickets are stored with status \`queued\` and no real email is sent |`);
L.push(`| OS / Node | ${os.type()} ${os.release()} · Node ${process.version} |`, "");

for (const [p, info] of Object.entries(PROJECTS)) {
  const cs = cases.filter((c) => c.project === p);
  if (!cs.length) continue;
  L.push(`## ${info.title}`, "", info.note, "");
  L.push("| ID | Scenario | Type | Requirements | Expected result | Result | Time |", "|---|---|---|---|---|---|---|");
  for (const c of cs) {
    L.push(`| ${c.id} | ${esc(c.title)} | ${type(c)} | ${reqs(c).join(", ")} | ${esc(c.expected)} | ${RESULT[c.status] ?? c.status} | ${secs(c.duration)} |`);
  }
  L.push("");
}

const failed = cases.filter((c) => c.status === "unexpected" || c.status === "flaky");
L.push("## Failures and retries", "");
if (!failed.length) L.push("None: every case passed on the first attempt.", "");
for (const c of failed) {
  L.push(`### ${c.id} ${esc(c.title)} (${RESULT[c.status]})`, "", "```", c.error.split("\n").slice(0, 12).join("\n") || "(no message)", "```", "");
}

const defects = JSON.parse(readFileSync(path.join(here, "..", "defects.json"), "utf8"));
L.push("## Defects found by this suite", "");
if (!defects.length) L.push("None.", "");
else {
  L.push("| ID | Found by | Severity | Defect | Fix | Status |", "|---|---|---|---|---|---|");
  for (const d of defects) L.push(`| ${d.id} | ${d.found_by} | ${d.severity} | **${esc(d.summary)}.** ${esc(d.detail)} | ${esc(d.fix)} | ${d.status} |`);
  L.push("");
}

const history = JSON.parse(readFileSync(path.join(here, "..", "history.json"), "utf8"));
L.push("## Run history", "", "How the suite and the app got to this result.", "");
L.push("| Run | Scope | Result | What happened |", "|---|---|---|---|");
for (const h of history) L.push(`| ${h.run} | ${h.scope} | ${h.result} | ${esc(h.notes)} |`);
L.push("");

L.push("## How the tests work", "");
L.push("- **Isolation:** Playwright starts its own FastAPI (port 8100, data in `e2e/.data`) and a production build of the UI (port 3100). `backend/data` and any running dev servers are not touched.");
L.push("- **Ground truth:** after each action the tests read `orders.xlsx`, `cart.xlsx` and `escalations.xlsx` straight from disk, so \"append\" and \"delete\" are checked in the Excel files themselves, not only through the API.");
L.push("- **Agent checks** don't depend on exact wording: they assert the route between agents, the tool used, the cards returned, the data changed, and key facts in the reply (an order ID, a tracking number, \"5-7 business days\").");
L.push("- **Retries:** LLM output can vary between runs, so agent and UI cases get one retry. A case that passes only on the retry is shown as ⚠️ above, not hidden.");
L.push("## Run it yourself", "");
L.push("```bash", "# prerequisites: backend/.venv with requirements installed, backend/.env with OPENAI_API_KEY, frontend/node_modules", "cd e2e", "npm install", "npx playwright install chromium   # or set PW_CHANNEL=chrome to use an installed Chrome", "npx playwright test               # all suites: api, agents, ui", "npm run report                    # rewrites ../TEST_REPORT.md from the results", "```", "");
L.push("The full HTML report (traces and screenshots of failures) is written to `e2e/playwright-report/` (`npx playwright show-report`).", "");

writeFileSync(path.join(root, "TEST_REPORT.md"), L.join("\n"));
console.log(`TEST_REPORT.md: ${total} cases, ${count(passed)} passed, ${count((c) => c.status === "unexpected")} failed, ${count((c) => c.status === "flaky")} flaky`);
