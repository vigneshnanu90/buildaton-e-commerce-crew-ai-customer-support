# Recovery drill

Run: **2026-12-09 10:06 UTC** · `python ../ops/drill.py` (from backend/) · temp copy of the sample data · **5/5 passed**

| Scenario | What happened | Result | Time |
|---|---|---|---|
| 1. Data loss | orders.xlsx destroyed (reads failing: True); restored 16 orders, identical to before: True; backup took 39 ms | pass | 1326 ms |
| 2. Damaged backup | verify flagged ['orders.xlsx']; restore refused: True; live data untouched: True | pass | 7 ms |
| 3. Machine lost | encrypted copy 59 KB (export 14 ms); wrong key refused: True; 16 orders back, identical: True | pass | 87 ms |
| 4. Crash while emailing | ticket saved before the send (1 left 'sending'); after the restart it was flagged needs_check: True, emails sent automatically: 0; after the inbox check and a resend: 1 email in all | pass | 37 ms |
| 5. Gmail down, then a restart | ticket queued while Gmail was down; after the restart: sent, 1 email after two retry runs | pass | 141 ms |

## Recovery targets

- **Data lost (RPO):** at most the time since the last backup: one is taken at startup when due and every 24 h (BACKUP_INTERVAL_H), plus one before every restore. Run `python scripts/backup.py create` before risky changes to make it zero.
- **Time to restore (RTO):** the restore itself takes about a second or less on this data (above); the practical target is about 15 minutes including deciding which backup to use (ops/RUNBOOK.md).
- **Emails:** at most once per ticket. A send cut off by a crash is flagged `needs_check` for a person; it is never retried automatically.

Times are on the developer laptop (Windows 11, sample data: 16 orders, 2 workbooks, FAQ documents).
