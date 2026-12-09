"""Request ID and rate limiting (pure ASGI middleware, no extra dependencies).

- RequestIdMiddleware: every response carries X-Request-ID (the caller's, or a new one); the ID is in a
  ContextVar so log lines of that request (e.g. the chat summary in chat_service) can include it.
- RateLimitMiddleware: a sliding one-minute window per client IP for POST /api/chat and
  POST /api/attachments; over the limit -> 429 with Retry-After. Limits come from RATE_LIMIT_*_PER_MIN
  (0 = off). State is in memory, so it is per process: fine for this single-process demo.
"""

import time
import uuid
from collections import defaultdict, deque
from contextvars import ContextVar
from threading import Lock

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app import metrics
from app.config import get_settings

REQUEST_ID: ContextVar[str] = ContextVar("request_id", default="-")


def _header(scope: Scope, name: str) -> str:
    key = name.lower().encode()
    return next((v.decode("latin-1") for k, v in scope["headers"] if k == key), "").strip()


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = _header(scope, "x-request-id")[:64] or uuid.uuid4().hex[:12]
        token = REQUEST_ID.set(rid)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                metrics.inc("novashop_http_responses_total", method=scope["method"],
                            status_class=f"{message['status'] // 100}xx")
                message.setdefault("headers", [])
                message["headers"] = [*message["headers"], (b"x-request-id", rid.encode("latin-1"))]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            REQUEST_ID.reset(token)


# path -> (settings field with the per-minute limit, what the customer is told)
LIMITED = {
    "/api/chat": ("rate_limit_chat_per_min", "messages"),
    "/api/chat/stream": ("rate_limit_chat_per_min", "messages"),
    "/api/attachments": ("rate_limit_uploads_per_min", "uploads"),
}


class RateLimitMiddleware:
    WINDOW = 60.0

    def __init__(self, app: ASGIApp):
        self.app = app
        self._hits: dict[tuple, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def _allow(self, key: tuple, limit: int) -> float:
        """0 if allowed (and counted), else the seconds until the oldest hit leaves the window."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.WINDOW:
                hits.popleft()
            if len(hits) >= limit:
                return self.WINDOW - (now - hits[0])
            hits.append(now)
            return 0.0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        rule = LIMITED.get(scope.get("path", "").rstrip("/")) if scope["type"] == "http" and scope.get("method") == "POST" else None
        if rule:
            field, what = rule
            limit = getattr(get_settings(), field)
            if limit > 0:
                client = (scope.get("client") or ("?", 0))[0]
                wait = self._allow((field, client), limit)
                if wait:
                    seconds = max(1, int(wait + 0.999))
                    await JSONResponse(
                        {"detail": f"Too many {what} in a minute (limit {limit}). Please wait {seconds} s and try again."},
                        status_code=429, headers={"Retry-After": str(seconds)},
                    )(scope, receive, send)
                    return
        await self.app(scope, receive, send)
