# Runbook: backups, recovery and alerts

What to do when something breaks. The alerts in [alerts.yml](alerts.yml) link to the sections below.
Commands run from `backend/` with the virtual environment (`.venv\Scripts\python` on Windows).

## Recovery objectives

| | Target | How |
|---|---|---|
| **RPO** (data you can lose) | ≤ 24 h | A backup at startup (if the last is older than a day) and every `BACKUP_INTERVAL_H` (24) hours |
| **RTO** (time to restore) | ≤ 5 min | One command; the workbooks are a few hundred KB |
| Backups kept | 7 | `BACKUP_KEEP`; older ones are deleted |

Each backup in `backend/data/backups/<name>/` holds `orders.xlsx`, `cart.xlsx`, `escalations.xlsx`,
`safety_log.xlsx`, the FAQ documents (`faqs/*.md`, incl. learned answers) and ticket files (`uploads/`),
with a `manifest.json` of SHA-256 checksums. Workbooks are copied under the same lock the app saves with,
so a backup never catches a half-written file.

### Off the machine, encrypted

Local backups share the disk with the data. Set two values in `backend/.env` and every backup is also
written, encrypted, as one file `novashop-<name>.zip.enc` to a folder that leaves the machine (a OneDrive /
Google Drive / Dropbox synced folder, a network share, a mounted bucket):

```powershell
python scripts/backup.py keygen          # prints BACKUP_ENCRYPTION_KEY=...
```

```
BACKUP_COPY_DIR=C:\Users\<you>\OneDrive\NovaShop-backups
BACKUP_ENCRYPTION_KEY=<the key>
```

The copies are useless without the key (Fernet: AES-128 + HMAC, a changed byte is detected), so the
synced folder can be ordinary cloud storage. **Keep the key in a password manager as well**: a lost key
means the copies can't be restored. The newest `BACKUP_KEEP` copies are kept.

## Backups

```powershell
python scripts/backup.py create          # back up now (also: POST /api/backups)
python scripts/backup.py list            # newest first (also: GET /api/backups)
python scripts/backup.py verify <name>   # checksums (also: GET /api/backups/<name>/verify)
```

## Restore

1. **Stop the API** so nothing writes while files are replaced.
2. Pick the backup: `python scripts/backup.py list`, then `python scripts/backup.py verify <name>`.
3. `python scripts/backup.py restore <name>`. It refuses a damaged backup, and first saves the current
   files as a `<time>-pre-restore` backup, so the restore can be undone the same way.
4. Start the API. The FAQ vector index rebuilds itself from the restored documents.
5. Check: `GET /api/health` is `ok`, the Orders page shows the expected orders.

**On a new machine** (the old disk is gone): install the backend, put the key in `.env`, then

```powershell
python scripts/backup.py import <folder>\novashop-<name>.zip.enc   # decrypts and checks every file
python scripts/backup.py restore <name>
```

A single workbook that won't open (the API logs `StoreUnavailableError` and returns 503 for that area):
restore the latest backup, or copy just that file out of `data/backups/<name>/`.

Practised in the tests: `backend/tests/test_safeguards.py` backs up, changes the cart and a learned
answer, restores, checks the data, then undoes the restore.

## Alerts

### api-down
`/metrics` does not answer. Check the process (`uvicorn` logs), the port, and `GET /api/health`.
Restart it; if it fails at startup, the log names the workbook or setting at fault.

### server-errors
Over 5% 5xx responses. Find the request IDs in the logs (`X-Request-ID`), look at the traceback.
A locked or damaged workbook shows as 503 on one area: see *Restore*.

### agents-falling-back
Over 20% of chats answered by the keyword router. Usually OpenAI: check the key, the account's quota
and the status page; timeouts raise `CHAT_TIMEOUT_S`. Customers still get answers meanwhile.

### slow-replies
p95 agent reply over 30 s. Check OpenAI latency, then `novashop_llm_calls_total` per reply (a loop
between agents shows as many calls). `FAST_ROUTING=true` saves one LLM call on obvious messages.

### emails-failing
Escalation emails fail or tickets wait. Tickets are never lost: they stay `queued` and are retried
with growing delays; after `ESCALATION_MAX_ATTEMPTS` they become `failed`. Fix the Gmail settings or
the MCP connection, then `POST /api/escalations/retry?force=true` to send them all now.

### emails-unconfirmed
A ticket is `needs_check`: the API stopped while its email was going out, so it may or may not have
arrived. It is never resent automatically (that could email the team twice).
1. Search the support inbox for the ticket ID (`ESC-…`, in the subject and the `X-NovaShop-Ticket` header).
2. Found: the email arrived; nothing to do (mark it handled in your helpdesk).
3. Not found: `POST /api/escalations/<ticket_id>/resend`. SMTP sends reuse the ticket's `Message-ID`, so
   even a duplicate threads with the first email.

### backup-stale
No backup for 26 h. Check the log for `Backup failed` (disk full, permissions), then
`python scripts/backup.py create`.

### backup-copy-failing
The local backup was made but its encrypted copy wasn't written. The log line `Off-machine copy of backup
… failed` gives the reason: the folder is missing or full, or `BACKUP_ENCRYPTION_KEY` is unset or invalid.
Fix it, then `python scripts/backup.py export <name>` for the newest backup.

### review-queue
Learned answers wait for review: Help center → *Review* → Approve or Reject. Unapproved answers are
never shown to customers.

### masked-replies
A reply contained a card number, password or API key; it was masked before sending, so the customer
did not see it. Find the conversation from the log line `Masked … in a reply` and check which FAQ or
order field held it; remove it at the source.

### injection-spike
Many prompt-injection attempts. They are refused before any agent sees them
(`GET /api/safety/log`). If one client floods, lower `RATE_LIMIT_CHAT_PER_MIN` or block it upstream.

### token-spend
Token use well above normal. Check `novashop_llm_calls_total` and the chat log for one conversation
looping, and the rate limit. `CHAT_ENGINE=rules` stops all LLM spend at once (keyword answers only).
