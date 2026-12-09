"""The agent evaluation's labelled set and scoring (eval/run_agent_eval.py), without calling OpenAI."""

from app.agents.tools import TOOL_SOURCE
from eval.run_agent_eval import TOOLS_THAT_COUNT, accepted_agents, load_cases, load_messages, summarize, tool_right


def _row(q, run, expected, agent, tools, ok_tool=True):
    return {"q": q, "run": run, "expected_agent": expected, "agent": agent, "expected_tools": [], "tools": tools,
            "agent_ok": agent == expected, "tool_ok": ok_tool, "fast_routed": False, "seconds": 1.0 + run,
            "tokens": 1000, "error": None}


def test_labelled_messages_use_real_agents_and_tools():
    messages = load_messages()
    assert len(messages) >= 45 and len({m["q"] for m in messages}) == len(messages)
    assert {m["agent"] for m in messages} == {"order", "support", "managing"}
    assert set(TOOL_SOURCE) == TOOLS_THAT_COUNT  # the "no data tool" check knows every tool
    for m in messages:
        assert set(m["tools"]) <= TOOLS_THAT_COUNT, m
        assert (m["agent"] == "managing") == (m["tools"] == []), m


def test_scores():
    msgs = [{"q": "a"}, {"q": "b"}]
    rows = [_row("a", 1, "order", "order", ["get_order"]), _row("a", 2, "order", "order", ["get_order"]),
            _row("b", 1, "support", "support", ["search_faqs"]),
            _row("b", 2, "support", "order", ["get_order"], ok_tool=False)]
    s = summarize(rows, msgs, runs=2)
    assert (s["agent_accuracy"], s["tool_accuracy"], s["both_right"]) == (75.0, 75.0, 75.0)
    assert s["consistency"] == 50.0  # "b" changed agent between runs
    assert s["by_agent"]["order"]["both_right"] == 100.0 and s["by_agent"]["support"]["both_right"] == 50.0
    assert s["confusion"] == {"order->order": 2, "support->support": 1, "support->order": 1}
    assert s["latency_p50_s"] == 2.5 and s["tokens_mean"] == 1000


def test_harder_sets_are_labelled_with_real_agents_and_tools():
    cases = load_cases()
    by_set = {name: [c for c in cases if c["set"] == name] for name in ("single", "ambiguous", "conversation")}
    assert len(by_set["single"]) == len(load_messages())
    assert len(by_set["ambiguous"]) >= 10 and len(by_set["conversation"]) >= 8
    assert sum(len(c["turns"]) > 1 for c in by_set["conversation"]) >= 8  # most are real multi-turn chats
    assert len({c["id"] for c in cases}) == len(cases)
    for c in by_set["ambiguous"] + by_set["conversation"]:
        for turn in c["turns"]:
            assert set(accepted_agents(turn)) <= {"order", "support", "managing"}, turn
            assert set(turn["tools"]) <= TOOLS_THAT_COUNT | {"(ask)"}, turn


def test_tool_scoring_with_a_clarifying_question():
    assert tool_right(["get_order"], ["get_order"]) and not tool_right(["get_order"], ["search_faqs"])
    assert tool_right(["list_products", "(ask)"], [])  # asking which one is fine
    assert not tool_right(["list_products", "(ask)"], ["view_cart"])
    assert tool_right([], []) and not tool_right([], ["search_faqs"])
    assert accepted_agents({"agent": ["order", "support"]}) == ["order", "support"]
    assert accepted_agents({"agent": "order"}) == ["order"]
