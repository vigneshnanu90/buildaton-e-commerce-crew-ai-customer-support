"""Evaluate the agents on labelled chat messages: right agent, right tool, and the same answer every time.

    cd backend
    .venv\\Scripts\\python -m eval.run_agent_eval              # every case 3 times (~250 replies)
    .venv\\Scripts\\python -m eval.run_agent_eval --runs 1 --limit 10
    .venv\\Scripts\\python -m eval.run_agent_eval --match broken    # only matching cases; report not saved
    .venv\\Scripts\\python -m eval.run_agent_eval --sets single      # only the 48 single messages
    .venv\\Scripts\\python -m eval.run_agent_eval --heldout          # the held-out set → eval/HELDOUT.md

Each message in eval/agent_messages.json is sent to the real CrewAI agents (the POST /api/chat code
path, run_chat) in a fresh conversation, on fresh sample data for every round. Per message it records
which agent gave the final reply, which tools were called, latency and tokens. It needs OPENAI_API_KEY
and costs roughly 250 replies x ~5k tokens with the default 3 runs.

Scores:
- agent accuracy: the final reply came from the labelled agent.
- tool accuracy: at least one of the labelled tools was called ([] = no data tool may be called).
- both right: agent and tool right in the same reply.
- consistency: share of messages that got the same agent and the same set of tools in every run.
- fast-routed: messages whose handoff the rules decided without the Managing Agent's LLM call.

Three sets, scored separately (the headline is the single messages):
- single: eval/agent_messages.json, one message per fresh conversation.
- ambiguous: eval/agent_conversations.json, a message that fits more than one agent or tool; any listed
  reading is right, and "(ask)" accepts a clarifying reply that calls no data tool.
- conversation: eval/agent_conversations.json, 2-3 turns in one chat (topic switches, follow-ups such as
  "make it 2", a mixed request), scored turn by turn.

Held-out sets (--heldout): eval/agent_heldout.json, written after development and never used for tuning;
26 single messages (heldout) and 4 conversations (heldout_chat), reported in eval/HELDOUT.md and
eval/results/heldout.json, apart from the development results.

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

SETS = ("single", "ambiguous", "conversation")
HELDOUT_SETS = ("heldout", "heldout_chat")
SET_TITLES = {"single": "Single messages", "ambiguous": "Ambiguous wording", "conversation": "Multi-turn conversations",
              "heldout": "Held-out single messages", "heldout_chat": "Held-out conversations"}


def load_messages() -> list[dict]:
    return json.loads((EVAL_DIR / "agent_messages.json").read_text(encoding="utf-8"))["messages"]


def load_cases(sets: tuple[str, ...] = SETS) -> list[dict]:
    """Every case as {"set", "id", "turns": [...]}: a single or ambiguous message is a one-turn case."""
    extra = json.loads((EVAL_DIR / "agent_conversations.json").read_text(encoding="utf-8"))
    cases = [{"set": "single", "id": f"s{i}", "turns": [m]} for i, m in enumerate(load_messages())]
    cases += [{"set": "ambiguous", "id": f"a{i}", "turns": [m]} for i, m in enumerate(extra["ambiguous"])]
    cases += [{"set": "conversation", "id": c["id"], "turns": c["turns"]} for c in extra["conversations"]]
    held = json.loads((EVAL_DIR / "agent_heldout.json").read_text(encoding="utf-8"))
    cases += [{"set": "heldout", "id": f"h{i}", "turns": [m]} for i, m in enumerate(held["messages"])]
    cases += [{"set": "heldout_chat", "id": c["id"], "turns": c["turns"]} for c in held["conversations"]]
    return [c for c in cases if c["set"] in sets]


def accepted_agents(item: dict) -> list[str]:
    return item["agent"] if isinstance(item["agent"], list) else [item["agent"]]


def tool_right(expected: list[str], tools: list[str]) -> bool:
    used = [t for t in tools if t in TOOLS_THAT_COUNT]
    if expected == []:
        return not used
    return any(t in tools for t in expected) or ("(ask)" in expected and not used)


async def run_once(i: int, run: int, item: dict, conversation_id: str | None = None, key: str | None = None,
                   set_name: str = "single") -> dict:
    from app.agents.fast_route import fast_route
    from app.agents.runner import run_chat
    from app.schemas.chat import ChatRequest

    tools: list[str] = []

    def on_event(event: dict) -> None:
        if event.get("tool"):
            tools.append(event["tool"])

    started = time.perf_counter()
    try:
        res = await run_chat(ChatRequest(conversation_id=conversation_id or f"agent-eval-{run}-{i}", message=item["q"]),
                             on_event=on_event)
        agent, error = res.agent, None
        tokens = res.usage.total_tokens if res.usage else 0
        reply = res.reply
    except Exception as e:  # a failed reply counts as wrong
        agent, error, tokens, reply = None, f"{type(e).__name__}: {e}", 0, ""
    seconds = time.perf_counter() - started
    expected, agents = item["tools"], accepted_agents(item)
    return {"set": set_name, "key": key or item["q"], "q": item["q"], "run": run, "expected_agent": agents[0],
            "accepted_agents": agents, "agent": agent, "expected_tools": expected, "tools": tools,
            "agent_ok": agent in agents, "tool_ok": tool_right(expected, tools),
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
        by_q.setdefault(r.get("key", r["q"]), []).append(r)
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


def _measures(s: dict) -> list[str]:
    return [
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
    ]


def write_markdown(summary: dict, rows: list[dict], model: str, heldout: bool = False) -> None:
    sets = summary.get("sets") or {"single": summary}
    main_set, more = ("heldout", ("heldout_chat",)) if heldout else ("single", ("ambiguous", "conversation"))
    head = sets.get(main_set, summary)
    about = ("**What this set is:** held out. Written on 2026-12-09 after development and after the last prompt "
             "change, in wording and styles the development sets don't use, with labels fixed before the first run. "
             "It was not used to tune prompts, routing or code, and nothing was changed after seeing these results: "
             "misses are reported as they are. Every round starts from the same fresh sample data."
             if heldout else
             "**What these sets are:** written for this project by the developer, so they are not held out from "
             "development; each label (the agent and the tools a support lead would expect) was fixed before the runs. "
             "Every round starts from the same fresh sample data. A score here is the score on these messages, not "
             "a general accuracy guarantee.")
    source = ("[agent_heldout.json](agent_heldout.json). Raw results: [results/heldout.json](results/heldout.json)."
              if heldout else
              "[agent_messages.json](agent_messages.json) and "
              "[agent_conversations.json](agent_conversations.json). Raw results: [results/agents.json](results/agents.json).")
    L = [
        "# Agent evaluation: held-out set" if heldout else "# Agent evaluation",
        "",
        f"Run: **{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}** · chat model `{model}` · "
        f"{summary['runs']} runs · {len(rows)} replies in all",
        "",
        f"Generated by `python -m eval.run_agent_eval{' --heldout' if heldout else ''}` from {source}",
        "",
        about,
        "",
        "| Set | Messages scored | Replies | Both right | Consistency | p95 |",
        "|---|---|---|---|---|---|",
    ]
    for name, s in sets.items():
        L.append(f"| {SET_TITLES[name]} | {s['messages']} | {s['replies']} | **{s['both_right']}%** "
                 f"| {s['consistency']}% | {s['latency_p95_s']} s |")
    L += ["", f"## {SET_TITLES[main_set]} ({head['messages']} messages × {summary['runs']} runs)", "", *_measures(head), "",
          "| Labelled agent | Replies | Right agent | Right tool | Both |", "|---|---|---|---|---|"]
    for a, b in head["by_agent"].items():
        L.append(f"| {a} | {b['replies']} | {b['agent_accuracy']}% | {b['tool_accuracy']}% | {b['both_right']}% |")
    for name in more:
        if name in sets:
            what = ("one message that fits more than one agent or tool; any listed reading counts"
                    if name == "ambiguous" else "2-3 turns in one chat, each turn scored with the earlier turns as context")
            L += ["", f"## {SET_TITLES[name]}", "", f"{sets[name]['messages']} messages scored: {what}.", "", *_measures(sets[name])]
    wrong = [r for r in rows if not (r["agent_ok"] and r["tool_ok"])]
    L += ["", f"## Misses ({len(wrong)})", ""]
    if wrong:
        L += ["| Set | Message | Run | Expected | Got | Tools called |", "|---|---|---|---|---|---|"]
        for r in wrong:
            agents = " / ".join(r.get("accepted_agents") or [r["expected_agent"]])
            L.append(f"| {r.get('set', 'single')} | {r['key']} | {r['run']} | {agents} · "
                     f"{' / '.join(r['expected_tools']) or 'no tool'} | {r['agent'] or r['error']} | {', '.join(r['tools']) or '-'} |")
    else:
        L.append("None.")
    (EVAL_DIR / ("HELDOUT.md" if heldout else "AGENTS.md")).write_text("\n".join(L) + "\n", encoding="utf-8")


async def main_async(runs: int, limit: int | None, match: str | None = None, sets: tuple[str, ...] = SETS) -> None:
    from app import seed
    from app.config import get_settings

    s = get_settings()
    if not s.openai_api_key:
        raise SystemExit("The agent evaluation needs OPENAI_API_KEY (backend/.env)")
    cases = load_cases(sets)
    if limit:
        cases = cases[:limit]
    if match:
        cases = [c for c in cases if any(match.lower() in t["q"].lower() for t in c["turns"])]
    rows = []
    for run in range(1, runs + 1):
        seed.ensure_data(reset=True)  # every round starts from the same data
        for i, case in enumerate(cases):
            chat = f"agent-eval-{run}-{case['id']}"  # one chat per case: later turns see the earlier ones
            for t, item in enumerate(case["turns"], 1):
                key = item["q"] if len(case["turns"]) == 1 else f"{case['id']} #{t}: {item['q']}"
                r = await run_once(i, run, item, chat, key, case["set"])
                rows.append(r)
                mark = "ok " if r["agent_ok"] and r["tool_ok"] else "MISS"
                print(f"  run {run} [{i + 1:2}] {mark} {r['agent'] or '-':8} {','.join(r['tools']) or '-':32} {key}")
    heldout = all(x in HELDOUT_SETS for x in sets)
    by_set = {name: [r for r in rows if r["set"] == name] for name in SETS + HELDOUT_SETS}
    keys = {name: sorted({r["key"] for r in rs}) for name, rs in by_set.items()}
    per_set = {name: summarize(rs, keys[name], runs) for name, rs in by_set.items() if rs}
    summary: dict = {"runs": runs, "sets": per_set}
    summary.update({k: v for k, v in per_set.get("heldout" if heldout else "single", {}).items() if k != "runs"})
    brief = {n: {k: v for k, v in x.items() if k not in ("by_agent", "confusion")} for n, x in per_set.items()}
    print(json.dumps(brief, indent=2))
    if match:  # a spot check: print it, keep the full report as it is
        return
    RESULTS_DIR.mkdir(exist_ok=True)
    if any(x in HELDOUT_SETS for x in sets) and not heldout:
        raise SystemExit("Run the held-out sets on their own (--heldout), so the two reports stay apart")
    out = {"model": s.openai_model, "summary": summary, "rows": rows}
    (RESULTS_DIR / ("heldout.json" if heldout else "agents.json")).write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    write_markdown(summary, rows, s.openai_model, heldout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=3, help="times each case is run (consistency)")
    parser.add_argument("--limit", type=int, help="only the first N cases")
    parser.add_argument("--match", help="only cases containing this text (spot check; the report isn't saved)")
    parser.add_argument("--sets", default=",".join(SETS), help="comma-separated: single, ambiguous, conversation")
    parser.add_argument("--heldout", action="store_true", help="run the held-out sets instead (eval/HELDOUT.md)")
    args = parser.parse_args()
    if args.heldout:
        args.sets = ",".join(HELDOUT_SETS)
    setup(None)
    asyncio.run(main_async(args.runs, args.limit, args.match, tuple(x.strip() for x in args.sets.split(","))))


if __name__ == "__main__":
    main()
