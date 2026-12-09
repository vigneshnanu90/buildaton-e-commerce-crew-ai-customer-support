"""Recovery drill: break things on purpose and time how the app recovers.

    cd backend
    .venv\\Scripts\\python ../ops/drill.py          # writes ops/RESTORE_DRILL.md (and prints it)

Runs on a temp copy of the sample data (backend/data is never touched) and calls the same code the API
and scripts/backup.py use. No OpenAI or Gmail: the email transport is replaced by a recorder, so the
drill can count exactly how many emails each ticket produced.

Scenarios:
1. Data loss: orders.xlsx is overwritten with garbage; restore the latest backup.
2. A damaged backup: one byte of a backed-up file is changed; verify must catch it and restore must refuse.
3. Machine lost: only the encrypted off-machine copy survives; import it with the key and restore.
4. The API stops while an escalation email is going out; after the restart nobody gets it twice.
5. Gmail is down when a ticket is opened; after a restart the queued ticket is emailed exactly once.
"""

import hashlib
import os
import shutil
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

OPS = Path(__file__).resolve().parent
BACKEND = OPS.parent / "backend"
sys.path.insert(0, str(BACKEND))

WORK = Path(tempfile.mkdtemp(prefix="novashop-drill-"))
os.environ.update({"DATA_DIR": str(WORK / "data"), "GMAIL_USER": "", "BACKUP_COPY_DIR": "", "BACKUP_ENCRYPTION_KEY": "",
                   "BACKUP_INTERVAL_H": "0", "OPENAI_API_KEY": ""})

from app import seed  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.errors import ConflictError  # noqa: E402
from app.schemas.escalations import EscalationRequest  # noqa: E402
from app.services import backup_service, escalation_service, orders_service  # noqa: E402

results: list[tuple[str, str, bool, float]] = []  # scenario, what happened, passed, seconds


def record(scenario: str, outcome: str, passed: bool, seconds: float) -> None:
    results.append((scenario, outcome, passed, seconds))
    print(f"  {'PASS' if passed else 'FAIL'}  {scenario}: {outcome} ({seconds * 1000:.0f} ms)")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot() -> tuple[int, str]:
    orders = orders_service.list_orders()
    return len(orders), ",".join(sorted(f"{o.order_id}:{o.status}" for o in orders))


def data_loss() -> None:
    before = snapshot()
    t = time.perf_counter()
    backup = backup_service.create("drill")
    took_backup = time.perf_counter() - t
    orders = get_settings().orders_path
    orders.write_bytes(b"not a workbook any more")  # the disaster
    try:
        orders_service.list_orders()
        broken = False
    except Exception:
        broken = True
    t = time.perf_counter()
    backup_service.restore(backup["name"])
    took = time.perf_counter() - t
    after = snapshot()
    record("1. Data loss", f"orders.xlsx destroyed (reads failing: {broken}); restored {before[0]} orders, "
           f"identical to before: {after == before}; backup took {took_backup * 1000:.0f} ms", broken and after == before, took)


def damaged_backup() -> None:
    backup = backup_service.create("drill-damaged")
    folder = get_settings().backups_dir / backup["name"]
    victim = folder / "orders.xlsx"
    raw = bytearray(victim.read_bytes())
    raw[len(raw) // 2] ^= 0xFF  # one flipped byte
    victim.write_bytes(bytes(raw))
    data_before = sha(get_settings().orders_path)
    t = time.perf_counter()
    bad = backup_service.verify(backup["name"])
    try:
        backup_service.restore(backup["name"])
        refused = False
    except ConflictError:
        refused = True
    took = time.perf_counter() - t
    untouched = sha(get_settings().orders_path) == data_before
    record("2. Damaged backup", f"verify flagged {bad}; restore refused: {refused}; live data untouched: {untouched}",
           bad == ["orders.xlsx"] and refused and untouched, took)


def machine_lost() -> None:
    s = get_settings()
    key = backup_service.generate_key()
    s.backup_encryption_key = key
    copies = WORK / "offsite"
    before = snapshot()
    backup = backup_service.create("drill-offsite")
    t = time.perf_counter()
    copy = backup_service.export_copy(backup["name"], to=copies)
    took_export = time.perf_counter() - t
    shutil.rmtree(s.backups_dir)  # the machine is gone: no local backups,
    for f in s.resolved_data_dir.glob("*.xlsx"):
        f.unlink()  # and no data
    try:
        backup_service.import_copy(copy, key=backup_service.generate_key())
        wrong_key_refused = False
    except ConflictError:
        wrong_key_refused = True
    t = time.perf_counter()
    name = backup_service.import_copy(copy, key=key)
    backup_service.restore(name)
    took = time.perf_counter() - t
    after = snapshot()
    record("3. Machine lost", f"encrypted copy {copy.stat().st_size // 1024} KB (export {took_export * 1000:.0f} ms); "
           f"wrong key refused: {wrong_key_refused}; {after[0]} orders back, identical: {after == before}",
           wrong_key_refused and after == before, took)


TICKET = EscalationRequest(name="Drill Customer", email="drill@example.com", subject="Damaged item",
                           message="It arrived broken (recovery drill).")


def with_gmail(sender) -> None:
    s = get_settings()
    s.support_inbox, s.gmail_transport = "support@example.com", "mcp"
    escalation_service._send = sender


def crash_mid_send() -> None:
    sent: list[str] = []

    def dies(ticket_id, req, files):
        raise SystemExit("the API process stops while the email is going out")
    with_gmail(dies)
    try:
        escalation_service.create_escalation(TICKET)
    except SystemExit:
        pass
    stuck = [t for t in escalation_service.list_escalations() if t.status == "sending"]

    def records(ticket_id, req, files):
        sent.append(ticket_id)
    with_gmail(records)  # the restarted API, Gmail working again
    get_settings().escalation_sending_stale_s = 0
    t = time.perf_counter()
    counts = escalation_service.retry_queued(force=True)
    took = time.perf_counter() - t
    ticket_id = stuck[0].ticket_id if stuck else "?"
    flagged = escalation_service.get_escalation(ticket_id).status == "needs_check"
    escalation_service.resend(ticket_id)  # a person checked the inbox: it never arrived
    record("4. Crash while emailing", f"ticket saved before the send ({len(stuck)} left 'sending'); after the restart "
           f"it was flagged needs_check: {flagged}, emails sent automatically: {counts['sent']}; after the inbox "
           f"check and a resend: {sent.count(ticket_id)} email in all",
           len(stuck) == 1 and flagged and counts["sent"] == 0 and sent.count(ticket_id) == 1, took)


def queued_survives_restart() -> None:
    sent: list[str] = []

    def down(ticket_id, req, files):
        raise OSError("Gmail is down")
    with_gmail(down)
    ticket = escalation_service.create_escalation(TICKET.model_copy(update={"subject": "Missing refund"}))

    def records(ticket_id, req, files):
        sent.append(ticket_id)
    with_gmail(records)  # restarted, Gmail back
    t = time.perf_counter()
    escalation_service.retry_queued(force=True)
    escalation_service.retry_queued(force=True)  # a second loop run must not send it again
    took = time.perf_counter() - t
    status = escalation_service.get_escalation(ticket.ticket_id).status
    record("5. Gmail down, then a restart", f"ticket {ticket.status} while Gmail was down; after the restart: {status}, "
           f"{sent.count(ticket.ticket_id)} email after two retry runs",
           ticket.status == "queued" and status == "sent" and sent.count(ticket.ticket_id) == 1, took)


def write_report() -> str:
    s = get_settings()
    passed = sum(r[2] for r in results)
    lines = [
        "# Recovery drill",
        "",
        f"Run: **{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}** · `python ../ops/drill.py` (from backend/) · "
        f"temp copy of the sample data · **{passed}/{len(results)} passed**",
        "",
        "| Scenario | What happened | Result | Time |",
        "|---|---|---|---|",
    ]
    for name, outcome, ok, secs in results:
        lines.append(f"| {name} | {outcome} | {'pass' if ok else '**FAIL**'} | {secs * 1000:.0f} ms |")
    lines += [
        "",
        "## Recovery targets",
        "",
        f"- **Data lost (RPO):** at most the time since the last backup: one is taken at startup when due and every "
        f"{s.backup_interval_h or 24} h (BACKUP_INTERVAL_H), plus one before every restore. Run "
        "`python scripts/backup.py create` before risky changes to make it zero.",
        "- **Time to restore (RTO):** the restore itself takes about a second or less on this data (above); "
        "the practical target is about 15 minutes including deciding which backup to use (ops/RUNBOOK.md).",
        "- **Emails:** at most once per ticket. A send cut off by a crash is flagged `needs_check` for a person; "
        "it is never retried automatically.",
        "",
        "Times are on the developer laptop (Windows 11, sample data: 16 orders, 2 workbooks, FAQ documents).",
    ]
    text = "\n".join(lines) + "\n"
    (OPS / "RESTORE_DRILL.md").write_text(text, encoding="utf-8")
    return text


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    seed.ensure_data(reset=True)
    print(f"Recovery drill on {WORK}")
    try:
        for scenario in (data_loss, damaged_backup, machine_lost, crash_mid_send, queued_survives_restart):
            try:
                scenario()
            except Exception as e:  # a scenario that blows up is a failed scenario, not a crashed drill
                record(scenario.__name__, f"error: {type(e).__name__}: {e}", False, 0.0)
        print()
        print(write_report())
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    return 0 if all(r[2] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
