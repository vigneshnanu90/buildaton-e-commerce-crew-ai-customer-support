"""Fast routing (obvious messages skip the Managing Agent's LLM call) and the startup warm-up."""

import asyncio

import pytest

from app.agents.crew import MANAGING, ORDER, SUPPORT
from app.agents.fast_route import fast_route
from app.agents.runner import run_chat
from app.config import get_settings
from app.schemas.chat import ChatRequest
from tests.test_agents import ScriptedLLM, call, text


@pytest.mark.parametrize("message, agent", [
    ("Is my order on the way?", ORDER),
    ("Where is order NV558721?", ORDER),
    ("Cancel order NV561230", ORDER),
    ("What's in my cart?", ORDER),
    ("Add a yoga mat to my cart", ORDER),
    ("Remove the merino socks from my cart", ORDER),
    ("Which of my orders have a payment problem?", ORDER),
    ("I want to talk to a human", SUPPORT),
    ("I want to talk to a real person about order NV549870", SUPPORT),  # a person wins over the order ID
    ("What is your return policy?", SUPPORT),
    # asking for the support team wins over the order ID (AGT-ESC-02 went to the Order Agent before)
    ("My parcel for order NV558721 arrived damaged. Please email your support team about it right away, "
     "don't show me a form.", SUPPORT),
    ("Contact customer service about order NV553104", SUPPORT),
    # damage reports go to Support (returns + escalation), even with "my parcel" or an order ID
    ("my parcel came broken, what do I do", SUPPORT),
    ("Order NV558721 arrived damaged", SUPPORT),
    ("I got the wrong size in my order", SUPPORT),
    ("The power bank stopped working after a week", SUPPORT),
    ("Remove the broken charger from my cart", ORDER),  # a cart change stays with the Order Agent
    ("Does the support team reply on weekends?", None),  # a question about support, not a request
    # left to the Managing Agent's LLM
    ("Hi there!", None),
    ("thanks!", None),
    ("Please cancel it.", None),                       # a follow-up: depends on the previous turn
    ("What's the capital of France?", None),
    ("How do I clean white leather sneakers?", None),
    ("How do refunds work for my order?", None),       # general question that mentions "my order"
    ("Can I return order NV558721?", None),
    ("What's the refund policy for my order?", None),  # both lists match
    ("This is ridiculous, your service is terrible!", None),
])
def test_only_obvious_messages_are_fast_routed(message, agent):
    assert fast_route(message) == agent


@pytest.fixture()
def fast(client, monkeypatch):
    monkeypatch.setenv("FAST_ROUTING", "true")
    get_settings.cache_clear()


def run(message: str, script: list):
    llm = ScriptedLLM(script)
    return asyncio.run(run_chat(ChatRequest(conversation_id="fast", message=message), llm=llm)), llm


def test_fast_routed_order_question_skips_the_managing_llm_call(fast):
    res, llm = run("Is my order on the way?", [  # no transfer call in the script: Managing isn't asked
        call("list_my_orders"),
        text("Your Travel Backpack is out for delivery and arrives tomorrow."),
    ])
    assert len(llm.calls) == 2 and res.usage and res.usage.llm_calls == 2
    assert res.route == [MANAGING, ORDER] and res.agent == "order"  # the route still shows the handoff
    assert "Managing Agent handed this message to you" in str(llm.calls[0])


def test_fast_routed_events_match_an_llm_handoff(fast):
    events: list[dict] = []
    asyncio.run(run_chat(ChatRequest(conversation_id="fast-ev", message="I want to talk to a human"),
                         llm=ScriptedLLM([call("show_escalation_form"), text("Here's the form.")]),
                         on_event=events.append))
    steps = [e for e in events if e["type"] == "step"]
    assert steps[:3] == [{"type": "step", "agent": "managing"},
                         {"type": "step", "agent": "managing", "handoff": "support"},
                         {"type": "step", "agent": "support"}]


def test_other_messages_still_ask_the_managing_agent(fast):
    res, llm = run("Hi there!", [text("Hi! I can help with orders, your cart, returns and more.")])
    assert len(llm.calls) == 1 and res.route == [MANAGING]


def test_fast_routing_can_be_switched_off(client):  # conftest sets FAST_ROUTING=false
    res, llm = run("Where is order NV558721?", [
        call("transfer_to_order_agent"), call("get_order", order_id="NV558721"), text("It's on the way."),
    ])
    assert len(llm.calls) == 3 and res.route == [MANAGING, ORDER]


def test_warm_up_runs_the_flow_offline(client):
    from app.agents.warmup import warm_up
    assert warm_up() >= 0  # no OPENAI_API_KEY in tests: nothing goes to OpenAI
