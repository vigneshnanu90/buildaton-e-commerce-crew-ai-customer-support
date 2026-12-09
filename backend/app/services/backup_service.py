"""Backups of everything the store keeps on disk, and restoring one.

    data/backups/20261209-061500/
        manifest.json          when, why, and every file with its size and SHA-256
        orders.xlsx  cart.xlsx  escalations.xlsx  safety_log.xlsx
        faqs/*.md              FAQ documents, incl. learned_faq.md
        uploads/*              files attached to tickets

- Each workbook is copied while holding that workbook's lock, so a copy never catches a half-written save.
- main.py makes one at startup when the newest is older than BACKUP_INTERVAL_H, then every
  BACKUP_INTERVAL_H hours; the newest BACKUP_KEEP are kept (older ones are deleted).
- restore() checks the manifest's checksums first, then saves a "pre-restore" backup of the current
  files, so a restore can itself be undone. The FAQ vector index is rebuilt from the documents.
  Use scripts/backup.py (stop the API first, so nothing writes while files are replaced).

Recovery objectives with the defaults: at most 24 h of changes lost (RPO), restore in about a minute (RTO).
"""

import hashlib
import json
import logging
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings
from app.errors import ConflictError, NotFoundError
from app.storage.xlsx_store import _lock_for

log = logging.getLogger(__name__)
WORKBOOKS = ("orders.xlsx", "cart.xlsx", "escalations.xlsx", "safety_log.xlsx")
FOLDERS = ("faqs", "uploads")
_NAME = re.compile(r"^\d{8}-\d{6}(-[a-z0-9-]+)?$")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _files(root: Path) -> list[Path]:
    """What a backup holds, relative to the data folder."""
    found = [Path(w) for w in WORKBOOKS if (root / w).exists()]
    for folder in FOLDERS:
        if (root / folder).is_dir():
            found += sorted(p.relative_to(root) for p in (root / folder).rglob("*") if p.is_file())
    return found


def create(reason: str = "scheduled", prune_old: bool = True) -> dict:
    """Copy the data files into a new backup folder and return its manifest."""
    s = get_settings()
    data = s.resolved_data_dir
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    name = stamp if reason == "scheduled" else f"{stamp}-{re.sub(r'[^a-z]+', '-', reason.lower()).strip('-')}"
    target = s.backups_dir / name
    n = 1
    while target.exists():  # two backups in the same second
        n += 1
        target = s.backups_dir / f"{name}-{n}"
    entries = []
    for rel in _files(data):
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        src = data / rel
        if rel.suffix == ".xlsx":
            with _lock_for(src):  # the same lock XlsxStore saves under
                shutil.copy2(src, dest)
        else:
            shutil.copy2(src, dest)
        entries.append({"path": rel.as_posix(), "size": dest.stat().st_size, "sha256": _sha256(dest)})
    manifest = {"name": target.name, "created_at": datetime.now(UTC).isoformat(timespec="microseconds"),
                "reason": reason, "files": entries}
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info("Backup %s: %d files", target.name, len(entries))
    if prune_old:
        prune()
    return manifest


def list_backups() -> list[dict]:
    """Backups, newest first, with their file count and total size."""
    folder = get_settings().backups_dir
    if not folder.exists():
        return []
    out = []
    for d in (p for p in folder.iterdir() if p.is_dir()):
        manifest = d / "manifest.json"
        if not manifest.exists():
            continue  # unfinished or foreign folder
        m = json.loads(manifest.read_text(encoding="utf-8"))
        out.append({"name": d.name, "created_at": m["created_at"], "reason": m.get("reason"),
                    "files": len(m["files"]), "bytes": sum(f["size"] for f in m["files"])})
    return sorted(out, key=lambda b: b["created_at"], reverse=True)


def prune(keep: int | None = None) -> list[str]:
    """Delete all but the newest `keep` backups (BACKUP_KEEP). Returns the deleted names."""
    keep = get_settings().backup_keep if keep is None else keep
    old = [b["name"] for b in list_backups()][max(keep, 1):]
    for name in old:
        shutil.rmtree(get_settings().backups_dir / name, ignore_errors=True)
    return old


def latest_age_hours() -> float | None:
    backups = list_backups()
    if not backups:
        return None
    created = datetime.fromisoformat(backups[0]["created_at"])
    return (datetime.now(UTC) - created).total_seconds() / 3600


def due() -> bool:
    hours = get_settings().backup_interval_h
    age = latest_age_hours()
    return hours > 0 and (age is None or age >= hours)


def _folder(name: str) -> Path:
    if not _NAME.match(name):
        raise NotFoundError(f"Backup {name} not found")
    folder = get_settings().backups_dir / name
    if not (folder / "manifest.json").exists():
        raise NotFoundError(f"Backup {name} not found")
    return folder


def verify(name: str) -> list[str]:
    """Files of the backup that are missing or don't match their checksum ([] = intact)."""
    folder = _folder(name)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    bad = []
    for f in manifest["files"]:
        path = folder / f["path"]
        if not path.exists() or _sha256(path) != f["sha256"]:
            bad.append(f["path"])
    return bad


def restore(name: str) -> dict:
    """Put a backup's files back. Takes a "pre-restore" backup first. Files added since the backup
    (e.g. a new upload) are left in place; the workbooks and FAQ documents are replaced."""
    folder = _folder(name)
    bad = verify(name)
    if bad:
        raise ConflictError(f"Backup {name} is damaged ({', '.join(bad[:5])}); nothing was restored.")
    safety = create("pre-restore", prune_old=False)  # pruning now could delete the backup being restored
    data = get_settings().resolved_data_dir
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    learned = data / "faqs" / "learned_faq.md"
    if learned.exists() and "faqs/learned_faq.md" not in {f["path"] for f in manifest["files"]}:
        learned.unlink()  # answers learned after the backup go too (they are in the pre-restore backup)
    for f in manifest["files"]:
        src, dest = folder / f["path"], data / f["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.suffix == ".xlsx":
            with _lock_for(dest):
                tmp = dest.with_suffix(".restore.tmp")
                shutil.copy2(src, tmp)
                tmp.replace(dest)  # atomic, like a normal save
        else:
            shutil.copy2(src, dest)
    from app.services import faq_service
    faq_service.reset_store_cache()  # the vector index re-syncs with the restored documents
    prune()
    log.warning("Restored backup %s (%d files); the previous state is in backup %s",
                name, len(manifest["files"]), safety["name"])
    return {"restored": name, "files": len(manifest["files"]), "pre_restore_backup": safety["name"]}
