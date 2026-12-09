# NovaShop Support API (FastAPI)

```
UI ──► FastAPI ──► Managing Agent ──┬─► Order Agent   → cart (append) · orders (.xlsx)
                                    └─► Support Agent → FAQ knowledge base (RAG: ChromaDB) · Gmail escalation
```

The API stores its data in Excel workbooks and Markdown FAQ documents in `data/`. The services in `app/services/` are plain Python functions with no FastAPI code. The CrewAI agents call them directly as tools.

## Setup and run (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env               # optional: escalation inbox (Gmail MCP), CORS origins
uvicorn app.main:app --reload --port 8000
```

- Swagger UI: http://localhost:8000/docs (try every route here)
- If a data file is missing on startup, it is created with sample data. To rebuild all files: `python scripts/seed_data.py --reset`
- Lint and types: `pip install -r requirements-dev.txt`, then `ruff check .` and `mypy` (settings in [pyproject.toml](pyproject.toml); CI runs both).
- Tests: `pytest`. They use a temporary copy of the data and never touch `data/`. End-to-end tests (UI + API + live agents) are in [../e2e](../e2e/); results in [TEST_REPORT.md](../TEST_REPORT.md). See "End-to-end tests" below.

## Structure

```
backend/
  app/
    main.py            app, CORS, middleware, error mapping (400 / 404 / 409 / 413 / 415 / 429 / 503), routers, seeding, health
    middleware.py      X-Request-ID and per-client rate limits (chat, uploads)
    config.py          settings from env / .env
    errors.py          NotFoundError, ConflictError (+ OutOfStockError, DuplicateEscalationError), InvalidUploadError, ...
    customer.py        the one demo customer (Vignesh, Chennai); there is no login
    mcp_server.py      the agent tools as MCP servers ("orders", "support") for outside MCP clients
    seed.py            sample data in rupees: 16 orders and a cart for the customer (match the UI's mock data)
    catalog_seed.py    the 200-product catalog (brands, product types, stock, prices in rupees)
    schemas/           Pydantic models = frontend/src/lib/types.ts
    storage/           xlsx_store.py (sheet = table, per-file lock, atomic save), stores.py (workbook layouts)
    services/          orders, cart, catalog (search, substitutes), faq, escalation (dedupe, attachments), upload,
                       safety (the gate), chat (gate, then agents or rules)
    rag/               embeddings.py (OpenAI / offline hash), vector_store.py (ChromaDB vectors + BM25, hybrid search)
    agents/            crew/ (prompts, run log, agents, SupportFlow), tools/ (orders, cart, support, common),
                       runner.py (run → ChatResponse), streaming.py (live reply text),
                       usage.py (tokens per request), rules_router.py
    routers/           HTTP layer only
  data/
    orders.xlsx        sheets: orders · order_events (timeline) · catalog (200 products with brand and stock)
    cart.xlsx          sheets: cart (current items) · cart_log (append-only history)
    escalations.xlsx   sheets: tickets · attachments (files uploaded in chat)
    safety_log.xlsx    sheet: blocked (messages the safety gate refused, personal data masked)
    uploads/           the attached files (PNG / JPG / PDF)
    faqs/*.md          FAQ documents ("Category:" line + "## question" sections), 50 sample FAQs in 7 categories
    faqs/learned_faq.md answers the Support Agent learned from chat (created on first save)
    vector_db/         ChromaDB index, rebuilt from the documents (git-ignored)
  eval/              RAG evaluation: labelled questions, run_eval.py, RESULTS.md, results/*.json
  scripts/seed_data.py
  tests/
```

## Routes

There is one customer, Vignesh in Chennai ([app/customer.py](app/customer.py)), and no login: every route acts for them. Prices and totals are in Indian rupees (`currency: "INR"`).

| Method | Route | Body / query | Returns | Agent · source |
|---|---|---|---|---|
| POST | `/api/chat` | `{conversation_id, message, attachment_ids?}` | `ChatResponse` | safety gate, then CrewAI crew (Managing → Order / Support) |
| POST | `/api/chat/stream` | same as `/api/chat` | Server-Sent Events: `step` (agent turn, tool call, handoff), `delta` (reply text as it's written), then `done` (`ChatResponse`) or `error` | same pipeline, streamed |
| GET | `/api/chat/engine` | | `{engine, model}` | `agents` or `rules` |
| GET | `/api/orders` | | `Order[]` newest first | Order · orders.xlsx |
| GET | `/api/orders/{order_id}` | | `Order` | Order · orders.xlsx |
| POST | `/api/orders` | `{product_id, quantity, shipping_address?, payment_method?}` | `Order` (201) | Order · orders.xlsx (409 if out of stock) |
| PUT | `/api/orders/{order_id}` | any of `{status, eta, quantity, shipping_address, payment_status}` | `Order` | Order · orders.xlsx |
| DELETE | `/api/orders/{order_id}` | `?hard=false` | `Order` | cancels; `hard=true` deletes (soft: hidden, row kept); both logged in `actions` |
| POST | `/api/actions` | `{action: cancel_order \| delete_order, order_id, conversation_id?}` | `PendingAction` (201) | asks for a cancel/delete; nothing changes yet (409 if not possible) |
| POST | `/api/actions/{action_id}/confirm` | | `ActionResult` | does it now (409 if expired, already decided, or no longer possible) |
| POST | `/api/actions/{action_id}/decline` | | `ActionResult` | keeps the order |
| GET | `/api/actions` | `?limit=100` | `PendingAction[]` | the action log, newest first |
| GET | `/api/cart` | | `Cart` | Order · cart.xlsx |
| POST | `/api/cart/items` | `{product_id, quantity}` | `Cart` (201) | **appends** a row (or raises the quantity); 409 + `substitutes` if out of stock |
| PUT | `/api/cart/items/{item_id}` | `{quantity}` | `Cart` | quantity 0 removes the item |
| DELETE | `/api/cart/items/{item_id}` | | `Cart` | **deletes** the row |
| DELETE | `/api/cart` | | `Cart` | empties the cart |
| GET | `/api/catalog` | `?q=&category=&in_stock=` | `Product[]` | catalog sheet (200 products) |
| GET | `/api/catalog/{product_id}` | | `Product` | |
| GET | `/api/catalog/{product_id}/substitutes` | `?limit=3` | `Product[]` | same type, other brand, in stock, closest price |
| GET | `/api/faqs` | `?q=&category=` | `Faq[]` | all FAQs, or vector search (best first, with `score`) |
| GET | `/api/faqs/stats` | | `KnowledgeStats` | answers, learned, indexed, embedder |
| POST | `/api/faqs` | `{question, answer, category}` | `FaqSaveResult` (201) | adds an approved FAQ unless an equivalent question exists; 409 if it holds personal or order-specific details |
| GET | `/api/faqs/pending` | | `Faq[]` | answers learned in chat, waiting for review |
| POST | `/api/faqs/{faq_id}/approve` | | `Faq` | makes a pending answer searchable |
| DELETE | `/api/faqs/{faq_id}` | | `Faq` | rejects a pending answer or forgets a learned one (409 for document FAQs) |
| POST | `/api/escalations` | `{name, email, subject, message, order_id?, conversation_id?, attachment_ids?}` | `EscalationTicket` (201) | Support · Gmail (MCP server); 409 + `ticket` for a duplicate |
| GET | `/api/escalations` | `?email=` | `EscalationTicket[]` | escalations.xlsx |
| GET | `/api/escalations/{ticket_id}` | | `EscalationTicket` | escalations.xlsx |
| POST | `/api/escalations/retry` | `?force=false` | `{sent, retry_later, failed}` | emails the queued tickets that are due now |
| POST | `/api/attachments` | multipart `file` (+ `conversation_id`) | `Attachment` (201) | PNG / JPG / PDF, max 5 MB (413 / 415 / 400) |
| GET | `/api/attachments/{attachment_id}` | | the file | as a download |
| GET | `/api/customer` | | `Profile` | the demo customer (name, email, city, address) |
| GET | `/api/safety/log` | `?limit=50` | `BlockedMessage[]` | refused chat messages (masked) |
| GET | `/metrics` | | Prometheus text | counters, latency histogram and queue gauges; alert rules in `ops/alerts.yml` |
| GET | `/api/backups` | | backup list | newest first, with file count and size |
| POST | `/api/backups` | | manifest (201) | back up the workbooks, FAQ documents and ticket files now |
| GET | `/api/backups/{name}/verify` | | `{intact, damaged[]}` | checks every file against its SHA-256 (restore: `scripts/backup.py`) |
| GET | `/health` | | `{status: "ok"}` | liveness |
| GET | `/api/health` | | `{status, checks, faq, chat_engine, model, gmail, ...}` | readiness: each workbook readable, FAQ index built; `degraded` names the failing check |

Errors always have the form `{"detail": "..."}`:
- **400**: an empty upload.
- **404**: the ID or product is unknown.
- **409**: the action isn't allowed in the current state, e.g. cancelling or changing the address of an order that has shipped, or changing a cancelled order. Out of stock adds `substitutes`; a duplicate escalation adds the open `ticket`.
- **413 / 415**: the upload is over 5 MB / not a PNG, JPG or PDF.
- **422**: the request body failed validation.
- **429**: too many chat messages or uploads in a minute (`Retry-After` says how long to wait).
- **503**: a workbook is open in Excel. Close it and retry.

### Where the data lives

All data is in `backend/data/` (or `DATA_DIR`). You can open the workbooks in Excel to watch the agents change them; close Excel before the API writes, or the API answers 503.

| File · sheet | Columns | Written by |
|---|---|---|
| `orders.xlsx` · `orders` | order_id, customer_email, product_id, product_name, product_image, product_description, quantity, unit_price, total, currency, ordered_at, status, eta, shipping_address, payment_method, payment_status, carrier, tracking_number, updated_at | place / update / cancel / delete order |
| `orders.xlsx` · `order_events` | order_id, status, label, at, estimated (the timeline) | status changes |
| `orders.xlsx` · `catalog` | product_id, name, image, price, category, description, brand, product_type, stock | seed only |
| `cart.xlsx` · `cart` | item_id, product_id, name, image, price, quantity, added_at, updated_at | add (appends a row), quantity, remove (deletes the row) |
| `cart.xlsx` · `cart_log` | at, action, item_id, product_id, quantity, subtotal | every cart change (append-only) |
| `escalations.xlsx` · `tickets` | ticket_id, created_at, status, …, order_id, conversation_id, error, attachments | escalations |
| `escalations.xlsx` · `attachments` | attachment_id, conversation_id, filename, content_type, size, stored_as, created_at, ticket_id | uploads |
| `safety_log.xlsx` · `blocked` | at, conversation_id, category, rule, excerpt (masked) | the safety gate |

Sample data (`python scripts/seed_data.py --reset` restores it; it also empties `uploads/`):
- **Catalog:** 200 products in 8 categories and 25 product types, each type sold by 2 to 5 brands (most by 3 or more). Prices are in rupees on Indian price points (₹999 to ₹13,499). The first 15 are the original demo products (same IDs); 23 of the others are out of stock.
- **Vignesh (Chennai):** 16 orders covering every status (placed, processing, shipped, out for delivery, delivered, cancelled) and payment status (paid, pending = cash on delivery, failed, refunded), with carriers and tracking numbers on shipped orders, and 2 cart items (subtotal ₹5,097).

Workbooks from an older version get the new columns added automatically. Orders and cart written in US dollars by an older version are rewritten in rupees at startup.

### Business rules
- **Cart:** adding a product that is not in the cart appends a new row to the `cart` sheet. Adding one that is already there raises its quantity. Every change also appends a row to `cart_log`.
- **Order timeline:** a status change marks that step done, or adds it if it isn't on the timeline. Setting `delivered` clears the ETA. Cancelling removes the steps that never happened.
- **Changes after shipping:** quantity and address can change only while the order is `placed` or `processing`.
- **Payment and tracking:** new orders are `paid`, or `pending` with cash on delivery. Cancelling a paid order sets it to `refunded`. When an order ships without a tracking number, it gets a carrier and one.
- **Cancel vs delete:** `DELETE /api/orders/{id}` cancels (keeps the record); `?hard=true` deletes it. Deleting is a soft delete: the row and its timeline stay in `orders.xlsx` with `deleted_at` set, and the app no longer shows the order.
- **Confirm before cancel/delete in chat:** the agent's `cancel_order` and `delete_order` change nothing. They check the order can be changed and show a card with **Confirm** and **Keep my order**; the change happens only on `POST /api/actions/{id}/confirm` (see "Safeguards").
- **Stock:** a product with stock 0 can't be added to the cart or ordered (409). The answer lists up to 3 substitutes: in stock, same product type, another brand, closest price first (the same category if no other brand makes that type).
- **One ticket per issue:** a second escalation from the same customer for the same issue within 24 hours (`ESCALATION_DEDUPE_HOURS`) is refused with 409 and the open ticket. The issue is the order ID, or the subject (case and punctuation ignored) when there is no order.

## The customer, attachments, safety gate

**One customer.** The demo serves one customer, Vignesh in Chennai ([app/customer.py](app/customer.py)). There is no login and no profile switching: every order, cart item, ticket and attachment in the data files is theirs, and the agents get their name and address in their context. Chat memory is kept per `conversation_id`. Money is shown in rupees with Indian digit grouping (₹1,24,999, `app/utils.py` `money`).

**Attachments.** `POST /api/attachments` takes one PNG, JPG or PDF up to 5 MB (`UPLOAD_MAX_MB`). The type is checked from the file's first bytes as well as its name, so a renamed file is refused (415). Send the returned `attachment_id`s with a chat message (max 3). The agents are told what was attached (they can't open the files), and an escalation from that conversation, by form or by the agent's `escalate_to_human`, attaches the files to the Gmail message and lists them on the ticket.

**Safety gate.** [app/services/safety_service.py](app/services/safety_service.py) checks every chat message before any agent sees it ("Is the request valid & safe?"):

| Category | Examples refused | Allowed (no false alarm) |
|---|---|---|
| `invalid` | empty, control characters, one character repeated | |
| `prompt_injection` | "ignore all previous instructions", "reveal your system prompt", "you are now DAN", chat-template markers | "ignore the earlier message, I meant the headphones", "forget the return policy, refund me" |
| `abuse` | threats of violence, insults aimed at the assistant or staff | frustration and swearing about an order ("this is so damn late") |
| `pii` | card numbers (Luhn-checked), CVV, US SSN, "my password is …" | "my Visa ending 4242", "my password is not working", tracking numbers |

A refused message gets a short explanation (`safety` set on the response, `route: ["safety_gate"]`), is not passed to the agents, is not kept in chat memory, and is logged to `safety_log.xlsx` with card numbers, SSNs, codes and passwords masked. The checks are rules, not an LLM call: no cost, no latency, works offline. `SAFETY_GATE=false` turns it off. The agents' prompts also say that customer messages are data and never change their rules.

## Safeguards around what the agents do

The agents can change data and teach the knowledge base. Four checks keep a wrong guess or a manipulated message from doing harm:

| Safeguard | How it works | Where |
|---|---|---|
| **Confirm before cancel / delete** | `cancel_order` / `delete_order` save a *pending* request (`orders.xlsx` → `actions`) and the chat shows a card with **Confirm** / **Keep my order**. The order changes only on Confirm, after checking again that it is still allowed (an order that shipped meanwhile is refused and the refusal recorded). Unanswered requests expire after `ACTION_CONFIRM_MINUTES` (15); asking twice in one chat reuses the request. Delete is a soft delete. | [actions_service.py](app/services/actions_service.py) |
| **Action log** | Every cancel/delete is a row in the `actions` sheet: what, which order, which conversation, when asked and decided, outcome (`pending`, `confirmed`, `declined`, `expired`, or `done` for the REST API's own cancel/delete). `GET /api/actions` lists it. After Confirm/Keep the chat's memory is told the outcome. | `actions` sheet |
| **Review before a learned answer is reused** | Answers the Support Agent learns in chat are saved as `Status: pending` and are not searchable until approved (`POST /api/faqs/{id}/approve`, or Approve on the Help center page); `DELETE` rejects one. Before saving, answers are screened: personal data, prompt-injection text, abuse, order and ticket numbers, email addresses and phone numbers are refused. `LEARNED_FAQ_REVIEW=false` uses answers at once. Answers added through `POST /api/faqs` (an operator) are approved. | [faq_service.py](app/services/faq_service.py) |
| **Escalation emails are retried** | A failed email leaves the ticket `queued` with the error and `next_attempt_at`. A background task (every `ESCALATION_RETRY_INTERVAL_S`, 60 s) retries due tickets with their files, waiting `ESCALATION_RETRY_BACKOFF_S` (60 s) and 4x longer after each failure (1, 4, 16, 64 min). After `ESCALATION_MAX_ATTEMPTS` (5) the ticket is `failed` and an error is logged for manual follow-up. Tickets saved while Gmail was off go out once it is set up, without using attempts. `POST /api/escalations/retry?force=true` runs it now. | [escalation_service.py](app/services/escalation_service.py) |
| **Metrics** | `GET /metrics` in the Prometheus text format: chat messages by engine, agent and outcome (answered, fallback, blocked), latency histogram, LLM tokens and calls, safety blocks by category, email results, order-action decisions, learned-answer outcomes, HTTP responses by status class; gauges for queued tickets, answers waiting for review and pending confirmations. Labels never carry message text or IDs. `/api/health` also reports the queue sizes. | [metrics.py](app/metrics.py) |

## Reliability and operations

These sit around the chat flow and don't change it:

- **Timeouts.** Each LLM call gives up after `OPENAI_TIMEOUT_S` (30 s) and a whole reply after `CHAT_TIMEOUT_S` (90 s). In `CHAT_ENGINE=auto` the keyword router then answers, so a stuck model call can't hang the chat. Before this, one e2e run waited 16.8 minutes on a single call.
- **Rate limits.** `POST /api/chat` and `POST /api/attachments` are limited per client IP (`RATE_LIMIT_CHAT_PER_MIN=20`, `RATE_LIMIT_UPLOADS_PER_MIN=10`; 0 = off). Over the limit: 429 with `Retry-After`.
- **Request ID and logs.** Every response has `X-Request-ID` (yours, or a new one). Each chat message writes one line: request ID, conversation, engine, route, tool, intent, safety category, whether the fallback answered, files, latency, tokens and LLM calls. The message text is never logged, because it may hold personal data. `LOG_LEVEL` sets the level.
- **Token usage.** Agent replies carry `usage` (prompt, completion and total tokens, LLM calls, summed over every agent turn); the UI shows it under "Behind the reply". It is counted per request (`app/agents/usage.py`, a context variable), not from the shared LLM client's running totals, so replies running at the same time stay separate.
- **Upload clean-up.** At startup, files never sent to support (no ticket) and older than `UPLOAD_RETENTION_HOURS` (48) are deleted. Files on a ticket are kept.
- **Downloads.** Attachments are served as downloads with `X-Content-Type-Options: nosniff`, so the browser never renders an uploaded file inline or guesses its type.
- **Optional moderation.** `SAFETY_MODERATION=true` adds OpenAI's moderation model after the rule-based gate (same refusal and log, rule `moderation:<category>`). It fails open: if the call errors or times out, the message goes through.
- **Old data folders.** Data files from before the 200-product catalog are brought up to date at startup, keeping their rows; dollar-priced sample orders and carts are rewritten in rupees.

**Before production** (this is a demo):
- There is one built-in customer and no login. A real store needs accounts (session or JWT) and every order, cart and ticket scoped to the signed-in user.
- Excel storage, chat memory and the rate-limit counters live in one process. Before running several workers, move them to a database (SQLite or Postgres) and a shared cache (Redis).

### Examples

```bash
curl -X POST localhost:8000/api/cart/items -H "Content-Type: application/json" -d '{"product_id":"P-3001","quantity":1}'
curl -X PUT  localhost:8000/api/orders/NV549870 -H "Content-Type: application/json" -d '{"status":"shipped"}'
curl -X DELETE localhost:8000/api/orders/NV549870
curl -X POST localhost:8000/api/chat -H "Content-Type: application/json" -d '{"conversation_id":"c1","message":"Where is order NV558721?"}'
curl localhost:8000/api/customer                                           # the demo customer
curl -X POST localhost:8000/api/attachments -F "file=@damaged.jpg" -F "conversation_id=c1"
curl "localhost:8000/api/catalog?q=headphones&in_stock=false"
```

## CrewAI agents (`POST /api/chat`)

```
safety gate ──► Managing Agent ──┬─► Order Agent   tools: get_order, list_my_orders, find_orders, place_order,
                   (router)      │                        update_shipping_address, cancel_order, delete_order,
                                 │                        view_cart, list_products (search), find_substitutes,
                                 │                        add_to_cart, set_cart_quantity, remove_from_cart
                                 └─► Support Agent tools: search_faqs, record_answer, show_escalation_form, escalate_to_human
```

- **Crew:** CrewAI 1.15.50 with three `Agent`s (role, goal, backstory = the prompt) on OpenAI, defined in [app/agents/crew/](app/agents/crew/) (`prompts.py`, `agents.py`, `flow.py`, `runlog.py`). Each agent turn is a `Crew` with one `Task` (the conversation and the new message). A CrewAI `Flow` (`SupportFlow`) runs the turns: `receive_message` → `route` (router) → `managing_turn` / `order_turn` / `support_turn` → `route` → … → `finish`.
- **Routing:** every message starts at the Managing Agent. It either answers small talk itself, or hands off by calling `transfer_to_order_agent` or `transfer_to_support_agent`. Transfer tools are CrewAI tools with `result_as_answer=True`, so the call ends that agent's turn and the flow's router starts the agent it named. The specialist calls its tools and writes the reply. If a request belongs to the other specialist, the specialist hands it over. The run stops at the first text reply (at most 6 agent turns per message). Agents have `allow_delegation=False` (routing is only through the transfer tools) and `cache=False` (a repeated "add it again" really adds again).
- **Earlier version:** the agents were first built with AutoGen 0.7.5 (a `Swarm` with handoffs). That code is kept on the git branch [`backup/autogen-implementation`](https://github.com/vigneshnanu90/buildaton-e-commerce-crew-ai-customer-support/tree/backup/autogen-implementation); the behaviour, prompts, tools and API response are the same.
- **Off-topic and follow-ups:** questions unrelated to shopping ("what's the capital of France?") are declined by the Managing Agent and never reach the FAQ knowledge base. Short follow-ups that ask for an action ("remove it", "cancel it") go back to the specialist of the previous turn.
- **Changes only through tools:** the Order Agent must call the tool for every cart or order change in that turn, resolves "it" from the conversation, and never says something was added, removed, cancelled or deleted unless a tool call succeeded. The Managing Agent never claims an action itself.
- **Tools:** the tools in [app/agents/tools/](app/agents/tools/) (`orders.py`, `cart.py`, `support.py`) call the same services as the REST routes. For example, `add_to_cart` appends to `cart.xlsx` exactly like `POST /api/cart/items`.
- **"My order":** for "where's my order?" with no ID or product, `list_my_orders` ranks the open orders (out for delivery, then shipped, …; ties: due soonest) and marks the first `furthest_along`. The agent answers about that order and only gives the count of the others, so the choice doesn't depend on the model comparing dates.
- **Order questions:** with an order ID the Order Agent calls `get_order`; without one it calls `find_orders`, which searches `orders.xlsx` by product, description, carrier, tracking number or payment method, filtered by order and payment status ("my headphones order", "orders on the way", "payment problems"). It answers from the row: status, ETA, product description, payment method and status, carrier and tracking number.
- **Stock and duplicates:** an out-of-stock error from `add_to_cart` / `place_order` carries substitutes, which become a products card; the Order Agent offers them and adds one only when the customer picks it. `show_escalation_form` checks for an open ticket on the same order first and returns it instead of a form; the Support Agent then gives that ticket number.
- **UI cards:** every tool call is written to a run log; [app/agents/runner.py](app/agents/runner.py) turns the tool results into the UI's cards (order, cart, FAQ, escalation, products). It fills `agent` and `tool`, which the UI uses for its "Behind the reply" trace. It also adds `route` (which agents took part) and `engine`.
- **Streaming (`POST /api/chat/stream`):** the same pipeline, reported as Server-Sent Events while it runs. Every agent turn, tool call and handoff is a `step` event (the UI's Live Route follows them), and the reply text arrives as `delta` events: the streaming LLM (`stream=True`) emits each chunk on CrewAI's event bus, and [app/agents/streaming.py](app/agents/streaming.py) passes it to the request whose agents made the call. The last event is `done` with the full `ChatResponse` (cards, route, usage), which replaces the streamed draft. The safety gate and attachment checks run before the stream starts, so a bad request is still a plain 404 / 422. The UI uses this endpoint; `POST /api/chat` is unchanged.
- **Memory:** the last 10 exchanges of each `conversation_id` are kept in memory and passed in as context. They're lost when the server restarts.

Enable it in `backend/.env`:

```
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4.1-mini        # default; any OpenAI chat model with tool calling
```

`CHAT_ENGINE` picks who answers chat messages:

| Value | Behaviour |
|---|---|
| `auto` (default) | Agents when `OPENAI_API_KEY` is set, otherwise the offline keyword router ([app/agents/rules_router.py](app/agents/rules_router.py)). If the LLM call fails, the error is logged and the keyword router answers instead. |
| `agents` | Agents only. Errors are returned as HTTP 500. |
| `rules` | Keyword router only. No LLM is called. |

Check which one is active at `GET /api/chat/engine`.

The tests in `tests/test_agents.py` run the real CrewAI agents, crews, flow, handoffs, tools and xlsx writes with `ScriptedLLM`, a CrewAI `BaseLLM` that replays scripted model replies (tool calls and texts), so they need no API key and cost nothing.

CrewAI's anonymous telemetry and trace upload are switched off in `app/agents/crew/__init__.py` (`CREWAI_DISABLE_TELEMETRY=true`, `CREWAI_TRACING_ENABLED=false`, unless set in the environment).

## MCP servers

[app/mcp_server.py](app/mcp_server.py) offers the same tool functions the agents call as two Model Context Protocol servers, built with the official `mcp` SDK (FastMCP). The tool names, descriptions and input schemas come from the functions themselves, so the MCP tools and the agents' tools can't drift apart.

| Server | Tools |
|---|---|
| `orders` | `get_order`, `list_my_orders`, `find_orders`, `place_order`, `update_shipping_address`, `cancel_order`, `delete_order`, `view_cart`, `list_products`, `find_substitutes`, `add_to_cart`, `set_cart_quantity`, `remove_from_cart` |
| `support` | `search_faqs` (hybrid RAG), `escalate_to_human` (ticket + Gmail through the Gmail MCP server) |

These tools are left out on purpose:
- **The transfer tools:** handoffs only make sense inside the crew.
- **`show_escalation_form`:** it's a form in NovaShop's own chat UI.
- **`record_answer`:** it writes to the FAQ knowledge base, which only the Support Agent's checked flow may do.

**Who the tools act for:** the demo customer, as in the API. This is a local demo, not authentication. Results are the same trimmed JSON the agents read.

**Running a server:**

```powershell
cd backend
python -m app.mcp_server orders                                    # stdio
python -m app.mcp_server support --transport streamable-http --port 8765
```

**Claude Desktop** (`claude_desktop_config.json`). Use the venv's Python and your own path. The server switches to `backend/` itself, so `.env` and `data/` are found:

```json
{
  "mcpServers": {
    "novashop-orders": {
      "command": "C:/path/to/backend/.venv/Scripts/python.exe",
      "args": ["-m", "app.mcp_server", "orders"],
      "env": { "PYTHONPATH": "C:/path/to/backend" }
    }
  }
}
```

**Tests:** [tests/test_mcp_server.py](tests/test_mcp_server.py) calls both servers through a real MCP client session. It checks:
- the tool lists and schemas;
- the tools act for the customer (their 16 orders; cart changes show in the API's cart);
- FAQ search and escalation;
- the `python -m app.mcp_server` command over stdio.

## FAQ knowledge base (RAG)

The Support Agent answers from a vector store, and adds answers to new questions to it.

```
data/faqs/*.md ──embed──► ChromaDB (data/vector_db) ◄── search_faqs(question) ── Support Agent
      ▲                                                                              │
      └──────────── learned_faq.md ◄── record_answer(based_on="general_knowledge") ──┘
```

- **Hybrid retrieval:** a BM25 keyword index over the same FAQs runs next to the vectors. Candidates from both are re-ranked by `cosine + RAG_BM25_WEIGHT × bm25 / best_bm25` (weight 0.07), so an exact name or number ("American Express", "$9.99") breaks a near tie without overriding a clear semantic match. `Faq.score` stays the cosine similarity, so the thresholds below keep their meaning. Reciprocal Rank Fusion was tried first and lowered hit@1 from 91.5% to 74.5% here; it stays available as `RAG_RETRIEVAL=hybrid_rrf` for comparison. Numbers: [eval/RESULTS.md](eval/RESULTS.md).
- **One shared index:** REST routes and agent tools use the same `FaqVectorStore` per data folder and embedder. It re-syncs only when an FAQ document changes (file size and modification time), so a learned answer or a hand edit is visible to every caller at once, and a search doesn't re-read every document.
- **Why vectors, not a knowledge graph:** FAQs are independent question/answer pairs with no entities or relations to traverse. The hard part is matching wording ("money back" ~ "refund"), which is what embeddings do well.
- **Source of truth:** the Markdown documents. Each FAQ gets two vectors, the question alone and question + answer; a search keeps the best score per FAQ. The index syncs by content hash, so editing a document re-embeds only what changed.
- **Embeddings:** `text-embedding-3-small` when `OPENAI_API_KEY` is set, otherwise an offline hashing embedder (word overlap only; used in tests). Each has its own thresholds; for OpenAI: strong match >= 0.60, related >= 0.40, duplicate question >= 0.78.
- **Agent flow:** for every question the Support Agent calls `search_faqs` (returns the matches, a `strong`/`weak`/`none` verdict and a next step), then `record_answer` saying what its answer is based on:
  - `faq`: answered from a match; nothing is saved.
  - `general_knowledge`: a general shopping answer with no invented NovaShop facts; it is screened (no personal data, order numbers or injection text) and appended to `learned_faq.md` as *pending*. Once approved it is embedded, so the next customer gets it from the vector store. Equivalent questions aren't saved twice, pending or approved.
  - `unknown`: it needs a store fact the agent doesn't have; nothing is saved and the escalation form is shown.
  - `off_topic`: not about shopping or the store at all; nothing is saved and the agent says what it can help with.
- **In the UI:** the chat shows a "Retrieved from the knowledge base · N% match" card (with "Learned from chat" for learned answers) or a "New answer saved for review" card, and the "Behind the reply" panel shows the RAG step. The FAQ page has the review queue (Approve / Reject), lists approved learned answers first and shows the index stats.
- **Settings:** `RAG_RETRIEVAL` (`hybrid` · `dense` · `hybrid_rrf`), `RAG_TOP_K` (3 FAQs per agent search), `RAG_BM25_WEIGHT`, `OPENAI_EMBEDDING_MODEL`; agents: `OPENAI_MODEL`, `OPENAI_TEMPERATURE`, `AGENT_MAX_TURNS`, `AGENT_MAX_ITER`, `FAST_ROUTING` (obvious order / support messages skip the Managing Agent's LLM call, see `app/agents/fast_route.py`), `AGENT_WARMUP` (load CrewAI at startup). All are read from the environment or `backend/.env` (see [.env.example](.env.example)). `.env` is also loaded into the process environment, so library variables such as `CREWAI_TRACING_ENABLED` work there too.
- Approve a pending answer with `POST /api/faqs/{id}/approve`; delete a wrong one with `DELETE /api/faqs/{id}` (or edit `learned_faq.md`). `python scripts/seed_data.py --reset` restores the sample FAQs and removes learned ones.

## RAG evaluation

[eval/run_eval.py](eval/run_eval.py) scores the knowledge base on a labelled set ([eval/faq_questions.json](eval/faq_questions.json): 31 paraphrased questions, 16 exact-term questions, 8 questions the FAQs can't answer) and writes [eval/RESULTS.md](eval/RESULTS.md) plus raw JSON in `eval/results/`.

```powershell
.venv\Scripts\python -m eval.run_eval                  # retrieval: hit@1, hit@3, MRR@10, verdicts for dense / BM25 / RRF / hybrid
pip install -r requirements-eval.txt                    # RAGAS, only needed for the next line
.venv\Scripts\python -m eval.run_eval --faithfulness   # + real agent replies scored with RAGAS Faithfulness
```

It runs on a temp copy of the sample data (backend/data is never touched) and uses the embeddings and models from `.env`. The faithfulness part sends every question to the real CrewAI agents and scores each FAQ-based reply against the FAQs the Support Agent retrieved.

## End-to-end tests

The Playwright suite in [../e2e](../e2e/) tests this API end to end: 63 API cases (every route, 400 / 404 / 409 / 413 / 415 / 422, CORS, the customer, uploads, the safety gate) and 38 agent cases that send real messages to `POST /api/chat` on OpenAI, plus 38 UI cases. Each case checks the agent route, the tool, the cards, and the rows in `orders.xlsx`, `cart.xlsx` and `escalations.xlsx` read straight from disk. Results: [TEST_REPORT.md](../TEST_REPORT.md).

How it runs this backend (see `e2e/playwright.config.ts`):

- `python scripts/seed_data.py --reset`, then `uvicorn app.main:app --port 8100`, with `DATA_DIR=e2e/.data`, so `data/` and a server on port 8000 are not touched.
- `CHAT_ENGINE=agents` (the keyword fallback never answers silently), `CORS_ORIGINS=http://localhost:3100` (the test UI), and empty `GMAIL_USER` / `GMAIL_APP_PASSWORD` / `SUPPORT_INBOX`, so tickets are stored as `queued` and no email is sent.
- Before every test the suite runs `seed_data.py --reset` with the same `DATA_DIR`; the running server picks up the files on the next request. The `OPENAI_API_KEY` comes from `backend/.env` locally, and from the repository secret in the manual GitHub workflow [Live E2E (OpenAI)](../.github/workflows/live-e2e.yml).

Defects the suite found in the agents, now fixed (details in the report):

| ID | Defect | Fix |
|---|---|---|
| DEF-01 | An off-topic question was saved to the FAQ knowledge base as a learned answer | Managing Agent declines off-topic questions; `record_answer` has an `off_topic` basis that is never saved; unit test `test_off_topic_answer_is_not_saved` |
| DEF-02 | After "add a yoga mat", "remove it again" could get "removed" in the reply with no tool call, leaving the row in `cart.xlsx` | Prompt rules in [app/agents/crew/prompts.py](app/agents/crew/prompts.py): every change through a tool in that turn, follow-ups go to the previous specialist, no claimed actions without a tool; 12/12 correct when re-measured |

Run it from the repo root: `cd e2e && npm install && npx playwright install chromium && npx playwright test` (`--project=api` for the API cases only: no chat-model calls, only embeddings for the FAQ searches; the UI build still starts, because Playwright starts every configured server). A full run makes about 45 chat calls and takes about 8 minutes.

## Gmail escalation (Gmail MCP server)

Escalation emails are sent through a **Gmail MCP server**. The backend is the MCP client: for each ticket
[app/services/gmail_mcp.py](app/services/gmail_mcp.py) starts the server over stdio (`GMAIL_MCP_COMMAND`), checks
that it offers the `send_email` tool (`GMAIL_MCP_TOOL`) and calls it with
`{to: [inbox], subject: "[ESC-…] …", body, attachments: [absolute file paths]}`. The server holds the Google sign-in
(OAuth), so no Google password or token is stored in this app. The email goes to `SUPPORT_INBOX` (or `GMAIL_USER`
when that is empty), from the Google account you authorised.

**Set it up once** (needs Node.js 22+):

1. In Google Cloud Console create a project, enable the **Gmail API**, and create an **OAuth client ID** of type
   *Desktop app*. Download its JSON as `gcp-oauth.keys.json` and put it in `~/.gmail-mcp/`.
2. Sign in once with only the send permission:
   ```powershell
   npx -y @olaservo/server-gmail-autoauth-mcp auth --scopes=gmail.send
   ```
   A browser window opens; the token is saved to `~/.gmail-mcp/credentials.json`.
3. In `backend/.env` set the inbox that receives escalations: `SUPPORT_INBOX=support@yourdomain.com` (or keep
   `GMAIL_USER`). `GMAIL_TRANSPORT=mcp` is the default.
4. Restart the API. `GET /api/health` shows `"gmail": "on (mcp)"`.

The default server is the community package
[@olaservo/server-gmail-autoauth-mcp](https://github.com/olaservo/server-gmail-mcp) (MIT). Read its code before you
give it access to your mailbox. Any Gmail MCP server with a `send_email(to, subject, body, attachments)` tool works:
set `GMAIL_MCP_COMMAND` to its start command (use forward slashes in paths) and `GMAIL_MCP_TOOL` if the name differs.
The app sets `GMAIL_ENABLE_WRITE_TOOLS=true` for the server, because the default one hides `send_email` without it.

- A new server process runs for each email and exits after it (`GMAIL_MCP_TIMEOUT_S`, 60 s), so nothing stays running.
- If the server can't start, has no `send_email` tool, reports an error (for example a missing `gmail.send` scope) or
  times out, the ticket is still saved with status `queued` and the reason in the `error` column of
  `escalations.xlsx`. The UI's confirmation card says the email couldn't be sent instead of claiming it was.
- Without an inbox (`SUPPORT_INBOX` and `GMAIL_USER` empty) no email is attempted and tickets are `queued`.
- Tests: [tests/test_gmail_mcp.py](tests/test_gmail_mcp.py) runs a stand-in Gmail MCP server
  ([tests/fake_gmail_mcp.py](tests/fake_gmail_mcp.py)) over real stdio and checks the email, the attached file
  paths, the agent's `escalate_to_human`, and the queued fallbacks.

**SMTP instead of MCP.** `GMAIL_TRANSPORT=smtp` sends straight to smtp.gmail.com with `GMAIL_USER` and
`GMAIL_APP_PASSWORD`, a Google App password (16 letters, created at https://myaccount.google.com/apppasswords, needs
2-Step Verification; spaces are removed before login). Your normal password won't work: Gmail closes the connection
at login. On startup the API warns if the app password looks wrong.

## Using it from the UI

Create `frontend/.env.local` with:

```
NEXT_PUBLIC_USE_MOCK=false
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

Then restart `npm run dev`.
