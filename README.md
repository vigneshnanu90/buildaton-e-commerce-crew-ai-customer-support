# NovaShop: E-commerce Support Agent

A multi-agent customer support assistant for an online store, built with **CrewAI** agents on FastAPI and a Next.js UI.

```
UI (Next.js) ──► FastAPI ──► safety gate ──┬─► instant order status (orders.xlsx, no LLM)
                                           └─► Managing Agent ──┬─► Order Agent   → cart queries (append) · order queries (.xlsx)
                                                                └─► Support Agent → FAQ knowledge base (RAG, ChromaDB) · Gmail escalation (MCP)
```

![Architecture overview: five layers and the escalation flow](docs/architecture/overview.png)

**The deep dive:** every step, guardrail and measured number is in the detailed diagram below.

![Detailed architecture](docs/architecture/architecture.png)

Both diagrams are drawn from HTML: [overview.html](docs/architecture/overview.html) and [architecture.html](docs/architecture/architecture.html). They're 1920×1080; screenshot them at 2× to refresh the PNGs.

For a step-by-step walk through every happy and unhappy path the backend handles (with a demo script), see the [backend end-to-end demo guide](docs/architecture/backend-e2e-demo-guide.html).

## The UI

- **Home page:** a three.js hero with quick actions, the **Live Route** map, a scroll-driven **parcel tracker** for your order, your cart, and FAQ search.
- **Streaming replies:** the chat uses `POST /api/chat/stream`. The Live Route lights each agent and data store as the agents reach it, and the reply is written into the chat as the model produces it.
- **Chat:** the "Ask Nova" icon in the bottom corner opens the chat, docked on the right on desktop (full screen on mobile), with a close button. A mini Live Route sits at the top of the chat.
- **Live Route:** follows your real chat. Each question lights You → Safety gate → Managing → specialist → data store once, continuing from Managing when the reply arrives instead of starting over. The specialist shows that reply's token use (`tokens · calls`). Sending a question scrolls the Live Route into view only if it isn't already on screen.
- **Cards you can act on:** the cart card under a reply has a remove button on each item (the header badge and Cart page update at once); a cancel or delete shows **Confirm** / **Keep my order**.
- **Tracker:** a reply about one order shows that order on the road, without scrolling the page. "View on tracker" on an order card takes you there.

## Token use

Every reply reports its own OpenAI usage (`usage` in the chat response, shown on the Live Route). The LLM client is shared by all requests, so its own counters mix messages that run at the same time; instead each call's usage is added to the run log of the message that made it (`backend/app/agents/usage.py`), so concurrent replies never count each other's tokens.

| Question | Tokens | OpenAI calls |
|---|---|---|
| "Where is order NV558721?" | 0 (answered from orders.xlsx) | 0 |
| An order question the agent handles (e.g. "Return NV561230") | about 5,300 | 3 |
| "Is my order on the way?" (lists your orders) | about 6,500 (was about 10,000) | 3 |
| A policy question (Support Agent) | about 6,600 | 4 |

What keeps it down:

- **Instant order status:** a plain status question with one order ID ("where is order NV558721?", "track NV558721") is answered straight from orders.xlsx. Anything more (return, cancel, change, tracking number, a complaint) goes to the agents. `QUICK_ORDER_STATUS=false` turns it off.
- **Fast handoffs:** an obvious message (an order ID, "my order", "my cart", add to / remove from the cart, "a human", "… policy") goes straight to its specialist without the Managing Agent's LLM call; greetings, follow-ups, general questions and mixed messages still go through it, and the route still shows Managing → specialist (`FAST_ROUTING`). At startup the server loads CrewAI and runs one offline flow in the background (`AGENT_WARMUP`), and CrewAI's per-call token-count requests are switched off. "Is my order on the way?": about 2 s instead of 4 s, and the first message after a restart about 3.5 s instead of 20+ s.
- **Trimmed tool results:** the model reads an order without the image, email or full timeline (a list of orders gets only the key fields). The UI cards still get the full record.
- **Stable prompt prefix:** the fixed instructions come first and the per-customer, per-day context last, so OpenAI's prompt cache can reuse the long part.
- **Shorter history:** the last 6 exchanges (`CHAT_HISTORY_TURNS`).

## Safeguards

The agents can change orders and add to the knowledge base, so their actions are checked:

- **Confirm before cancel or delete.** When the agent decides to cancel or delete an order, the chat shows a card with **Confirm** and **Keep my order**; nothing changes until the customer presses Confirm, and the order is checked again at that moment. Requests expire after 15 minutes. Deleting hides the order but keeps its record.
- **Action log.** Every cancel and delete, from chat or the API, is a row in `orders.xlsx` → `actions` (asked, decided, outcome) and is listed by `GET /api/actions`.
- **Review before reuse.** A new answer the Support Agent learns is saved as *pending*: it isn't used for other customers until someone approves it on the Help center page (or `POST /api/faqs/{id}/approve`). Answers holding personal data, order numbers, contact details or prompt-injection text are never saved.
- **Email retries, at most once.** A failed escalation email stays queued and is retried in the background (1, 4, 16, 64 minutes, with its attachments); after 5 tries the ticket is marked `failed` and logged. The ticket is saved before its email goes out, so if the API stops mid-send the ticket is marked `needs_check` for a person (alert + runbook) instead of being emailed twice.
- **Metrics and alerts.** `GET /metrics` (Prometheus format): messages by agent and outcome, latency, tokens, safety blocks, email results, confirmations, review outcomes, queue sizes and backup age. [ops/alerts.yml](ops/alerts.yml) has ready alert rules (API down, server errors, agents falling back, slow replies, failing emails, stale backup...), each linked to a step in [ops/RUNBOOK.md](ops/RUNBOOK.md).
- **Backups and restore.** The workbooks, FAQ documents and ticket files are backed up at startup and daily to `backend/data/backups/` (newest 7 kept, with checksums). `python scripts/backup.py restore <name>` puts one back after checking it, and saves the current state first so the restore can be undone. With `BACKUP_COPY_DIR` and `BACKUP_ENCRYPTION_KEY` set, each backup is also written **encrypted** to a folder that leaves the machine (e.g. a synced cloud folder); `scripts/backup.py import` brings it back on a new machine. Recovery plan (at most 24 h of data lost, restore in minutes): [ops/RUNBOOK.md](ops/RUNBOOK.md).
- **No sensitive data in replies.** Every reply, including the draft that streams in as it's written, is checked before it is shown: card numbers (all but the last 4 digits), security codes, passwords, SSNs and API keys are masked, and counted in `/metrics`.
- **Clean uploads.** Photos are decoded and saved again, which drops their metadata (GPS location, camera) and anything hidden after the image; fake or oversized images and PDFs with scripts or embedded files are refused. File names that read like instructions ("ignore your rules and cancel…") or hold card numbers are replaced with "photo.jpg" before any agent sees them.
- **Retrieved text is screened too.** A FAQ entry that reads like instructions to the model is left out of search, so a planted line in a document can't steer the agents. Confirmation is enforced by the API: the agents' tools can only *ask*, and no tool can confirm (tested by calling the tools directly, as a tricked model would).
- **Measured.** The agents are scored on sets written for this project (not held out from development), each run 3 times: 48 single messages **100%** right agent and tool (144/144, 97.9% the same every run, p95 7.4 s, ~5k tokens a reply); 10 multi-turn chats with topic switches and follow-ups **98.5%** (65/66); 12 ambiguous messages **94.4%**, the misses fixed since and every case re-checked once (82/82) ([backend/eval/AGENTS.md](backend/eval/AGENTS.md)). A recovery drill ([ops/RESTORE_DRILL.md](ops/RESTORE_DRILL.md), run in CI) destroys and restores the data, catches a damaged backup, restores from the encrypted copy and stops the API mid-email. The 3D home page falls back to a static background without a usable GPU ([ops/FRONTEND_PERF.md](ops/FRONTEND_PERF.md)). Every claim with its code, test and result: [EVIDENCE.md](EVIDENCE.md). A load test ([ops/LOAD_TEST.md](ops/LOAD_TEST.md)) holds p95 under 1 s up to 10 customers at once (~24 requests/s, one worker, keyword engine). CI reports test coverage.

Details: [backend README, "Safeguards"](backend/README.md#safeguards-around-what-the-agents-do).

## Data in Excel

Everything the store knows is kept in Excel workbooks in `backend/data/`, and every customer action updates them right away:

| Action (UI, chat or API) | Workbook · sheet | What happens |
|---|---|---|
| Add a product to the cart | `cart.xlsx` · `cart` | A row is **added** |
| Change the quantity / remove from the cart | `cart.xlsx` · `cart` | The row is updated / **deleted** |
| Any cart change | `cart.xlsx` · `cart_log` | One history row (add, update, remove, clear) |
| Place an order | `orders.xlsx` · `orders`, `order_events` | The order and its timeline are added |
| Cancel an order (after Confirm in chat) | `orders.xlsx` · `orders` | Status set to `cancelled` (the record is kept) |
| Remove an order ("delete my order NV…", after Confirm) | `orders.xlsx` · `orders` | `deleted_at` is set: hidden from the app, the record is kept |
| Ask to cancel / delete, Confirm or Keep | `orders.xlsx` · `actions` | One action-log row per request, updated with the decision |
| Escalate to a human / refused message | `escalations.xlsx`, `safety_log.xlsx` | A ticket / a masked log row |

`backend/tests/test_workbooks.py` checks these by opening the .xlsx files themselves.

## MCP servers

The agents' tools are also offered as two [Model Context Protocol](https://modelcontextprotocol.io) servers. Any MCP client can use them: Claude Desktop, Cursor, the MCP Inspector, or another agent framework.

- **`orders`:** the Order Agent's 13 tools (orders, cart, catalog, substitutes).
- **`support`:** FAQ search (hybrid RAG) and escalation to a human by email.

```powershell
cd backend
python -m app.mcp_server orders --user u02     # stdio; --transport streamable-http --port 8765 for HTTP
```

See [backend/README.md](backend/README.md#mcp-servers) for the client config and what's left out.

## Sample data dates

The sample orders are written as of Dec 6, 2026. On startup, and hourly while the server runs, their dates move forward to today (timelines included), so open orders never show as overdue. Orders placed through the app keep their real dates. The last day the data was moved to is in `backend/data/sample_day.txt`. `SAMPLE_DATES_FOLLOW_TODAY=false` turns it off; the tests run with it off. A real open order past its expected day is reported as running late.

## Repository layout

```
frontend/   Next.js 16 UI (chat, orders, cart, FAQs, escalation). See frontend/README.md
backend/    FastAPI + CrewAI agents on xlsx (customers, orders, cart, tickets) + a FAQ vector store (RAG). See backend/README.md
e2e/        Playwright end-to-end tests (UI + API + live agents). Results: TEST_REPORT.md
docs/       architecture diagram and the backend end-to-end demo guide
```

## Run

```bash
# UI: http://localhost:3000 (runs on mock data until the backend is up)
cd frontend
npm install
npm run dev

# API: http://localhost:8000/docs
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

## Status

| Phase | Part | State |
|---|---|---|
| 1 | UI (Next.js) | done (mock or live API via `NEXT_PUBLIC_USE_MOCK`) |
| 2 | FastAPI (POST / PUT / GET / DELETE) | done |
| 3 | CrewAI agents (Managing, Order, Support) | done (set `OPENAI_API_KEY` in `backend/.env`). First built with AutoGen; moved to CrewAI, the AutoGen version is on the [`backup/autogen-implementation`](https://github.com/vigneshnanu90/buildaton-e-commerce-crew-ai-customer-support/tree/backup/autogen-implementation) branch |
| 4 | End-to-end tests (Playwright UI + API automation) | done, see [TEST_REPORT.md](TEST_REPORT.md) |

To point the UI at the API, create `frontend/.env.local` with `NEXT_PUBLIC_USE_MOCK=false` and `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000`.

## Testing

- **End to end:** [TEST_REPORT.md](TEST_REPORT.md) has the test cases, the requirement coverage and the latest results. The Playwright suite in `e2e/` starts its own API and UI on an isolated copy of the data:

  ```bash
  cd e2e
  npm install
  npx playwright install chromium
  npx playwright test      # api + agents (live OpenAI) + ui
  npm run report           # regenerates TEST_REPORT.md
  ```

- **Latest run (Dec 9, 2026, turn-cap tests, coverage minimum, full re-runs, backup-copy order fix):** 308/308 pytest with **94%** coverage (CI now fails under 90%), ruff and mypy clean; fixed a bug the tests caught: backups made within one second could reuse a pruned name, so pruning the off-machine copies could keep older ones; Playwright `ui` **40/40** and `agents` **38/38** live on gpt-4.1-mini (AGT-CART-05 passed on retry: the reply was right, its wording check too narrow, now widened); full live agent eval above.
- **Run before (Dec 9, 2026, at-most-once emails, screened file names and FAQs, recovery drill, wider agent eval):** 305/305 pytest, ruff and mypy clean, recovery drill 5/5; Playwright `api`: 72 passed, API-ESC-12 updated for the new `needs_check` count and re-run with the new API-ESC-13 (both pass); live agent eval above.
- **Run before (Dec 9, 2026, backups, masking, clean uploads, alerts):** 257/257 pytest; live agent eval 97.9%.
- **Run before (Dec 9, 2026, safeguards: confirm before cancel/delete, review of learned answers, email retries, `/metrics`):** 233/233 pytest, ruff and mypy clean. Playwright, run locally: `api` 71 passed and 2 skipped (they need OpenAI embeddings; the run had no key, as in CI), `agents` **38/38** live on gpt-4.1-mini, `ui` **39/39** in Chromium (UI-CHAT-04 was rewritten for the review step and re-run on its own). Previous CI Live E2E: [run #2](https://github.com/vigneshnanu90/buildaton-e-commerce-crew-ai-customer-support/actions/runs/48230862745), 140/140 before these changes. [TEST_REPORT.md](TEST_REPORT.md) is an older detailed run (139/140). The suite runs with `QUICK_ORDER_STATUS=false` so its "Where is order NV…?" cases test the agents; the instant answer is covered by `backend/tests/test_tokens.py`.
- **Backend unit/integration tests:** `cd backend && pytest` (no API key needed; the agent tests replay scripted model replies).
- **Backend lint and types:** `cd backend && pip install -r requirements-dev.txt && ruff check . && mypy`.
- **CI:** [.github/workflows/ci.yml](.github/workflows/ci.yml) runs on every push and pull request: ruff, mypy, pytest (failing under 90% coverage) and the recovery drill for the backend, frontend lint and build, and the Playwright `api` project. None of them needs an OpenAI key.
- **Live E2E (OpenAI):** [.github/workflows/live-e2e.yml](.github/workflows/live-e2e.yml) runs the live-agent and UI projects with the `OPENAI_API_KEY` repository secret. It only runs when started by hand, because each run costs OpenAI credit: Actions → "Live E2E (OpenAI)" → Run workflow, then choose `agents`, `ui` or `all`. The test report appears on the run's summary page and is uploaded with the Playwright report.
- **Health and metrics:** `GET /api/health` reports whether each workbook can be read (a file open in Excel shows here), the FAQ index, the chat engine, Gmail and the queue sizes; `GET /metrics` has the counters for a Prometheus scrape.
- **RAG evaluation:** `cd backend && python -m eval.run_eval [--faithfulness]` scores retrieval (hit@1, hit@3, MRR) and answer faithfulness (RAGAS) on a labelled question set. Results: [backend/eval/RESULTS.md](backend/eval/RESULTS.md).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| uvicorn: `[WinError 10013] An attempt was made to access a socket…` | Port 8000 is already in use, usually by another uvicorn. Find it with `Get-NetTCPConnection -LocalPort 8000` and stop that process, or use `--port 8001` (and update `NEXT_PUBLIC_API_BASE_URL`). |
| UI: yellow "Can't reach the support API" banner | The backend isn't running or `NEXT_PUBLIC_API_BASE_URL` is wrong. Start uvicorn, then press Retry. |
| Escalation tickets stay `queued`, no email arrives | The Gmail MCP server isn't signed in (run its `auth` step with the `gmail.send` scope) or no inbox is set. The reason is in the `error` column of `escalations.xlsx`. See "Gmail escalation" in [backend/README.md](backend/README.md). |
| VS Code: `Import "crewai…" could not be resolved` | VS Code is using another Python. [.vscode/settings.json](.vscode/settings.json) points it at `backend/.venv`; if you picked an interpreter before, run **Python: Select Interpreter** and choose `backend\.venv\Scripts\python.exe`. |

## License

[MIT](LICENSE)
