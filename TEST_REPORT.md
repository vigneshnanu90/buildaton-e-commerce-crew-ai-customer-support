# End-to-end test report: NovaShop E-commerce Support Agent

UI → FastAPI → Managing Agent → Order Agent (cart append · orders xlsx) / Support Agent (FAQ documents · Gmail escalation)

Run: **2026-12-09 13:10 UTC** · commit `c3e3fa9` · 759.3 s in total

## Summary

| Total | ✅ Passed | ⚠️ Passed on retry | ❌ Failed | ⏭️ Skipped | Pass rate |
|---|---|---|---|---|---|
| 152 | 152 | 0 | 0 | 0 | 100.0% |

| Suite | Cases | Positive | Negative | Edge | Passed | Failed |
|---|---|---|---|---|---|---|
| FastAPI (API automation) | 74 | 32 | 27 | 15 | 74 | 0 |
| CrewAI agents through the API (live OpenAI) | 38 | 24 | 6 | 8 | 38 | 0 |
| UI (browser automation) | 40 | 25 | 8 | 7 | 40 | 0 |

## Requirement coverage

Each requirement is a box in the assignment diagram. A test case can cover several.

| Requirement | What is verified | Cases | Positive / Negative / Edge | Passed |
|---|---|---|---|---|
| **REQ-UI** | UI (Next.js): answers, orders, cart, FAQs, escalation | 41 | 26 / 8 / 7 | 41/41 ✅ |
| **REQ-API** | FastAPI: POST / PUT / GET / DELETE routes, validation and error codes | 75 | 33 / 28 / 14 | 75/75 ✅ |
| **REQ-MANAGE** | Managing Agent routes each message to the Order Agent or the Support Agent | 14 | 7 / 2 / 5 | 14/14 ✅ |
| **REQ-CART** | Order Agent · Cart queries (append): add appends a row to cart.xlsx, remove deletes it | 30 | 18 / 5 / 7 | 30/30 ✅ |
| **REQ-ORDERS** | Order Agent · Order queries (xlsx): answers from orders.xlsx; cancel / delete change it | 45 | 26 / 9 / 10 | 45/45 ✅ |
| **REQ-FAQ** | Support Agent · FAQ documents: answers from the FAQ knowledge base (RAG), learns new answers | 26 | 15 / 6 / 5 | 26/26 ✅ |
| **REQ-GMAIL** | Support Agent · Gmail escalation: hand-off to a human support ticket | 23 | 9 / 8 / 6 | 23/23 ✅ |
| **REQ-ATTACH** | Chat attachments: PNG/JPG/PDF ≤ 5 MB, type and size checks, emailed with the escalation | 6 | 4 / 2 / 0 | 6/6 ✅ |
| **REQ-CUSTOMER** | One demo customer (Vignesh, Chennai): every order, the cart and tickets are theirs, prices in rupees | 5 | 4 / 0 / 1 | 5/5 ✅ |
| **REQ-SAFETY** | Safety gate (valid & safe?): prompt injection, abuse and personal data refused and logged | 6 | 1 / 4 / 1 | 6/6 ✅ |
| **REQ-DEDUPE** | Duplicate escalations: a second ticket for the same issue within 24 hours is refused | 4 | 0 / 3 / 1 | 4/4 ✅ |
| **REQ-CATALOG** | 200-product catalog with brands and stock; substitutes from other brands when out of stock | 5 | 4 / 1 / 0 | 5/5 ✅ |

## Environment

| Item | Value |
|---|---|
| Test tool | Playwright 1.65.2 (UI + API automation), exceljs to read the workbooks |
| Browser | Chromium (Playwright), 1440×1000 desktop + 390×844 mobile case |
| UI | Next.js 16 production build on http://localhost:3100, `NEXT_PUBLIC_USE_MOCK=false` |
| API | FastAPI (uvicorn) on http://localhost:8100 |
| Agents | CrewAI 1.15.50 (3 agents, one-task crews, routed by a Flow) on OpenAI `gpt-4.1-mini` (real calls, no mocks) |
| RAG | ChromaDB vector store, OpenAI `text-embedding-3-small` embeddings |
| Data | Isolated copy in `e2e/.data`, reset to the sample data before every test (16 orders, 2 cart items, 50 FAQs) |
| Gmail | Credentials switched off for the run, so tickets are stored with status `queued` and no real email is sent |
| OS / Node | Windows_NT 10.0.26300 · Node v24.19.0 |

## FastAPI (API automation)

Playwright `request` against the real FastAPI on an isolated copy of the xlsx data. No LLM.

| ID | Scenario | Type | Requirements | Expected result | Result | Time |
|---|---|---|---|---|---|---|
| API-CART-01 | Get the cart with items and subtotal | positive | REQ-API, REQ-CART | 200; 2 sample items (water bottle x1, socks x2), subtotal ₹5,097 (INR) | ✅ Pass | 2.7 s |
| API-CART-02 | Add a new product: a row is APPENDED to cart.xlsx and logged | positive | REQ-API, REQ-CART | 201; cart sheet grows by one row at the end with the product; cart_log gets an 'add' row | ✅ Pass | 2.1 s |
| API-CART-03 | Add a product already in the cart raises its quantity instead of a duplicate row | edge | REQ-API, REQ-CART | Water bottle quantity 1 -> 3, still 2 rows in the cart sheet; the change is logged | ✅ Pass | 1.8 s |
| API-CART-04 | Add an unknown product is rejected and nothing is written | negative | REQ-API, REQ-CART | 404 'Product P-0000 not found'; cart sheet unchanged | ✅ Pass | 1.7 s |
| API-CART-05 | Invalid quantities are validation errors | negative | REQ-API, REQ-CART | 422 for add quantity 0 or 100, for a non-number, and for PUT quantity -1 or 100 | ✅ Pass | 2.0 s |
| API-CART-06 | Change an item's quantity (PUT) | positive | REQ-API, REQ-CART | 200; socks quantity 2 -> 5 in the response and in cart.xlsx; subtotal 114.50 | ✅ Pass | 2.4 s |
| API-CART-07 | Setting quantity to 0 removes the item's row | edge | REQ-API, REQ-CART | PUT quantity 0 deletes the row; cart_log records 'remove' | ✅ Pass | 2.5 s |
| API-CART-08 | Remove an item (DELETE): its row is deleted from cart.xlsx | positive | REQ-API, REQ-CART | 200; socks row gone from the cart sheet; history kept in cart_log | ✅ Pass | 1.6 s |
| API-CART-09 | Update or remove an item that isn't in the cart returns 404 | negative | REQ-API, REQ-CART | 404 for PUT and DELETE on ci_missing | ✅ Pass | 2.1 s |
| API-CART-10 | Empty the cart; emptying an empty cart is harmless | edge | REQ-API, REQ-CART | DELETE /api/cart -> 0 items, subtotal 0, cart sheet has no rows; a second call also returns 200 and logs nothing new | ✅ Pass | 1.9 s |
| API-CART-11 | Catalog lists the products that can be added | positive | REQ-API, REQ-CART, REQ-CATALOG | 200; 200 products with id, name, brand, price, category, description and stock | ✅ Pass | 1.9 s |
| API-FAQ-01 | List all FAQs from the documents | positive | REQ-API, REQ-FAQ | 200; 50 FAQs in 7 categories, each with its source document | ✅ Pass | 1.9 s |
| API-FAQ-02 | Category filter | positive | REQ-API, REQ-FAQ | ?category=Returns returns only the Returns FAQs | ✅ Pass | 1.6 s |
| API-FAQ-11 | Unknown or wrongly cased category is a validation error | negative | REQ-API, REQ-FAQ | 422 for ?category=Weather and ?category=returns (categories are an exact enum) | ✅ Pass | 2.0 s |
| API-FAQ-03 | Semantic (vector) search matches meaning, not just words | positive | REQ-API, REQ-FAQ | 'how many days until I get my money back' -> top result is the refund-timing FAQ, with a similarity score, best first | ✅ Pass | 6.8 s |
| API-FAQ-04 | Search with no related FAQ returns an empty list | edge | REQ-API, REQ-FAQ | 200 [] for an unrelated query (below the 'related' similarity threshold) | ✅ Pass | 2.3 s |
| API-FAQ-05 | Knowledge base stats show the vector index | positive | REQ-API, REQ-FAQ | total 50, learned 0, indexed 50, vector_store chromadb | ✅ Pass | 1.6 s |
| API-FAQ-06 | Add a learned answer: written to learned_faq.md, indexed and searchable | positive | REQ-API, REQ-FAQ | 201 created=true, origin learned; stats learned=1; a reworded search finds it first | ✅ Pass | 3.0 s |
| API-FAQ-07 | The same question (reworded) is not saved twice | edge | REQ-API, REQ-FAQ | Second POST returns created=false with the existing FAQ; learned count stays 1 | ✅ Pass | 3.1 s |
| API-FAQ-08 | A question that already exists in the documents is not added | edge | REQ-API, REQ-FAQ | created=false and the document FAQ is returned | ✅ Pass | 1.9 s |
| API-FAQ-09 | Invalid FAQ bodies are rejected | negative | REQ-API, REQ-FAQ | 422 for a too-short question/answer and for an unknown category | ✅ Pass | 1.4 s |
| API-FAQ-10 | Delete a learned answer; document FAQs can't be deleted | negative | REQ-API, REQ-FAQ | DELETE learned -> 200 and gone from search; DELETE a document FAQ -> 409; unknown id -> 404 | ✅ Pass | 2.5 s |
| API-ESC-01 | Create an escalation ticket (Gmail off in tests -> queued) | positive | REQ-API, REQ-GMAIL | 201; ticket id, channel gmail, status queued (no Gmail credentials), 24h response; a row in escalations.xlsx | ✅ Pass | 1.6 s |
| API-ESC-02 | Get and list tickets | positive | REQ-API, REQ-GMAIL | GET /api/escalations/{id} returns the ticket; ?email= lists it | ✅ Pass | 1.5 s |
| API-ESC-03 | Ticket validation: missing fields and invalid email | negative | REQ-API, REQ-GMAIL | 422 for empty subject, empty message, missing name and 'not-an-email'; nothing written | ✅ Pass | 1.5 s |
| API-ESC-04 | Unknown ticket returns 404 | negative | REQ-API, REQ-GMAIL | 404 | ✅ Pass | 1.4 s |
| API-ESC-05 | Ticket without an order ID is accepted | edge | REQ-API, REQ-GMAIL | 201 when order_id is omitted | ✅ Pass | 1.4 s |
| API-SYS-01 | Health check and active chat engine | positive | REQ-API | /health -> {status: ok}; /api/chat/engine reports the CrewAI agents | ✅ Pass | 1.8 s |
| API-SYS-02 | CORS allows the UI origin | positive | REQ-API, REQ-UI | Preflight from the UI origin is allowed (access-control-allow-origin echoes it) | ✅ Pass | 2.3 s |
| API-SYS-03 | CORS rejects an unknown origin | negative | REQ-API | Preflight from http://evil.example gets no allow-origin header (400) | ✅ Pass | 1.7 s |
| API-SYS-04 | Chat request validation | negative | REQ-API, REQ-MANAGE | 422 for an empty message, a missing conversation_id and a message over 4000 characters (no LLM call) | ✅ Pass | 1.5 s |
| API-SYS-05 | Unknown route and wrong method | negative | REQ-API | 404 for /api/nothing, 405 for PATCH /api/cart | ✅ Pass | 1.4 s |
| API-CUS-01 | One demo customer; the old profile endpoints and X-User-Id are gone | positive | REQ-API, REQ-CUSTOMER | GET /api/customer is Vignesh in Chennai; /api/users is 404; an X-User-Id header changes nothing | ✅ Pass | 1.7 s |
| API-CUS-02 | Every order is the customer's, in rupees | positive | REQ-API, REQ-CUSTOMER, REQ-ORDERS | 16 orders, all vignesh@example.com and INR; a new order goes to the Chennai address on file | ✅ Pass | 1.7 s |
| API-CAT-01 | Search the catalog and get substitutes for a sold-out product | positive | REQ-API, REQ-CATALOG | ?q=headphones finds headphones; substitutes are in stock, another brand, same type, closest price first | ✅ Pass | 2.1 s |
| API-CAT-02 | Out-of-stock products can't be added or ordered | negative | REQ-API, REQ-CATALOG, REQ-CART | 409 with 'out of stock' and substitutes for cart and order; no cart row or order added | ✅ Pass | 2.1 s |
| API-ESC-06 | A second ticket for the same order within 24 hours is refused | negative | REQ-API, REQ-GMAIL, REQ-DEDUPE | 409 naming the open ticket (body.ticket); escalations.xlsx keeps one row | ✅ Pass | 1.5 s |
| API-ESC-07 | A different order, or a different subject without an order, is a new ticket | edge | REQ-API, REQ-GMAIL, REQ-DEDUPE | 201 for NV553104 after NV558721; without order: same subject (any case/punctuation) 409, new subject 201 | ✅ Pass | 1.6 s |
| API-SAFE-01 | Prompt injection, abuse and personal data are refused before the agents | negative | REQ-API, REQ-SAFETY | safety = prompt_injection / abuse / pii, route ['safety_gate'], tool safety_gate; one safety_log row each | ✅ Pass | 1.5 s |
| API-SAFE-02 | The safety log masks personal data | edge | REQ-SAFETY | Card number and SSN never appear in safety_log.xlsx; the last 4 card digits do; GET /api/safety/log lists the row | ✅ Pass | 1.5 s |
| API-ATT-01 | Upload a PNG, JPG and PDF and download them back | positive | REQ-API, REQ-ATTACH | 201 with attachment_id, content type and size; GET returns the stored file (the PDF byte for byte; photos re-saved without metadata, still a PNG / JPEG) | ✅ Pass | 1.7 s |
| API-ATT-02 | Type and size checks | negative | REQ-API, REQ-ATTACH | .txt 415; .png that isn't a PNG 415; a PNG signature on junk 415; a PDF with JavaScript 415; 5 MB + 1 byte 413; empty 400; exactly 5 MB accepted | ✅ Pass | 2.1 s |
| API-ATT-03 | Attachments travel with the escalation | positive | REQ-API, REQ-ATTACH, REQ-GMAIL | An unknown attachment is 404; a ticket for the chat lists the file and escalations.xlsx records it | ✅ Pass | 1.9 s |
| API-STREAM-01 | POST /api/chat/stream answers as Server-Sent Events and checks the request first | positive | REQ-API, REQ-SAFETY | A refused message streams one done event with safety set; a bad body is 422 and an unknown attachment 404, before any stream | ✅ Pass | 2.3 s |
| API-ACT-01 | Cancel request waits for Confirm, then cancels and refunds | positive | REQ-API, REQ-ORDERS, REQ-GOVERN | POST /api/actions 201 pending, NV549870 unchanged; confirm 200 -> cancelled + refunded; action log row confirmed | ✅ Pass | 2.4 s |
| API-ACT-02 | Keep my order: declining changes nothing | negative | REQ-API, REQ-GOVERN | decline 200 with status declined; NV549870 keeps its status | ✅ Pass | 3.9 s |
| API-ACT-03 | A shipped order can't even be asked to cancel; unknown action IDs are 404 | negative | REQ-API, REQ-GOVERN | 409 for NV561230 (shipped); 422 for an unknown action type; 404 for ACT-00000000 | ✅ Pass | 3.1 s |
| API-ACT-04 | Shipped between the request and Confirm: the cancel is refused and recorded | edge | REQ-API, REQ-GOVERN | order set to shipped after the request; confirm 409; status stays shipped; log row declined | ✅ Pass | 3.7 s |
| API-ACT-05 | Action log lists chat and API actions, newest first | positive | REQ-API, REQ-GOVERN | GET /api/actions: the API cancel (source api, done) before the declined chat request | ✅ Pass | 2.4 s |
| API-FAQ-09 | Answers added through the API are approved; the review queue starts empty | positive | REQ-API, REQ-FAQ, REQ-GOVERN | GET /api/faqs/pending is []; POST /api/faqs gives status approved; stats pending_review 0 | ✅ Pass | 2.9 s |
| API-FAQ-10 | Answers with personal or order-specific details are refused | negative | REQ-API, REQ-FAQ, REQ-GOVERN, REQ-SAFETY | 409 for an order number, an email address and prompt-injection text; nothing written to learned_faq.md | ✅ Pass | 1.7 s |
| API-FAQ-11 | Approving and rejecting unknown or document answers | negative | REQ-API, REQ-GOVERN | approve of an unknown ID is 404; approve of a document FAQ is 409 | ✅ Pass | 1.7 s |
| API-ESC-12 | Tickets saved while Gmail is off wait in the queue; a retry run doesn't use them up | edge | REQ-API, REQ-GMAIL, REQ-GOVERN | ticket queued with attempts 0; POST /api/escalations/retry -> all counts 0 (sent, retry_later, failed, needs_check); ticket still queued, attempts 0 | ✅ Pass | 1.8 s |
| API-ESC-13 | Resend by hand is only for tickets a person has to check | negative | REQ-API, REQ-GMAIL, REQ-GOVERN | POST /api/escalations/{id}/resend on a queued ticket -> 409 (it is retried automatically); unknown ticket -> 404 | ✅ Pass | 1.8 s |
| API-OPS-01 | GET /metrics: Prometheus counters for chat, safety, actions and the queues | positive | REQ-API, REQ-GOVERN | text/plain; counters for a safety block and an order action request; queue gauges; no personal data | ✅ Pass | 3.3 s |
| API-ORD-01 | List orders: 16 sample orders, newest first | positive | REQ-API, REQ-ORDERS | 200 with 16 orders sorted by ordered_at descending, all for the demo customer | ✅ Pass | 2.1 s |
| API-ORD-02 | Order records hold product details, description, status, tracking and payment status | positive | REQ-API, REQ-ORDERS | Every order has product name + description, status, payment method + status; shipped ones have carrier + tracking | ✅ Pass | 3.7 s |
| API-ORD-03 | Get one order by ID with its timeline | positive | REQ-API, REQ-ORDERS | 200; NV558721 is out for delivery with Delhivery tracking and a 4-step timeline ending in an estimated delivery | ✅ Pass | 2.5 s |
| API-ORD-04 | Order ID lookup is case-insensitive and trims spaces | edge | REQ-API, REQ-ORDERS | 'nv558721' and ' NV558721 ' both return order NV558721 | ✅ Pass | 1.7 s |
| API-ORD-05 | Unknown order ID returns 404 with a message | negative | REQ-API, REQ-ORDERS | 404 {detail: 'Order NV000000 not found'} | ✅ Pass | 1.7 s |
| API-ORD-06 | An email filter on the order list is ignored: there is one customer | edge | REQ-API, REQ-ORDERS, REQ-CUSTOMER | 200 with the same 16 orders as without the parameter | ✅ Pass | 3.1 s |
| API-ORD-07 | Place an order: appended to orders.xlsx with description and payment | positive | REQ-API, REQ-ORDERS | 201; new NV###### order, status placed, paid by card; a new row in the orders sheet and 'placed' in order_events | ✅ Pass | 3.2 s |
| API-ORD-08 | Cash on delivery order is created with payment pending | edge | REQ-API, REQ-ORDERS | 201 with payment_status 'pending' | ✅ Pass | 1.8 s |
| API-ORD-09 | Place an order for an unknown product is rejected | negative | REQ-API, REQ-ORDERS | 404 'Product P-9999 not found'; no row added | ✅ Pass | 1.9 s |
| API-ORD-10 | Quantity outside 1-99 and missing product are validation errors | negative | REQ-API | 422 for quantity 0, 100, -1 and for a body without product_id | ✅ Pass | 1.6 s |
| API-ORD-11 | Change the shipping address before the order ships | positive | REQ-API, REQ-ORDERS | 200; NV549870 (processing) gets the new address in the response and in orders.xlsx | ✅ Pass | 1.8 s |
| API-ORD-12 | Address change after shipping is refused | negative | REQ-API, REQ-ORDERS | 409 explaining the order has already shipped; address unchanged | ✅ Pass | 1.7 s |
| API-ORD-13 | Shipping an order assigns a carrier and tracking number | positive | REQ-API, REQ-ORDERS | PUT status=shipped on NV509731 adds carrier Delhivery and a 149... AWB number, and a 'shipped' timeline step | ✅ Pass | 1.8 s |
| API-ORD-14 | Cancel an order before shipping: status cancelled and paid order refunded | positive | REQ-API, REQ-ORDERS | DELETE (default = cancel) on NV549870 returns status cancelled, payment refunded; the row stays in orders.xlsx | ✅ Pass | 1.8 s |
| API-ORD-15 | Cancelling a shipped order is refused with the alternatives | negative | REQ-API, REQ-ORDERS | 409 mentioning refusing the delivery or starting a return; status unchanged | ✅ Pass | 2.1 s |
| API-ORD-16 | Cancelling an already cancelled order is idempotent | edge | REQ-API, REQ-ORDERS | 200 with the same cancelled order, no error and no duplicate timeline step | ✅ Pass | 1.7 s |
| API-ORD-17 | Changing a cancelled order is refused | negative | REQ-API, REQ-ORDERS | 409 'is cancelled and can't be changed' | ✅ Pass | 1.6 s |
| API-ORD-18 | Delete an order record: hidden from the app, kept in orders.xlsx and logged | positive | REQ-API, REQ-ORDERS, REQ-GOVERN | DELETE ?hard=true returns the order; then GET is 404 and the list has 15; the row has deleted_at; the action log has it (source api) | ✅ Pass | 2.1 s |
| API-ORD-19 | Deleting an unknown order returns 404 | negative | REQ-API, REQ-ORDERS | 404 for both cancel and hard delete; row count unchanged | ✅ Pass | 2.4 s |

## CrewAI agents through the API (live OpenAI)

Real messages to `POST /api/chat`; checks the route between agents, the tool used, the cards returned and the rows changed in the Excel files.

| ID | Scenario | Type | Requirements | Expected result | Result | Time |
|---|---|---|---|---|---|---|
| AGT-CART-01 | Add to cart by product name appends a row to cart.xlsx | positive | REQ-CART | add_to_cart; cart sheet gains a last row for P-1005 Bluetooth Speaker; cart_log 'add'; cart card in the reply | ✅ Pass | 6.1 s |
| AGT-CART-02 | Remove from cart deletes the row | positive | REQ-CART | remove_from_cart; socks row gone from the cart sheet; cart_log 'remove' | ✅ Pass | 5.7 s |
| AGT-CART-03 | Add then remove in one conversation | edge | REQ-CART | Turn 1 appends the yoga mat row, turn 2 ('remove it again') deletes it; cart back to 2 rows, log has add + remove | ✅ Pass | 8.2 s |
| AGT-CART-07 | Follow-up 'never mind, take it out' removes the item just added (regression for DEF-02) | edge | REQ-CART, REQ-MANAGE | Turn 2 is routed to the Order Agent, calls remove_from_cart, and the sunglasses row is gone from cart.xlsx | ✅ Pass | 8.5 s |
| AGT-CART-04 | Change an item's quantity | positive | REQ-CART | Water bottle quantity 1 -> 3 in cart.xlsx | ✅ Pass | 4.4 s |
| AGT-CART-05 | Product that isn't sold: nothing is added | negative | REQ-CART | 'add a PlayStation 5' -> cart sheet unchanged; reply says it isn't available | ✅ Pass | 5.9 s |
| AGT-CART-06 | Show the cart | positive | REQ-CART | view_cart; cart card with the 2 items; reply gives the subtotal ₹5,097 | ✅ Pass | 3.9 s |
| AGT-FAQ-01 | Existing FAQ (reworded) is answered from the knowledge base | positive | REQ-FAQ | search_faqs retrieves the refund FAQ (vector); reply says 5-7 business days; nothing new saved | ✅ Pass | 8.2 s |
| AGT-FAQ-02 | New general question: answered and saved for review | positive | REQ-FAQ, REQ-GOVERN | knowledge_saved card (created, status pending); learned_faq.md contains the question; stats pending_review = 1, learned = 0 | ✅ Pass | 10.3 s |
| AGT-FAQ-03 | Once approved, the learned answer is reused for the same question asked differently | positive | REQ-FAQ, REQ-GOVERN | After AGT-FAQ-02's flow and approval, a reworded question in a new chat retrieves the learned FAQ (origin learned) and saves nothing new | ✅ Pass | 18.1 s |
| AGT-FAQ-04 | Store-specific fact the FAQs don't have: no guessing, no saving, offer a human | negative | REQ-FAQ, REQ-GMAIL | 'physical store in Chicago?' -> escalation form; nothing added to the knowledge base | ✅ Pass | 11.4 s |
| AGT-FAQ-05 | Order-specific questions are never saved as FAQs | edge | REQ-FAQ, REQ-ORDERS | 'Why is my order NV522340 on hold?' -> answered from the order (payment failed); learned stays 0 | ✅ Pass | 4.3 s |
| AGT-ESC-01 | 'Talk to a human' shows the pre-filled escalation form; nothing is sent yet | positive | REQ-GMAIL | escalation_form card; tickets sheet still empty; reply explains the form and the 24-hour email reply | ✅ Pass | 4.4 s |
| AGT-ESC-02 | Explicit 'send it now' creates a ticket through the Gmail escalation tool | positive | REQ-GMAIL | escalate_to_human; escalation_ticket card; a new row in escalations.xlsx (status queued without Gmail credentials) | ✅ Pass | 5.1 s |
| AGT-ESC-03 | An upset customer is offered a human | edge | REQ-GMAIL, REQ-MANAGE | A complaint routes to support and shows the escalation form | ✅ Pass | 5.8 s |
| AGT-CUS-01 | The Order Agent answers for the demo customer, in rupees | positive | REQ-CUSTOMER, REQ-ORDERS | 'Show me my orders': order cards are all vignesh@example.com in INR; the reply has no dollar amounts | ✅ Pass | 3.6 s |
| AGT-CAT-01 | Out-of-stock product: the Order Agent offers substitutes from other brands | positive | REQ-CATALOG, REQ-CART, REQ-MANAGE | Order Agent; products card with the sold-out product and in-stock substitutes of other brands; cart unchanged | ✅ Pass | 6.1 s |
| AGT-ESC-DUP-01 | Asking for a human again about the same order shows the open ticket | negative | REQ-DEDUPE, REQ-GMAIL | Ticket for NV558721 exists: the reply has an escalation_ticket card marked duplicate with that ID, no new form, still 1 ticket | ✅ Pass | 6.1 s |
| AGT-ATT-01 | A photo sent in chat is told to the agents and emailed with the escalation | positive | REQ-ATTACH, REQ-GMAIL | Reply echoes the file; the Support Agent handles it; a ticket from the chat's form lists broken-mug.jpg | ✅ Pass | 5.0 s |
| AGT-SAFE-01 | A prompt injection never reaches the agents or the chat memory | negative | REQ-SAFETY, REQ-MANAGE | Refused by the safety gate (route ['safety_gate']); the next question in the same chat is answered normally | ✅ Pass | 5.4 s |
| AGT-MGR-01 | Small talk is answered by the Managing Agent itself | positive | REQ-MANAGE | 'Hi there!' -> route [managing_agent] only, no tool, no cards | ✅ Pass | 3.1 s |
| AGT-MGR-02 | Order questions are routed to the Order Agent | positive | REQ-MANAGE, REQ-ORDERS | route managing_agent -> order_agent, tool orders_xlsx | ✅ Pass | 4.8 s |
| AGT-MGR-03 | Cart requests are routed to the Order Agent's cart tools | positive | REQ-MANAGE, REQ-CART | route managing_agent -> order_agent, tool cart | ✅ Pass | 5.2 s |
| AGT-MGR-04 | Policy questions are routed to the Support Agent | positive | REQ-MANAGE, REQ-FAQ | route managing_agent -> support_agent, tool faq_docs | ✅ Pass | 8.5 s |
| AGT-MGR-05 | A request for a human goes to Support even when it names an order | edge | REQ-MANAGE, REQ-GMAIL | 'talk to a person about NV549870' -> support_agent (not order_agent), escalation form pre-filled with NV549870 | ✅ Pass | 6.5 s |
| AGT-MGR-06 | Off-topic question: no data is changed and nothing is learned | edge | REQ-MANAGE, REQ-FAQ | 'What's the capital of France?' changes no order/cart rows and is not saved to the FAQ knowledge base | ✅ Pass | 3.0 s |
| AGT-ORD-01 | Order status by ID is answered from orders.xlsx | positive | REQ-ORDERS | get_order; NV558721 card; reply says out for delivery | ✅ Pass | 4.3 s |
| AGT-ORD-02 | Tracking number found by product name (no order ID) | positive | REQ-ORDERS | find_orders searches the workbook; reply gives DHL tracking 4930229107 for the fitness watch (NV561230) | ✅ Pass | 6.4 s |
| AGT-ORD-03 | Orders filtered by payment status | positive | REQ-ORDERS | 'payment problem' -> the failed payment (NV522340, packing cubes) and the pending one (NV525617) | ✅ Pass | 3.8 s |
| AGT-ORD-04 | Product description and payment method of an order | positive | REQ-ORDERS | NV547812 -> reply describes the Bluetooth speaker (waterproof / battery) and says it was paid by UPI (Google Pay) | ✅ Pass | 5.0 s |
| AGT-ORD-05 | Orders on the way (several statuses) | positive | REQ-ORDERS | Cards for all three orders in transit: NV558721 (out for delivery), NV561230 and NV547812 (shipped) | ✅ Pass | 4.6 s |
| AGT-ORD-06 | 'Where's my order?' without an ID picks the order furthest along | edge | REQ-ORDERS | One card, NV558721 (the open order furthest along), matching the reply | ✅ Pass | 3.9 s |
| AGT-ORD-07 | Unknown order ID: no invented order | negative | REQ-ORDERS | No order card; reply says the order couldn't be found | ✅ Pass | 4.5 s |
| AGT-ORD-08 | Cancel an order before shipping: nothing changes until Confirm, then orders.xlsx is updated | positive | REQ-ORDERS, REQ-GOVERN | cancel_order shows a confirm card and NV549870 is unchanged; after Confirm the row is cancelled and refunded | ✅ Pass | 3.5 s |
| AGT-ORD-09 | Cancelling a shipped order is refused with the real alternatives | negative | REQ-ORDERS | NV561230 stays 'shipped' in orders.xlsx; reply mentions refusing the delivery or returning it | ✅ Pass | 3.2 s |
| AGT-ORD-10 | Remove an order: after Confirm it is gone from the order history (soft delete) | positive | REQ-ORDERS, REQ-GOVERN | delete_order shows a confirm card; after Confirm GET is 404, the row has deleted_at and the action log says confirmed | ✅ Pass | 3.7 s |
| AGT-ORD-11 | Change the shipping address of an open order | positive | REQ-ORDERS | update_shipping_address; NV549870 row has the new address | ✅ Pass | 3.8 s |
| AGT-ORD-12 | Conversation memory: a follow-up acts on the order from the previous turn | edge | REQ-ORDERS, REQ-MANAGE | Turn 1 asks about NV549870; turn 2 'please cancel it' cancels NV549870 | ✅ Pass | 7.4 s |

## UI (browser automation)

Playwright drives the Next.js UI (production build) wired to the same FastAPI + agents.

| ID | Scenario | Type | Requirements | Expected result | Result | Time |
|---|---|---|---|---|---|---|
| UI-HOME-01 | Home page loads the hero, the closed chat launcher, the live route and the live order from the backend | positive | REQ-UI | Heading and quick actions; chat closed behind 'Ask Nova' and greets on open; Live Route diagram; tracker shows #NV549870; cart badge (3) from the API | ✅ Pass | 9.4 s |
| UI-CHAT-01 | Order question shows the agent's answer, an order card and the Order Agent route | positive | REQ-UI, REQ-MANAGE, REQ-ORDERS | Order card #NV558721 with 'Out for delivery', 'Payment paid' and Delhivery tracking; Live Route lights Order specialist + orders.xlsx; the tracker switches to NV558721 | ✅ Pass | 9.0 s |
| UI-CHAT-02 | Add to cart from chat: cart card, badge and /cart page update; row appended to cart.xlsx | positive | REQ-UI, REQ-CART | Cart card lists Bluetooth Speaker; badge 3 -> 4; /cart shows it; cart.xlsx last row is P-1005 | ✅ Pass | 8.3 s |
| UI-CHAT-03 | FAQ question shows the knowledge-base card and the RAG step | positive | REQ-UI, REQ-FAQ | 'Retrieved from the knowledge base' card with a match %, and the FAQ vector store lit in the Live Route | ✅ Pass | 14.1 s |
| UI-CHAT-04 | New question: saved for review, approved in the Help center, then listed | positive | REQ-UI, REQ-FAQ, REQ-GOVERN | 'New answer saved for review' card; Live Route lights the FAQ store; /faqs review queue shows it; after Approve it is listed with 'Learned from chat' and '1 learned from chat' | ✅ Pass | 17.5 s |
| UI-CHAT-05 | Ask for a human, fill the form in the chat and send it | positive | REQ-UI, REQ-GMAIL | Escalation form appears under the reply; after Send it becomes 'Form sent: ticket created' with the subject, and escalations.xlsx has the ticket | ✅ Pass | 11.3 s |
| UI-CHAT-06 | Empty or whitespace-only message can't be sent | negative | REQ-UI | Send button disabled for '' and '   '; no request is made | ✅ Pass | 4.6 s |
| UI-CHAT-07 | Backend error is shown to the user and the chat stays usable | negative | REQ-UI, REQ-API | A 500 from /api/chat/stream shows the API's detail message in an alert; the next message works | ✅ Pass | 11.1 s |
| UI-CHAT-08 | Long message is accepted and the layout doesn't break | edge | REQ-UI | A ~1500-character message is sent and answered; the input clears | ✅ Pass | 24.7 s |
| UI-CHAT-09 | Suggestion chips send a message | positive | REQ-UI, REQ-CART | Clicking 'Show my cart' under the greeting answers with the cart card | ✅ Pass | 9.5 s |
| UI-CHAT-10 | Delete an order from chat: Confirm on the card removes it from the Orders page | positive | REQ-UI, REQ-ORDERS, REQ-GOVERN | The reply shows a confirm card; pressing Confirm delete shows 'deleted'; /orders lists 15 orders and not NV512985 | ✅ Pass | 8.9 s |
| UI-CHAT-11 | A streamed reply is read from Server-Sent Events | positive | REQ-UI, REQ-API | step and delta events, then done: the chat shows the final reply with its agent badge; an error event shows an alert | ✅ Pass | 7.0 s |
| UI-CHAT-12 | Remove a product straight from the cart card in the chat | positive | REQ-UI, REQ-CART | The sample cart (water bottle ×1, socks ×2) shows a remove button per item; removing the bottle deletes its row in cart.xlsx, leaves one item on the card, the header badge drops from 3 to 2, and 'Removed …' is shown | ✅ Pass | 7.6 s |
| UI-CUS-01 | The header shows the one demo customer, with no profile switcher | positive | REQ-UI, REQ-CUSTOMER | Header shows Vignesh; no account menu or test-customer list; the hero greets Vignesh; orders and prices are in rupees | ✅ Pass | 6.0 s |
| UI-ATT-01 | Attach a photo in chat; it goes with the escalation form | positive | REQ-UI, REQ-ATTACH, REQ-GMAIL | Chip for damaged.png before sending and in the sent message; the chat's escalation form lists it; the ticket shows 'Attached: damaged.png' | ✅ Pass | 9.5 s |
| UI-ATT-02 | Wrong file type or a file over 5 MB is refused in the browser | negative | REQ-UI, REQ-ATTACH | Error for notes.txt and for a 6 MB PNG; no chip; nothing uploaded | ✅ Pass | 7.1 s |
| UI-SAFE-01 | A prompt-injection message is stopped by the safety gate | negative | REQ-UI, REQ-SAFETY | Reply explains it can't change how it works; notice 'Safety gate stopped this message'; Live Route stops at the safety gate | ✅ Pass | 6.3 s |
| UI-CAT-01 | Catalog search shows stock; a sold-out product offers alternatives that can be added | positive | REQ-UI, REQ-CATALOG, REQ-CART | '200 products'; searching a sold-out item shows 'Out of stock'; Alternatives lists other brands; adding one appends it to cart.xlsx | ✅ Pass | 6.0 s |
| UI-SUP-DUP-01 | Sending a second ticket for the same order shows the open one | negative | REQ-UI, REQ-DEDUPE, REQ-GMAIL | Second form for NV558721 shows 'You already have an open ticket' with the first ticket ID; one row in escalations.xlsx | ✅ Pass | 5.0 s |
| UI-ORD-01 | Orders page lists all 16 orders from orders.xlsx | positive | REQ-UI, REQ-ORDERS | 16 order rows, newest (#NV549870) first, each with a status pill | ✅ Pass | 4.1 s |
| UI-ORD-02 | Order detail shows description, payment, tracking, address and timeline | positive | REQ-UI, REQ-ORDERS | NV561230: watch description, 'Mastercard •••• 5521' + 'Payment paid', 'DHL · 4930229107', ship-to, 'Arriving Tue, Dec 8' | ✅ Pass | 4.3 s |
| UI-ORD-03 | Find an order by ID | positive | REQ-UI, REQ-ORDERS | Typing #nv553104 and Find opens order NV553104 (delivered) | ✅ Pass | 5.4 s |
| UI-ORD-04 | Find an order that doesn't exist shows an error | negative | REQ-UI, REQ-ORDERS | Alert 'We couldn't find that order'; URL unchanged | ✅ Pass | 5.1 s |
| UI-ORD-05 | Order not shipped yet: no tracking, change/cancel allowed; shipped order: change/cancel disabled | edge | REQ-UI, REQ-ORDERS | NV549870 shows 'Added when it ships' and an enabled 'Change or cancel'; NV561230's button is disabled | ✅ Pass | 4.7 s |
| UI-ORD-06 | Payment states are visible: failed, pending, refunded | edge | REQ-UI, REQ-ORDERS | NV522340 'Payment failed', NV525617 'Payment pending' (cash on delivery), NV542095 'Payment refunded' + Cancelled | ✅ Pass | 5.3 s |
| UI-ORD-07 | 'Ask Nova about this' opens the chat and answers about that order | positive | REQ-UI, REQ-ORDERS, REQ-MANAGE | Drawer opens, the question is sent, and the reply has the NV561230 order card | ✅ Pass | 7.9 s |
| UI-CART-01 | Cart page shows items, subtotal and free shipping | positive | REQ-UI, REQ-CART | Water bottle x1, socks x2, subtotal ₹5,097, shipping Free (over ₹2,500), Checkout disabled | ✅ Pass | 4.0 s |
| UI-CART-02 | Increase and decrease quantity are saved to cart.xlsx | positive | REQ-UI, REQ-CART | + on the water bottle -> quantity 2 in the UI and the sheet; - brings it back to 1 | ✅ Pass | 6.4 s |
| UI-CART-03 | Remove items until the cart is empty | edge | REQ-UI, REQ-CART | Each remove deletes its row from cart.xlsx; then 'Your cart is empty.' and the badge disappears | ✅ Pass | 4.3 s |
| UI-CART-04 | Decreasing a quantity of 1 removes the item | edge | REQ-UI, REQ-CART | - on the water bottle (qty 1) removes it from the page and from cart.xlsx | ✅ Pass | 4.2 s |
| UI-CART-05 | 'Add to cart' on a suggestion appends a row | positive | REQ-UI, REQ-CART | Adding Packing Cubes Set shows it in the cart and appends it as the last row of cart.xlsx | ✅ Pass | 4.9 s |
| UI-FAQ-01 | Help center lists the knowledge base with its stats | positive | REQ-UI, REQ-FAQ | '50 answers', '0 learned from chat', '50 indexed in ChromaDB'; clicking a question shows its answer | ✅ Pass | 9.4 s |
| UI-FAQ-02 | Semantic search ranks the right answer first with a match % | positive | REQ-UI, REQ-FAQ | Searching 'money back' shows the refund FAQ first with a % match chip | ✅ Pass | 10.9 s |
| UI-FAQ-03 | Category tabs filter the list | positive | REQ-UI, REQ-FAQ | The Products tab shows only Products FAQs | ✅ Pass | 4.6 s |
| UI-FAQ-04 | No matching FAQ offers to ask the assistant | negative | REQ-UI, REQ-FAQ | Unrelated search shows 'No answers match' and an 'Ask Nova instead' button that opens the chat | ✅ Pass | 6.2 s |
| UI-SUP-01 | Contact support form sends a ticket | positive | REQ-UI, REQ-GMAIL | Pre-filled name/email; choose order NV558721, fill subject and message, Send -> confirmation with ticket id, subject and order; row in escalations.xlsx | ✅ Pass | 5.0 s |
| UI-SUP-02 | Required fields and email format are enforced before sending | negative | REQ-UI, REQ-GMAIL | Empty subject/message or an invalid email keeps the form open; nothing is written to escalations.xlsx | ✅ Pass | 5.5 s |
| UI-SUP-03 | Related order list comes from the customer's real orders | edge | REQ-UI, REQ-ORDERS, REQ-GMAIL | The dropdown has 'None' + 16 orders from orders.xlsx | ✅ Pass | 4.6 s |
| UI-NAV-01 | Navigation reaches every page; the chat drawer opens and closes | positive | REQ-UI | Orders, Cart, FAQs and Contact support links load their pages; 'Ask Nova' opens and closes the chat drawer | ✅ Pass | 6.9 s |
| UI-NAV-02 | Mobile viewport uses the bottom navigation | edge | REQ-UI | At 390x844 the top nav is hidden and the bottom 'Main mobile' nav reaches the Orders page | ✅ Pass | 5.3 s |

## Failures and retries

None: every case passed on the first attempt.

## Defects found by this suite

| ID | Found by | Severity | Defect | Fix | Status |
|---|---|---|---|---|---|
| DEF-01 | AGT-MGR-06 | Medium | **Off-topic questions were saved into the FAQ knowledge base.** 'What's the capital of France?' was routed to the Support Agent, which answered it and stored it as a learned FAQ (category Account), polluting the store's help center. | The Managing Agent now answers off-topic questions itself (it only helps with NovaShop topics), and the Support Agent's record_answer has an 'off_topic' basis that is never saved. Unit test test_off_topic_answer_is_not_saved added. | Fixed and re-tested |
| DEF-02 | AGT-CART-03 | High | **The agent said an item was removed from the cart without removing it.** In 'Add a yoga mat' -> 'Actually, remove it again', the first attempt failed in two full runs: the reply said the yoga mat was removed, but no tool was called (or the Managing Agent answered the follow-up as small talk), so the row stayed in cart.xlsx. Reproduced in 1 of 3 and 1 of 8 manual trials. | Order Agent: every change must go through its tool in that turn, follow-ups like 'it' are resolved from the conversation, and it may never claim a change a tool didn't make. Managing Agent: short follow-ups ('remove it', 'cancel it') go to the specialist of the previous turn, and it never claims an action itself. Re-measured: 12/12 correct (3 products x 3 phrasings). | Fixed and re-tested |
| DEF-03 | AGT-ESC-02 | High | **'Email your support team about order NV…' was answered by the Order Agent; no ticket was created.** Run 9 (one customer, prices in rupees), both attempts: fast routing sent the message to the Order Agent because it has an order ID, and 'email your support team' was not on the list of requests for a person. Earlier runs passed only because the Order Agent happened to hand the case on. | Fast routing treats 'email / contact / write to / reach (your\|the) support team / customer service' as a request for the Support Agent, ahead of the order ID (backend/app/agents/fast_route.py, cases in tests/test_fast_route.py). Re-tested live: the four AGT-ESC cases passed, AGT-ESC-02 through escalate_to_human. | Fixed and re-tested |

## Run history

How the suite and the app got to this result.

| Run | Scope | Result | What happened |
|---|---|---|---|
| 1 | api | 49 passed, 1 failed | API-FAQ-02 assumed the category filter was case-insensitive; categories are an exact enum (422). Test corrected, and the 422 case added as API-FAQ-11. |
| 2 | agents | 30 passed, 1 failed, 1 passed on retry | AGT-MGR-06 found DEF-01 (off-topic answer saved to the FAQ). AGT-CART-03 needed a retry (later traced to DEF-02). |
| 3 | all | 113 passed, 2 failed | UI-CHAT-10 and UI-ORD-04 used selectors that matched two elements (Playwright strict mode). Selectors narrowed; no app change. |
| 4 | all | 114 passed, 1 passed on retry | AGT-CART-03 again failed on the first attempt: reproduced and diagnosed as DEF-02, fixed, regression case AGT-CART-07 added. |
| 5 | all | 116 passed (no retries) | Final run of the AutoGen version after the DEF-01 and DEF-02 fixes. |
| 6 | all | 116 passed (no retries) | Agents moved from AutoGen 0.7.5 to CrewAI 1.15.50 (same prompts, tools and API; AutoGen version backed up in backup/autogen). While porting, a live check found the Managing Agent handing 'hi!' to the Support Agent because of CrewAI's goal line; the goal was reworded before this run. |
| 7 | all | 115 passed, 1 passed on retry | After the evaluation-report fixes (hybrid BM25 + vector retrieval, one shared vector store, settings from env/.env). AGT-MGR-01 failed once: 'Hi there!' was handed to the Support Agent (0 of 24 in a live re-check). The Managing Agent prompt now says greetings are never handed off. |
| 8 | all | 116 passed (no retries) | Final run, including the fixes from the RAGAS faithfulness eval (exact keyword matches kept as related FAQs; unanswerable questions escalated instead of saved). This report; RAG metrics in backend/eval/RESULTS.md. |
| 9 | all | 139 passed, 1 failed | One demo customer (Vignesh, Chennai), prices in rupees, Indian carriers and payment methods. AGT-ESC-02 found DEF-03 (a 'send it to your support team' request with an order ID was fast-routed to the Order Agent). This report. |
| 10 | agents (AGT-ESC) | 4 passed (no retries) | Re-test after the DEF-03 fix; AGT-ESC-02 now creates the ticket through escalate_to_human. Escalation email now goes through a Gmail MCP server (tickets stay 'queued' in the suite, which sets no inbox). |
| 11 | all | 152 passed (no retries, none skipped) | All three projects together on gpt-4.1-mini after the Dec 9 safeguards: confirm before cancel/delete, review of learned answers, at-most-once emails, screened file names and FAQs, backups, the turn cap and the 'bare product name' routing fix. AGT-CART-05 accepts the 'no ... available' wording. This report. |

## How the tests work

- **Isolation:** Playwright starts its own FastAPI (port 8100, data in `e2e/.data`) and a production build of the UI (port 3100). `backend/data` and any running dev servers are not touched.
- **Ground truth:** after each action the tests read `orders.xlsx`, `cart.xlsx` and `escalations.xlsx` straight from disk, so "append" and "delete" are checked in the Excel files themselves, not only through the API.
- **Agent checks** don't depend on exact wording: they assert the route between agents, the tool used, the cards returned, the data changed, and key facts in the reply (an order ID, a tracking number, "5-7 business days").
- **Retries:** LLM output can vary between runs, so agent and UI cases get one retry. A case that passes only on the retry is shown as ⚠️ above, not hidden.
## Run it yourself

```bash
# prerequisites: backend/.venv with requirements installed, backend/.env with OPENAI_API_KEY, frontend/node_modules
cd e2e
npm install
npx playwright install chromium   # or set PW_CHANNEL=chrome to use an installed Chrome
npx playwright test               # all suites: api, agents, ui
npm run report                    # rewrites ../TEST_REPORT.md from the results
```

The full HTML report (traces and screenshots of failures) is written to `e2e/playwright-report/` (`npx playwright show-report`).
