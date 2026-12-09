import secrets
from datetime import UTC, date, datetime, timedelta


def now_iso(offset: timedelta | None = None) -> str:
    """Current UTC time as ISO 8601 with a Z suffix, e.g. 2026-12-06T08:17:00Z."""
    t = datetime.now(UTC).replace(microsecond=0)
    if offset:
        t += offset
    return t.isoformat().replace("+00:00", "Z")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def day_only(value: str | None) -> str:
    """'2026-12-07T20:00:00Z' -> 'Mon, Dec 7' (same as dayOnly in the UI)."""
    dt = parse_iso(value)
    return f"{dt:%a, %b} {dt.day}" if dt else "—"


def relative_day(value: str | None, today: date | None = None) -> str | None:
    """'2026-12-07T20:00:00Z' -> 'Mon, Dec 7 (tomorrow)', compared with today's date in UTC."""
    dt = parse_iso(value)
    if not dt:
        return None
    today = today or datetime.now(UTC).date()
    delta = (dt.astimezone(UTC).date() - today).days
    label = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(delta)
    if label is None:
        label = f"in {delta} days" if delta > 0 else f"{-delta} days ago"
    return f"{day_only(value)} ({label})"


def is_overdue(status: str, eta: str | None, today: date | None = None) -> bool:
    """An open order whose expected delivery day has already passed (it is running late)."""
    dt = parse_iso(eta)
    if not dt or status in ("delivered", "cancelled"):
        return False
    return dt.astimezone(UTC).date() < (today or datetime.now(UTC).date())


def _indian_digits(n: int) -> str:
    """12499 -> "12,499", 1249999 -> "12,49,999" (lakh and crore grouping)."""
    head, tail = str(n)[:-3], str(n)[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + groups + [tail])


def money(amount: float, currency: str = "INR") -> str:
    """₹12,499 (rupees: Indian grouping, paise only when there are any); $12,499.00 for other currencies."""
    symbol = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹"}.get(currency, currency + " ")
    sign = "-" if amount < 0 else ""
    if currency == "INR":
        paise = round(abs(amount) * 100)
        rupees, rest = divmod(paise, 100)
        return f"{sign}{symbol}{_indian_digits(rupees)}" + (f".{rest:02d}" if rest else "")
    return f"{sign}{symbol}{abs(amount):,.2f}"


def short_id(prefix: str = "", length: int = 8) -> str:
    return prefix + secrets.token_hex(length)[:length]


def digits(n: int) -> str:
    return "".join(secrets.choice("0123456789") for _ in range(n))
