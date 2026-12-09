"""The agent evaluation's labelled set and scoring (eval/run_agent_eval.py), without calling OpenAI."""

from app.agents.tools import TOOL_SOURCE
from eval.run_agent_eval import TOOLS_THAT_COUNT, load_messages, summarize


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
