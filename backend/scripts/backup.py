"""Back up and restore the store's data files (workbooks, FAQ documents, ticket files).

    python scripts/backup.py create            # a backup now
    python scripts/backup.py list              # newest first
    python scripts/backup.py verify <name>     # check every file against its checksum
    python scripts/backup.py restore <name>    # stop the API first; a "pre-restore" backup is made

The API also backs up by itself (BACKUP_INTERVAL_H, default daily) and keeps the newest BACKUP_KEEP (7).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.services import backup_service  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create")
    sub.add_parser("list")
    for name in ("verify", "restore"):
        sub.add_parser(name).add_argument("name")
    args = parser.parse_args()

    if args.command == "create":
        m = backup_service.create("manual")
        print(f"Backup {m['name']}: {len(m['files'])} files in {get_settings().backups_dir}")
    elif args.command == "list":
        rows = backup_service.list_backups()
        if not rows:
            print("No backups yet.")
        for b in rows:
            print(f"{b['name']:28} {b['created_at']}  {b['files']:3} files  {b['bytes'] / 1024:8.0f} KB  {b['reason']}")
    elif args.command == "verify":
        bad = backup_service.verify(args.name)
        print("OK: every file matches its checksum." if not bad else f"Damaged: {', '.join(bad)}")
        sys.exit(1 if bad else 0)
    else:
        r = backup_service.restore(args.name)
        print(f"Restored {r['restored']} ({r['files']} files). The state before the restore is in backup "
              f"{r['pre_restore_backup']}.")
