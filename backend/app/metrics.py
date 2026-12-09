"""In-process metrics, served at GET /metrics in the Prometheus text format.

No extra dependency: counters and one latency histogram, kept in memory and reset when the process
restarts (Prometheus handles that). Labels are a small fixed set (engine, agent, category...), never
message text or IDs, so the series stay few and hold no personal data.

    novashop_chat_messages_total{engine,agent,outcome}    outcome: answered | fallback | blocked
    novashop_chat_latency_seconds{engine}                  histogram
    novashop_llm_tokens_total{kind} / novashop_llm_calls_total
    novashop_safety_blocks_total{category}
    novashop_replies_masked_total                          sensitive data masked in replies
    novashop_upload_names_replaced_total                   attachment names that read like instructions
    novashop_escalation_emails_total{result,transport}     result: sent | failed | retry_sent | gave_up | interrupted
    novashop_order_actions_total{action,decision}          decision: requested | confirmed | declined | expired | api
    novashop_learned_faqs_total{status}                    status: pending | approved | rejected | refused
    novashop_http_responses_total{method,status_class}

Gauges read at scrape time: queued tickets, answers waiting for review, pending order actions, uptime.
"""

import threading
import time
from collections import defaultdict
from collections.abc import Callable

_lock = threading.Lock()
_started = time.time()
_BUCKETS = (0.05, 0.25, 0.5, 1, 2, 4, 8, 15, 30, 60, 120)

_HELP = {
    "novashop_chat_messages_total": "Chat messages answered, by engine, agent and outcome",
    "novashop_llm_tokens_total": "LLM tokens spent on chat replies",
    "novashop_llm_calls_total": "LLM calls made for chat replies",
    "novashop_safety_blocks_total": "Messages refused by the safety gate",
    "novashop_escalation_emails_total": "Escalation email attempts by result",
    "novashop_order_actions_total": "Order cancel/delete requests and decisions",
    "novashop_learned_faqs_total": "Answers the Support Agent tried to save",
    "novashop_http_responses_total": "HTTP responses by method and status class",
    "novashop_replies_masked_total": "Card numbers, passwords or keys masked in replies before sending",
    "novashop_upload_names_replaced_total": "Attachment names replaced because they read like instructions or private data",
    "novashop_faqs_quarantined_total": "FAQ entries left out of search because they read like instructions",
    "novashop_backup_copies_total": "Encrypted off-machine backup copies by result",
}

Labels = tuple[tuple[str, str], ...]
_counters: dict[str, dict[Labels, float]] = defaultdict(lambda: defaultdict(float))
_hist: dict[Labels, list[float]] = {}  # per label set: bucket counts..., +Inf count, sum
_gauges: dict[str, tuple[str, Callable[[], float]]] = {}


def _key(labels: dict[str, str]) -> Labels:
    return tuple(sorted((k, str(v)) for k, v in labels.items()))


def inc(name: str, value: float = 1, **labels: str) -> None:
    with _lock:
        _counters[name][_key(labels)] += value


def observe_latency(seconds: float, **labels: str) -> None:
    with _lock:
        row = _hist.setdefault(_key(labels), [0.0] * (len(_BUCKETS) + 2))
        for i, bound in enumerate(_BUCKETS):
            if seconds <= bound:
                row[i] += 1
        row[len(_BUCKETS)] += 1
        row[-1] += seconds


def gauge(name: str, help_text: str, read: Callable[[], float]) -> None:
    """Register a value computed when /metrics is read (e.g. tickets waiting for a retry)."""
    _gauges[name] = (help_text, read)


def value(name: str, **labels: str) -> float:
    """A counter's current value (tests and the health endpoint)."""
    with _lock:
        return _counters[name].get(_key(labels), 0.0)


def reset() -> None:
    with _lock:
        _counters.clear()
        _hist.clear()


def _fmt(labels: Labels, extra: tuple[tuple[str, str], ...] = ()) -> str:
    items = labels + extra
    if not items:
        return ""
    return "{" + ",".join(f'{k}="{v.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34))}"'
                          for k, v in items) + "}"


def render() -> str:
    lines: list[str] = []
    with _lock:
        counters = {n: dict(rows) for n, rows in _counters.items()}
        hist = {k: list(v) for k, v in _hist.items()}
    for name in sorted(set(_HELP) | set(counters)):
        lines += [f"# HELP {name} {_HELP.get(name, name)}", f"# TYPE {name} counter"]
        lines += [f"{name}{_fmt(labels)} {v:g}" for labels, v in sorted(counters.get(name, {}).items())]
    name = "novashop_chat_latency_seconds"
    lines += [f"# HELP {name} Time to answer a chat message", f"# TYPE {name} histogram"]
    for labels, row in sorted(hist.items()):
        lines += [f"{name}_bucket{_fmt(labels, (('le', f'{b:g}'),))} {row[i]:g}" for i, b in enumerate(_BUCKETS)]
        lines += [f"{name}_bucket{_fmt(labels, (('le', '+Inf'),))} {row[len(_BUCKETS)]:g}",
                  f"{name}_count{_fmt(labels)} {row[len(_BUCKETS)]:g}", f"{name}_sum{_fmt(labels)} {row[-1]:.6f}"]
    lines += ["# HELP novashop_uptime_seconds Seconds since the API started", "# TYPE novashop_uptime_seconds gauge",
              f"novashop_uptime_seconds {time.time() - _started:.0f}"]
    for name, (help_text, read) in sorted(_gauges.items()):
        try:
            current = read()
        except Exception:  # a locked workbook must not break the scrape
            continue
        lines += [f"# HELP {name} {help_text}", f"# TYPE {name} gauge", f"{name} {current:g}"]
    return "\n".join(lines) + "\n"
