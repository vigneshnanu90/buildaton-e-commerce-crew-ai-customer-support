"""The agent tools as MCP servers (app/mcp_server.py), called through a real MCP client session."""

import json
import os
import sys
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session

from app.agents.tools import ORDER_TOOLS
from app.mcp_server import build_server

BACKEND = Path(__file__).resolve().parents[1]


async def _call(server: str, tool: str, args: dict | None = None):
    mcp = build_server(server)
    async with create_connected_server_and_client_session(mcp._mcp_server) as session:
        result = await session.call_tool(tool, args or {})
    return json.loads(result.content[0].text)


def call(server: str, tool: str, args: dict | None = None):
    return anyio.run(_call, server, tool, args)


async def _tool_names(server: str) -> list[str]:
    async with create_connected_server_and_client_session(build_server(server)._mcp_server) as session:
        return [t.name for t in (await session.list_tools()).tools]


def test_servers_offer_the_specialists_tools(client):
    orders = anyio.run(_tool_names, "orders")
    assert sorted(orders) == sorted(f.__name__ for f in ORDER_TOOLS)
    support = anyio.run(_tool_names, "support")
    assert sorted(support) == ["escalate_to_human", "search_faqs"]
    # crew-internal and UI-only tools stay out
    assert not {"transfer_to_order_agent", "record_answer", "show_escalation_form"} & set(orders + support)


def test_tool_schema_comes_from_the_function(client):
    async def schema():
        async with create_connected_server_and_client_session(build_server("orders")._mcp_server) as session:
            return {t.name: t for t in (await session.list_tools()).tools}
    tools = anyio.run(schema)
    assert tools["get_order"].inputSchema["required"] == ["order_id"]
    assert "order" in (tools["get_order"].description or "").lower()


def test_tools_act_for_the_customer(client):
    orders = call("orders", "list_my_orders")
    assert len(orders) == 16 and {o["order_id"] for o in orders} == {o["order_id"] for o in client.get("/api/orders").json()}
    assert "error" in call("orders", "get_order", {"order_id": "NV000000"})


def test_cart_changes_go_to_the_customers_cart(client):
    product = call("orders", "list_products", {"query": "yoga mat"})[0]["product_id"]
    call("orders", "add_to_cart", {"product": product})
    assert any(i["product_id"] == product for i in call("orders", "view_cart")["items"])
    assert any(i["product_id"] == product for i in client.get("/api/cart").json()["items"])


def test_support_server_searches_the_faqs_and_escalates(client):
    found = call("support", "search_faqs", {"query": "How do returns work?"})
    assert found["matches"] and found["match"] in ("strong", "weak")
    ticket = call("support", "escalate_to_human", {"subject": "Damaged parcel", "message": "The box arrived crushed."})
    assert ticket["ticket_id"] and ticket["status"] == "queued"  # no Gmail credentials in tests
    assert ticket["ticket_id"] in [t["ticket_id"] for t in client.get("/api/escalations").json()]


def test_unknown_server_is_refused():
    with pytest.raises(ValueError):
        build_server("payments")


def test_runs_as_a_stdio_server(client, tmp_path):
    """The command a client like Claude Desktop runs: python -m app.mcp_server support."""
    env = {**os.environ, "DATA_DIR": str(tmp_path), "OPENAI_API_KEY": "", "RAG_EMBEDDINGS": "hash",
           "GMAIL_USER": "", "GMAIL_APP_PASSWORD": ""}
    params = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server", "orders"],
                                   cwd=str(BACKEND), env=env)

    async def session():
        async with stdio_client(params) as (read, write), ClientSession(read, write) as s:
            await s.initialize()
            tools = await s.list_tools()
            result = await s.call_tool("list_my_orders", {})
            return len(tools.tools), json.loads(result.content[0].text)
    count, orders = anyio.run(session)
    assert count == len(ORDER_TOOLS) and orders
