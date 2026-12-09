"""Send an escalation email through a Gmail MCP server (the app is the MCP client).

The server is started over stdio with GMAIL_MCP_COMMAND (default: the Gmail MCP server
@olaservo/server-gmail-autoauth-mcp, run with npx) and its GMAIL_MCP_TOOL tool (default "send_email")
is called with the arguments the common Gmail MCP servers share:

    {"to": [inbox], "subject": str, "body": str, "attachments": [absolute file paths]}

The server holds the Google sign-in (OAuth, gmail.send scope); this app never sees a Google password
or token. One short-lived server process is started per email, so nothing stays running between
escalations. Any failure (server can't start, tool missing, tool reports an error, timeout) raises
GmailMcpError; the caller keeps the ticket as "queued" with the error.
"""

import asyncio
import os
import shlex
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import get_settings


class GmailMcpError(RuntimeError):
    pass


def _text(result) -> str:
    return "\n".join(getattr(c, "text", "") for c in result.content).strip()


async def _send(command: list[str], tool: str, arguments: dict) -> str:
    # Write tools are opt-in in some Gmail MCP servers (e.g. the default one); other servers ignore it.
    env = {**os.environ, "GMAIL_ENABLE_WRITE_TOOLS": "true"}
    params = StdioServerParameters(command=command[0], args=command[1:], env=env)
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = {t.name for t in (await session.list_tools()).tools}
        if tool not in tools:
            raise GmailMcpError(f"The Gmail MCP server has no '{tool}' tool (it offers: {', '.join(sorted(tools)) or 'none'}). "
                                "Authorise it with the gmail.send scope and set GMAIL_MCP_TOOL if the name differs.")
        result = await session.call_tool(tool, arguments)
        if result.isError:
            raise GmailMcpError(f"{tool} failed: {_text(result) or 'no details'}")
        return _text(result)


def send_email(to: str, subject: str, body: str, attachments: list[Path]) -> str:
    """Send one email through the Gmail MCP server; returns the server's reply (e.g. the message ID)."""
    s = get_settings()
    command = shlex.split(s.gmail_mcp_command)
    if not command:
        raise GmailMcpError("GMAIL_MCP_COMMAND is empty")
    arguments: dict = {"to": [to], "subject": subject, "body": body}
    if attachments:
        arguments["attachments"] = [str(p.resolve()) for p in attachments]
    # A fresh event loop in its own thread: callers are sync code that may already run inside a loop
    # (CrewAI tool threads), where asyncio.run would fail.
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(asyncio.run, asyncio.wait_for(_send(command, s.gmail_mcp_tool, arguments),
                                                            s.gmail_mcp_timeout_s))
        try:
            return future.result()
        except Exception as e:  # noqa: BLE001 - the MCP client's task groups wrap errors in ExceptionGroups
            cause = _root(e)
            if isinstance(cause, GmailMcpError):
                raise cause from None
            if isinstance(cause, TimeoutError):
                raise GmailMcpError(f"The Gmail MCP server didn't answer within {s.gmail_mcp_timeout_s:.0f} s") from e
            raise GmailMcpError(f"Gmail MCP server error: {type(cause).__name__}: {cause}") from e


def _root(e: BaseException) -> BaseException:
    """The first real error inside (possibly nested) exception groups."""
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    return e
