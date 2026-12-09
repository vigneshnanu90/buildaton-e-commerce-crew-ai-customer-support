# Evidence: each claim, where it is built, how it is tested, what was measured

The architecture diagrams make claims; this page links each one to the code that implements it, the tests
that check it on every push (CI: backend pytest, the recovery drill, the API end-to-end suite) and the
measured result. Paths are relative to the repository root. Live-LLM measurements are dated, since they
cost money and are run by hand.

## Agents

| Claim | Built in | Tested by | Measured |
|---|---|---|---|
| Messages reach the right agent and tool | `backend/app/agents/fast_route.py` (rules), `backend/app/agents/crew/flow.py` (Managing Agent) | `backend/tests/test_fast_route.py`; live: `backend/eval/run_agent_eval.py` | 48 messages × 3 runs (2026-12-09): **100%** right agent and tool (144/144), 97.9% the same every run, p95 7.4 s ([eval/AGENTS.md](backend/eval/AGENTS.md)) |
| Ambiguous wording is handled (a sensible reading, or a clarifying question) | same | live: `eval/agent_conversations.json` (ambiguous set) | 12 messages × 3: **94.4%** (34/36); the misses ("the headphones" routed to Support) were fixed and checked 9/9, plus every case once (82/82) |
| Topic switches and follow-ups in one chat ("make it 2", "cancel it") | chat memory in `backend/app/agents/runner.py`, handoffs in `crew/flow.py` | `e2e/tests/agents/*.spec.ts` (AGT-ORD-12, AGT-CART-07); live: conversation set | 10 chats, 22 turns × 3: **98.5%** (65/66), 95.5% the same every run; the miss was a right answer reused from the turn before |
| Bounded agent turns | `agent_max_turns` / `agent_max_iter` (`backend/app/config.py`), turn cap in `crew/flow.py` | `test_agents.py`: agents handing off forever stop at the cap with a safe reply; the cap follows the setting | — |
| Order status at 0 tokens | `backend/app/agents/fast_route.py` + `runner.py` direct lookup | `backend/tests/test_tokens.py`, `test_fast_route.py` | 45.8% of single messages routed without the Managing Agent's LLM call |
| Held out: new wording the agents were never tuned on | same | live: `backend/eval/agent_heldout.json` (labels committed in `f42e812` before the first run) | 26 messages × 3: **100%** (78/78), 92.3% the same every run; 4 chats, 11 turns × 3: **100%** (33/33) ([eval/HELDOUT.md](backend/eval/HELDOUT.md)) |

The development eval sets were written for this project by the developer and are not held out from development;
each label was fixed before the runs. The held-out set was written afterwards and used only to measure. See the note at the top of [eval/AGENTS.md](backend/eval/AGENTS.md).

## Actions only the customer may decide

| Claim | Built in | Tested by | Measured |
|---|---|---|---|
| Cancel/delete happen only after the customer's own Confirm, enforced by the API, not the model | agent tools only create a request: `backend/app/agents/tools/orders.py` (`_ask_to_confirm`); only `POST /api/actions/{id}/confirm` (`backend/app/services/actions_service.py`) changes the order | `backend/tests/test_adversarial.py`: no tool can confirm; a model calling `cancel_order` 3 times changes nothing; `test_governance.py`: confirm twice → 409, expired → 409, shipped meanwhile → refused | — |
| Every decision is logged | `actions` sheet of `orders.xlsx` | `test_governance.py::test_action_log_lists_every_decision` | — |
| Learned answers wait for review before reuse | `backend/app/services/faq_service.py` (`add_learned_faq`, `approve_learned_faq`) | `test_governance.py` (review, reject, no duplicates, unsafe answers refused) | — |

## Safety

| Claim | Built in | Tested by | Measured |
|---|---|---|---|
| Prompt injection, abuse and card/SSN/password data stopped before any LLM call | `backend/app/services/safety_service.py` (`check`) | `backend/tests/test_features.py`, `test_adversarial.py`, `e2e/tests/agents/features.spec.ts` (AGT-SAFE-01) | — |
| Replies, including the live streamed draft, masked | `safety_service.redact`, `StreamMasker` | `backend/tests/test_safeguards.py`, `test_streaming.py` | `novashop_replies_masked_total` |
| Instructions hidden in a FAQ document are not retrieved | `faq_service._safe_to_retrieve` | `test_adversarial.py::test_instructions_hidden_in_a_faq_document_are_not_retrieved`; all 51 shipped FAQs pass | `novashop_faqs_quarantined_total` |
| Instructions or card numbers in a file name never reach the agents | `backend/app/services/upload_service.py` (`_harmless_name`) | `test_safeguards.py` (7 names), `test_adversarial.py` | `novashop_upload_names_replaced_total` |
| Uploads: real type only, photos re-saved without metadata, active PDFs refused, size limits | `upload_service.clean`, `detect_type` | `test_safeguards.py`, `test_adversarial.py::test_a_misleading_file_type_is_refused`, `e2e/tests/api/features.spec.ts` | — |
| Rate limits on chat and uploads | `backend/app/middleware.py` | `backend/tests/test_hardening.py` | — |

## Data and recovery

| Claim | Built in | Tested by | Measured |
|---|---|---|---|
| Saves are atomic and locked | `backend/app/storage/xlsx_store.py` (temp file + `os.replace`, file lock) | `backend/tests/test_workbooks.py::test_concurrent_writers_lose_no_rows_and_never_leave_a_half_saved_file` (8 threads, 80 writes, no lost update) | Load test: 0 errors up to 10 concurrent customers ([ops/LOAD_TEST.md](ops/LOAD_TEST.md)) |
| Daily backups with checksums; a damaged backup is never restored | `backend/app/services/backup_service.py` | `test_safeguards.py`; recovery drill scenario 2 (CI) | [ops/RESTORE_DRILL.md](ops/RESTORE_DRILL.md) |
| One-command restore after data loss | `backend/scripts/backup.py restore` | recovery drill scenario 1 (CI) | about a second on the sample data |
| Encrypted off-machine copies; restore on a new machine | `backup_service.export_copy` / `import_copy` | `test_safeguards.py`; drill scenario 3 (CI) | wrong key refused; data identical after restore |

## Escalation emails

| Claim | Built in | Tested by | Measured |
|---|---|---|---|
| One ticket per issue per 24 h | `escalation_service.find_duplicate` | `backend/tests/test_features.py`, `e2e/tests/api/faqs-escalations.spec.ts` | — |
| Failed emails retried with backoff, then flagged | `escalation_service.retry_queued` | `test_governance.py` (backoff, give-up, restart) | drill scenario 5 |
| At most one email per ticket, even if the API stops mid-send | ticket saved as `sending` before the send; a stale `sending` becomes `needs_check` for a person (`_flag_interrupted`), never resent automatically; SMTP reuses one `Message-ID` per ticket | `test_governance.py` (6 tests); drill scenario 4 (CI) | alert `NovaShopEscalationUnconfirmed`, runbook `emails-unconfirmed` |

## Operations

| Claim | Built in | Tested by | Measured |
|---|---|---|---|
| Metrics and alerts | `backend/app/metrics.py`, `GET /metrics`; `ops/alerts.yml` (13 rules) | `backend/tests/test_ops.py` (every alert has a runbook section and a real metric) | — |
| Runbook for each alert | `ops/RUNBOOK.md` | `test_ops.py` | — |
| Capacity | — | `ops/load_test.py` | p95 under 1 s up to 10 customers, about 24 requests/s ([ops/LOAD_TEST.md](ops/LOAD_TEST.md)) |
| Frontend stays light despite the 3D scene | 3D loaded after the page, client only, with a placeholder, off for reduced motion (`frontend/src/components/three/hero-visual.tsx`) | — | no GPU, CPU 4× slower: chat usable in 2.4 s on the home page (was 9.5 s before the fallback); with a GPU the scene runs at 60 fps ([ops/FRONTEND_PERF.md](ops/FRONTEND_PERF.md)) |

## Tests at a glance

| Suite | Count | Runs |
|---|---|---|
| Backend pytest (no OpenAI key needed) | 308 | every push (CI); fails under 90% coverage (94% on Dec 9) |
| Recovery drill | 5 scenarios | every push (CI) |
| Playwright `api` | 74 | every push (CI) |
| Playwright `agents` (live OpenAI) + `ui` | 38 + 40 | by hand (Live E2E workflow); Dec 9, all three projects in one run: **152/152**, no retries ([TEST_REPORT.md](TEST_REPORT.md)) |
| Live agent eval | 82 messages × 3 runs, plus a held-out set of 37 × 3 | by hand, results in [backend/eval/AGENTS.md](backend/eval/AGENTS.md) and [backend/eval/HELDOUT.md](backend/eval/HELDOUT.md) |
| RAG eval | 55 questions | by hand, results in [backend/eval/RESULTS.md](backend/eval/RESULTS.md) |
