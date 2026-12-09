"""NovaShop's agent tools as Model Context Protocol (MCP) servers.

The same functions the CrewAI agents call (app/agents/tools) are offered to any MCP client: Claude
Desktop, Cursor, the MCP Inspector or another agent framework. Two servers, one per specialist:

    orders    the Order Agent's tools: orders, cart, catalog, substitutes (13 tools)
    support   the Support Agent's tools: hybrid-RAG FAQ search and escalation to a human by email

Left out on purpose: the transfer tools (handoffs inside the crew), show_escalation_form (a form in
NovaShop's own chat UI) and record_answer (it writes to the FAQ knowledge base, which only the Support
Agent's checked flow may do).

Like the API, the server acts for the one demo customer (app/customer.py): it's a local demo, not
authentication. Results are the trimmed JSON the agents read (for_model).

    cd backend
    python -m app.mcp_server orders --user u02                 # stdio (Claude Desktop, Cursor)
    python -m app.mcp_server support --transport streamable-http --port 8765
"""

import argparse
import inspect
import os
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from app.agents.tools import ORDER_TOOLS, escalate_to_human, for_model, search_faqs
from app.customer import CUSTOMER

SERVERS: dict[str, tuple[str, list[Callable[..., str]]]] = {
    "orders": ("Look up and manage the customer's NovaShop orders, cart and the product catalog.",
               ORDER_TOOLS),
    "support": ("Search NovaShop's FAQ knowledge base (vector + keyword search) and escalate a case to the human "
                "support team by email.", [search_faqs, escalate_to_human]),
}


def _as_tool(fn: Callable[..., str]) -> Callable[..., str]:
    """`fn` returning what the agents read. Keeps the name, docstring and signature, which FastMCP turns
    into the tool's schema."""
    @wraps(fn)
    def run(*args: Any, **kwargs: Any) -> str:
        return for_model(fn(*args, **kwargs))
    run.__signature__ = inspect.signature(fn)  # type: ignore[attr-defined]
    return run


def build_server(name: str, **settings: Any) -> FastMCP:
    if name not in SERVERS:
        raise ValueError(f"Unknown server '{name}'. Choose one of: {', '.join(SERVERS)}.")
    instructions, tools = SERVERS[name]
    server = FastMCP(f"novashop-{name}", instructions=f"{instructions} Acting for {CUSTOMER.name}.", **settings)
    for fn in tools:
        server.add_tool(_as_tool(fn), name=fn.__name__, description=inspect.getdoc(fn))
    return server


def _prepare_data() -> None:
    """What the API does at startup: create missing workbooks and move the sample dates to today."""
    from app import sample_dates, seed
    seed.ensure_data()
    sample_dates.refresh()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.mcp_server", description=__doc__.split("\n\n")[0])
    parser.add_argument("server", choices=sorted(SERVERS))
    parser.add_argument("--transport", default="stdio", choices=["stdio", "streamable-http", "sse"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    # MCP clients start the server from anywhere: run from backend/ so .env and data/ are found
    os.chdir(Path(__file__).resolve().parents[1])
    from app.config import get_settings
    get_settings.cache_clear()
    _prepare_data()
    server = build_server(args.server, host=args.host, port=args.port)
    server.run(transport=args.transport)


if __name__ == "__main__":
    main()
