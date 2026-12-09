"""Builds the CrewAI agents for one message: each gets its tools (logged to the run log) and the
transfer tools it may hand off with."""

import contextvars
from collections.abc import Callable
from datetime import date
from functools import wraps
from typing import Any

from crewai import Agent
from crewai.llms.base_llm import BaseLLM
from crewai.tools import BaseTool, tool

from app.agents.tools import ORDER_TOOLS, SUPPORT_TOOLS, for_model
from app.config import get_settings
from app.customer import CUSTOMER

from .prompts import HANDOFF_TO, MANAGING, MANAGING_PROMPT, ORDER, ORDER_PROMPT, STYLE, SUPPORT, SUPPORT_PROMPT
from .runlog import RunLog

AGENTS: dict[str, dict[str, Any]] = {
    MANAGING: dict(role="Managing Agent",
                   goal=("Reply yourself to greetings, thanks, small talk and off-topic questions; hand every "
                         "order, cart or support question to the right specialist with a transfer tool."),
                   prompt=MANAGING_PROMPT, tools=[], handoffs=[ORDER, SUPPORT]),
    ORDER: dict(role="Order Agent", goal="Answer and act on the customer's orders (.xlsx) and shopping cart.",
                prompt=ORDER_PROMPT, tools=ORDER_TOOLS, handoffs=[SUPPORT, MANAGING]),
    SUPPORT: dict(role="Support Agent", goal="Answer from the FAQ knowledge base (RAG) and escalate by Gmail.",
                  prompt=SUPPORT_PROMPT, tools=SUPPORT_TOOLS, handoffs=[ORDER, MANAGING]),
}


def _context() -> str:
    s, user = get_settings(), CUSTOMER
    return (f"Store: NovaShop. Customer: {user.name} <{user.email}>, default shipping address "
            f"{user.address}. Today is {date.today():%A, %B %d, %Y}. Currency: {s.currency}. You only ever see "
            "and change this customer's orders, cart and tickets.")


def _logged_tool(fn: Callable[..., str], agent: str, log: RunLog) -> BaseTool:
    """A CrewAI tool for one function in app/agents/tools.py that records each call and its result.
    The tool runs in the context of the request it was built for (its user from app/users.py and its
    conversation): CrewAI may call tools from worker threads, which wouldn't inherit that context."""
    request_context = contextvars.copy_context()

    @wraps(fn)  # keeps name, docstring and signature, which CrewAI turns into the tool schema
    def run(*args: Any, **kwargs: Any) -> str:
        try:
            result = request_context.copy().run(fn, *args, **kwargs)
        except Exception as e:
            log.add(agent, "tool", fn.__name__, str(e), is_error=True)
            raise
        log.add(agent, "tool", fn.__name__, result)  # full result: the UI cards are built from it
        return for_model(result)                      # trimmed copy for the model (fewer tokens)
    return tool(fn.__name__)(run)


def _handoff_tool(source: str, target: str, log: RunLog) -> BaseTool:
    """CrewAI's equivalent of a handoff: the tool result becomes the agent's answer (its turn ends)
    and the SupportFlow router starts `target` next."""
    def transfer() -> str:
        log.handoff = target
        log.add(source, "handoff", target)
        return f"Transferred to {target}."
    transfer.__doc__ = (f"Hand the conversation to {HANDOFF_TO[target]}. Call it on its own and don't "
                        "write a reply: that agent answers the customer.")
    return tool(f"transfer_to_{target}", result_as_answer=True)(transfer)


def build_agents(llm: BaseLLM, log: RunLog) -> dict[str, Agent]:
    """Fresh agents per message (their tools write to this message's log); the LLM is shared."""
    context = _context()
    agents = {}
    for name, spec in AGENTS.items():
        tools = [_logged_tool(f, name, log) for f in spec["tools"]]
        tools += [_handoff_tool(name, target, log) for target in spec["handoffs"]]
        agents[name] = Agent(
            role=spec["role"], goal=spec["goal"],
            # the per-user, per-day context goes last so the long fixed part stays identical between
            # calls and OpenAI's prompt cache can bill it at the cached rate
            backstory=f"{spec['prompt']}\n{STYLE}\n{context}",
            tools=tools, llm=llm,
            allow_delegation=False,  # routing is done with the transfer tools above
            cache=False,             # never reuse a tool result: "add it again" must add again
            max_iter=get_settings().agent_max_iter, verbose=False,
            # CrewAI's context-window checks ask OpenAI's token-count endpoint before every LLM call and
            # for every tool result: an extra HTTP request (about 0.4 s) each time. Our requests are a few
            # thousand tokens (history capped at chat_history_turns, tool results trimmed by for_model),
            # far below the model's window, so they never trigger: skip them.
            respect_context_window=False, use_better_compaction=False,
        )
    return agents


def _task_description(history: list[tuple[str, str]], message: str, handed_by: str | None) -> str:
    lines = []
    if history:
        lines.append("Conversation so far:")
        lines += [f"{'Customer' if role == 'user' else 'NovaShop support'}: {text}" for role, text in history]
        lines.append("")
    lines.append(f"Customer's new message: {message}")
    if handed_by:
        lines.append(f"\nThe {AGENTS[handed_by]['role']} handed this message to you. Handle it now with your tools.")
    return "\n".join(lines)
