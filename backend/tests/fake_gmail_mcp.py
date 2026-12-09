"""A stand-in Gmail MCP server for the tests: same send_email tool shape as the common Gmail MCP servers,
but it writes each email to the JSON-lines file FAKE_GMAIL_OUTBOX instead of sending it.

FAKE_GMAIL_FAIL=1 makes send_email report an error, as a server without the gmail.send scope does.
"""

import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

server = FastMCP("fake-gmail")


@server.tool()
def send_email(to: list[str], subject: str, body: str, attachments: list[str] | None = None) -> str:
    """Send an email."""
    if os.environ.get("FAKE_GMAIL_FAIL") == "1":
        raise ValueError("Insufficient Permission: the gmail.send scope was not granted")
    files = [{"path": p, "size": Path(p).stat().st_size} for p in attachments or []]
    with open(os.environ["FAKE_GMAIL_OUTBOX"], "a", encoding="utf-8") as out:
        out.write(json.dumps({"to": to, "subject": subject, "body": body, "attachments": files,
                              "write_tools": os.environ.get("GMAIL_ENABLE_WRITE_TOOLS")}) + "\n")
    return "Email sent successfully with ID: 18c0ffee"


if __name__ == "__main__":
    server.run()
