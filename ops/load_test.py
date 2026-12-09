"""Load test: how many customers can chat at once before replies slow down.

    cd backend
    .venv\\Scripts\\python ../ops/load_test.py                       # starts its own API (rules engine, temp data)
    .venv\\Scripts\\python ../ops/load_test.py --url http://localhost:8000 --levels 1,5,10
    .venv\\Scripts\\python ../ops/load_test.py --engine agents --levels 1,2,4 --duration 60   # real OpenAI cost

Each level runs N simulated customers for --duration seconds. A customer sends a realistic mix of
requests one after another (chat messages, order lookups, the cart, FAQ search, an add-to-cart) with
no pause, so N is "requests in flight at once". It reports requests/s, p50/p95/p99 latency and errors
per level, and stops climbing once p95 passes --slo or errors pass 1%.

Without --url it starts uvicorn on a free port on a temp copy of the sample data, with the keyword
router (CHAT_ENGINE=rules, no OpenAI calls): that measures the API and the Excel store. The rate limit
is turned off for the run. Results: ops/LOAD_TEST.md (and printed).
"""

import argparse
import asyncio
import os
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

OPS = Path(__file__).resolve().parent
BACKEND = OPS.parent / "backend"

MESSAGES = ["Where is my order NV558721?", "What is your return policy?", "show my cart",
            "How long do refunds take?", "Do you ship internationally?", "track NV561230", "hi"]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_api(engine: str) -> tuple[subprocess.Popen, str]:
    port = _free_port()
    env = {**os.environ, "DATA_DIR": tempfile.mkdtemp(prefix="nova-load-"), "CHAT_ENGINE": engine,
           "RATE_LIMIT_CHAT_PER_MIN": "0", "RATE_LIMIT_UPLOADS_PER_MIN": "0", "GMAIL_USER": "", "SUPPORT_INBOX": "",
           "RAG_EMBEDDINGS": "hash" if engine == "rules" else os.environ.get("RAG_EMBEDDINGS", ""),
           "SAFETY_MODERATION": "false", "BACKUP_INTERVAL_H": "0", "ESCALATION_RETRY_INTERVAL_S": "0",
           "LOG_LEVEL": "WARNING"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                            cwd=BACKEND, env=env)
    url = f"http://127.0.0.1:{port}"
    for _ in range(240):
        try:
            if httpx.get(url + "/api/health", timeout=1).status_code == 200:
                return proc, url
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    proc.kill()
    raise SystemExit("The API did not start")


async def customer(client: httpx.AsyncClient, n: int, until: float, out: list[tuple[str, float, bool]]) -> None:
    rnd = random.Random(n)
    conv = f"load-{n}-{rnd.random():.6f}"
    while time.perf_counter() < until:
        kind = rnd.choices(["chat", "order", "cart", "faq", "add"], weights=[5, 2, 2, 2, 1])[0]
        started = time.perf_counter()
        try:
            if kind == "chat":
                r = await client.post("/api/chat", json={"conversation_id": conv, "message": rnd.choice(MESSAGES)})
            elif kind == "order":
                r = await client.get("/api/orders/NV558721")
            elif kind == "cart":
                r = await client.get("/api/cart")
            elif kind == "faq":
                r = await client.get("/api/faqs", params={"q": "refund"})
            else:
                r = await client.post("/api/cart/items", json={"product_id": "P-1021", "quantity": 1})
            ok = r.status_code < 400
        except httpx.HTTPError:
            ok = False
        out.append((kind, time.perf_counter() - started, ok))


def pctl(xs: list[float], p: float) -> float:
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else 0.0


async def run_level(url: str, users: int, duration: float) -> dict:
    out: list[tuple[str, float, bool]] = []
    limits = httpx.Limits(max_connections=users + 5, max_keepalive_connections=users + 5)
    async with httpx.AsyncClient(base_url=url, timeout=120, limits=limits) as client:
        until = time.perf_counter() + duration
        await asyncio.gather(*(customer(client, n, until, out) for n in range(users)))
    lat = sorted(x[1] for x in out)
    chat = sorted(x[1] for x in out if x[0] == "chat")
    errors = sum(not x[2] for x in out)
    return {"users": users, "requests": len(out), "rps": round(len(out) / duration, 1),
            "p50_ms": round(1000 * statistics.median(lat)) if lat else 0, "p95_ms": round(1000 * pctl(lat, 0.95)),
            "p99_ms": round(1000 * pctl(lat, 0.99)), "chat_p95_ms": round(1000 * pctl(chat, 0.95)),
            "error_pct": round(100 * errors / len(out), 2) if out else 100.0}


def write_report(rows: list[dict], engine: str, duration: float, slo_ms: int, capacity: int | None) -> str:
    L = ["# Load test", "",
         f"Run: **{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}** · engine `{engine}` · {duration:g} s per level · "
         f"target p95 ≤ {slo_ms} ms, errors ≤ 1% · {os.cpu_count()} CPU cores, one uvicorn worker", "",
         "Generated by `python ../ops/load_test.py` (from `backend/`). Each simulated customer sends requests back to "
         "back: chat messages (5 in 12), order lookups, cart views, FAQ searches and add-to-cart (1 in 12).", "",
         "| Customers at once | Requests | Requests/s | p50 | p95 | p99 | Chat p95 | Errors |",
         "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        mark = "" if r["p95_ms"] <= slo_ms and r["error_pct"] <= 1 else " ⚠"
        L.append(f"| {r['users']}{mark} | {r['requests']} | {r['rps']} | {r['p50_ms']} ms | {r['p95_ms']} ms | "
                 f"{r['p99_ms']} ms | {r['chat_p95_ms']} ms | {r['error_pct']}% |")
    L += ["", f"**Within target up to {capacity} customers at once.**" if capacity else
          "**No level met the target.**", ""]
    return "\n".join(L)


async def main_async(args: argparse.Namespace) -> None:
    proc = None
    url = args.url
    if not url:
        proc, url = start_api(args.engine)
    try:
        async with httpx.AsyncClient(base_url=url, timeout=30) as c:  # warm up (FAQ index, first imports)
            for m in MESSAGES:
                await c.post("/api/chat", json={"conversation_id": "warmup", "message": m})
        rows: list[dict] = []
        capacity = None
        for users in [int(x) for x in args.levels.split(",")]:
            r = await run_level(url, users, args.duration)
            rows.append(r)
            print(f"  {users:3} customers: {r['rps']:7} req/s  p50 {r['p50_ms']:5} ms  p95 {r['p95_ms']:5} ms  "
                  f"errors {r['error_pct']}%")
            if r["p95_ms"] > args.slo or r["error_pct"] > 1:
                break
            capacity = users
        report = write_report(rows, args.engine if not args.url else "as configured", args.duration, args.slo, capacity)
        if not args.no_report:
            (OPS / "LOAD_TEST.md").write_text(report, encoding="utf-8")
        print(report)
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=20)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # the report has ≤ and ⚠ (Windows consoles default to cp1252)
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", help="test a running API instead of starting one")
    p.add_argument("--engine", choices=["rules", "agents"], default="rules")
    p.add_argument("--levels", default="1,5,10,20,40,80", help="customers at once, comma-separated")
    p.add_argument("--duration", type=float, default=20, help="seconds per level")
    p.add_argument("--slo", type=int, default=1000, help="p95 target in ms")
    p.add_argument("--no-report", action="store_true", help="don't write ops/LOAD_TEST.md")
    asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    main()
