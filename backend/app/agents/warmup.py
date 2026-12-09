"""Startup warm-up, so the first chat message after the server starts isn't the slow one.

Measured on the first message after a start (or a `uvicorn --reload`): importing CrewAI about 10 s,
building the first flow about 5 s, the first crew kickoff about 1.5 s, all before the Managing
Agent's LLM call. Afterwards the same message takes about 4 s. warm_up() pays that once, at startup,
in a background thread: it imports CrewAI, creates the OpenAI LLM clients and runs one whole flow with
an offline stand-in LLM (no OpenAI call, no tokens, nothing saved).
"""

import asyncio
import logging
import time
from typing import Any

log = logging.getLogger(__name__)


def warm_up() -> float:
    """Load and exercise the agent stack once. Returns the seconds it took."""
    started = time.perf_counter()
    from crewai.llms.base_llm import BaseLLM

    from app.agents.crew import SupportFlow
    from app.agents.runner import get_llm, get_stream_llm
    from app.config import get_settings

    class OfflineLLM(BaseLLM):
        """Answers every call with a short text: the Managing Agent replies itself and the flow ends."""

        def __init__(self, **kwargs: Any):
            super().__init__(model=get_settings().openai_model, **kwargs)  # same model name as the real LLM

        def supports_function_calling(self) -> bool:
            return True

        def call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            return "Hello!"

        async def acall(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            return "Hello!"

    if get_settings().openai_api_key:  # the OpenAI clients (no request is sent)
        get_llm()
        get_stream_llm()
    flow = SupportFlow(OfflineLLM())
    asyncio.run(flow.kickoff_async(inputs={"message": "hi", "history": []}))
    return time.perf_counter() - started


def warm_up_logged() -> None:
    try:
        log.info("Agents warmed up in %.1fs (CrewAI loaded, one offline run)", warm_up())
    except Exception:
        log.exception("Agent warm-up failed; the first chat message will load the agents instead")
