"""Evaluate the agents on labelled chat messages: right agent, right tool, and the same answer every time.

    cd backend
    .venv\\Scripts\\python -m eval.run_agent_eval              # every message 3 times (~150 replies)
    .venv\\Scripts\\python -m eval.run_agent_eval --runs 1 --limit 10
    .venv\\Scripts\\python -m eval.run_agent_eval --match broken    # only matching messages; report not saved

Each message in eval/agent_messages.json is sent to the real CrewAI agents (the POST /api/chat code
path, run_chat) in a fresh conversation, on fresh sample data for every round. Per message it records
which agent gave the final reply, which tools were called, latency and tokens. It needs OPENAI_API_KEY
and costs roughly 150 replies x ~6k tokens with the default 3 runs.

Scores:
- agent accuracy: the final reply came from the labelled agent.
- tool accuracy: at least one of the labelled tools was called ([] = no data tool may be called).
- both right: agent and tool right in the same reply.
- consistency: share of messages that got the same agent and the same set of tools in every run.
- fast-routed: messages whose handoff the rules decided without the Managing Agent's LLM call.

Results: eval/results/agents.json and eval/AGENTS.md. Runs on a temp copy of the data (backend/data untouched).
"""

import argparse
import asyncio
import json
import statistics
import time
from collections import Counter
from datetime import UTC, datetime

from eval.run_eval import EVAL_DIR, RESULTS_DIR, setup


def load_messages() -> list[dict]:
    return json.loads((EVAL_DIR / "agent_messages.json").read_text(encoding="utf-8"))["messages"]


async def run_once(i: int, run: int, item: dict) -> dict:
    from app.agents.fast_route import fast_route
    from app.agents.runner import run_chat
    from app.schemas.chat import ChatRequest

    tools: list[str] = []

    def on_event(event: dict) -> None:
        if event.get("tool"):
            tools.append(event["tool"])

    started = time.perf_counter()
    try:
        res = await run_chat(ChatRequest(conversation_id=f"agent-eval-{run}-{i}", message=item["q"]), on_event=on_event)
        agent, error = res.agent, None
        tokens = res.usage.total_tokens if res.usage else 0
        reply = res.reply
    except Exception as e:  # a failed reply counts as wrong
        agent, error, tokens, reply = None, f"{type(e).__name__}: {e}", 0, ""
    seconds = time.perf_counter() - started
    expected = item["tools"]
    tool_ok = (not any(t in TOOLS_THAT_COUNT for t in tools)) if expected == [] else any(t in tools for t in expected)
    return {"q": item["q"], "run": run, "expected_agent": item["agent"], "agent": agent,
            "expected_tools": expected, "tools": tools, "agent_ok": agent == item["agent"], "tool_ok": tool_ok,
            "fast_routed": fast_route(item["q"]) is not None, "seconds": round(seconds, 2), "tokens": tokens,
            "error": error, "reply": reply[:300]}


# tools that read or change data; small talk must not call any of them
TOOLS_THAT_COUNT = {
    "get_order", "list_my_orders", "find_orders", "place_order", "update_shipping_address", "cancel_order",
    "delete_order", "view_cart", "list_products", "find_substitutes", "add_to_cart", "set_cart_quantity",
    "remove_from_cart", "search_faqs", "record_answer", "show_escalation_form", "escalate_to_human",
}


def pct(n: int, d: int) -> float:
    return round(100 * n / d, 1) if d else 0.0


def summarize(rows: list[dict], messages: list[dict], runs: int) -> dict:
    by_q: dict[str, list[dict]] = {}
    for r in rows:
        by_q.setdefault(r["q"], []).append(r)
    consistent = sum(len({(r["agent"], tuple(sorted(set(r["tools"])))) for r in rs}) == 1 for rs in by_q.values())
    secs = sorted(r["seconds"] for r in rows)

    def block(rs: list[dict]) -> dict:
        return {"replies": len(rs), "agent_accuracy": pct(sum(r["agent_ok"] for r in rs), len(rs)),
                "tool_accuracy": pct(sum(r["tool_ok"] for r in rs), len(rs)),
                "both_right": pct(sum(r["agent_ok"] and r["tool_ok"] for r in rs), len(rs))}

    return {
        **block(rows),
        "messages": len(messages), "runs": runs,
        "consistency": pct(consistent, len(by_q)),
        "fast_routed": pct(sum(r["fast_routed"] for r in rows), len(rows)),
        "errors": sum(r["error"] is not None for r in rows),
        "latency_p50_s": round(statistics.median(secs), 2) if secs else None,
        "latency_p95_s": round(secs[min(len(secs) - 1, int(0.95 * len(secs)))], 2) if secs else None,
        "tokens_mean": round(statistics.mean(r["tokens"] for r in rows)) if rows else 0,
        "by_agent": {a: block([r for r in rows if r["expected_agent"] == a]) for a in ("order", "support", "managing")},
        "confusion": dict(Counter(f"{r['expected_agent']}->{r['agent']}" for r in rows)),
    }


def write_markdown(summary: dict, rows: list[dict], model: str) -> None:
    s = summary
    L = [
        "# Agent evaluation",
        "",
        f"Run: **{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}** · chat model `{model}` · "
        f"{s['messages']} labelled messages × {s['runs']} runs = {s['replies']} replies",
        "",
        "Generated by `python -m eval.run_agent_eval` from [agent_messages.json](agent_messages.json). "
        "Raw results: [results/agents.json](results/agents.json).",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Right agent gave the reply | **{s['agent_accuracy']}%** |",
        f"| Right tool called | **{s['tool_accuracy']}%** |",
        f"| Both right | **{s['both_right']}%** |",
        f"| Same agent and tools in every run (consistency) | **{s['consistency']}%** |",
        f"| Handoff decided by rules (no Managing Agent LLM call) | {s['fast_routed']}% |",
        f"| Failed replies | {s['errors']} |",
        f"| Latency p50 / p95 | {s['latency_p50_s']} s / {s['latency_p95_s']} s |",
        f"| Tokens per reply (mean) | {s['tokens_mean']:,} |",
        "",
        "| Labelled agent | Replies | Right agent | Right tool | Both |",
        "|---|---|---|---|---|",
    ]
    for a, b in s["by_agent"].items():
        L.append(f"| {a} | {b['replies']} | {b['agent_accuracy']}% | {b['tool_accuracy']}% | {b['both_right']}% |")
    wrong = [r for r in rows if not (r["agent_ok"] and r["tool_ok"])]
    L += ["", f"## Misses ({len(wrong)})", ""]
    if wrong:
        L += ["| Message | Run | Expected | Got | Tools called |", "|---|---|---|---|---|"]
        for r in wrong:
            L.append(f"| {r['q']} | {r['run']} | {r['expected_agent']} · {' / '.join(r['expected_tools']) or 'no tool'} "
                     f"| {r['agent'] or r['error']} | {', '.join(r['tools']) or '-'} |")
    else:
        L.append("None.")
    (EVAL_DIR / "AGENTS.md").write_text("\n".join(L) + "\n", encoding="utf-8")


async def main_async(runs: int, limit: int | None, match: str | None = None) -> None:
    from app import seed
    from app.config import get_settings

    s = get_settings()
    if not s.openai_api_key:
        raise SystemExit("The agent evaluation needs OPENAI_API_KEY (backend/.env)")
    messages = load_messages()[:limit] if limit else load_messages()
    if match:
        messages = [m for m in messages if match.lower() in m["q"].lower()]
    rows = []
    for run in range(1, runs + 1):
        seed.ensure_data(reset=True)  # every round starts from the same data
        for i, item in enumerate(messages):
            r = await run_once(i, run, item)
            rows.append(r)
            mark = "ok " if r["agent_ok"] and r["tool_ok"] else "MISS"
            print(f"  run {run} [{i + 1:2}] {mark} {r['agent'] or '-':8} {','.join(r['tools']) or '-':32} {item['q']}")
    summary = summarize(rows, messages, runs)
    if match:  # a spot check: print it, keep the full report as it is
        print(json.dumps({k: v for k, v in summary.items() if k not in ("by_agent", "confusion")}, indent=2))
        return
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "agents.json").write_text(json.dumps({"model": s.openai_model, "summary": summary, "rows": rows},
                                                        indent=2, ensure_ascii=False), encoding="utf-8")
    write_markdown(summary, rows, s.openai_model)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("by_agent", "confusion")}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=3, help="times each message is sent (consistency)")
    parser.add_argument("--limit", type=int, help="only the first N messages")
    parser.add_argument("--match", help="only messages containing this text (spot check; the report isn't saved)")
    args = parser.parse_args()
    setup(None)
    asyncio.run(main_async(args.runs, args.limit, args.match))


if __name__ == "__main__":
    main()
