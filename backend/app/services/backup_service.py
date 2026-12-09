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

Off the machine: with BACKUP_COPY_DIR (a synced cloud folder, a network share, a mounted disk) every
backup is also written there as one encrypted file, novashop-<name>.zip.enc (Fernet: AES-128-CBC with an
HMAC-SHA256 check, key BACKUP_ENCRYPTION_KEY from `scripts/backup.py keygen`). The newest BACKUP_KEEP
copies are kept there too. On a new machine: `scripts/backup.py import <file>` decrypts it into
data/backups/ (a wrong key or a changed file is refused), then `restore <name>`.

Recovery objectives with the defaults: at most 24 h of changes lost (RPO), restore in about a minute (RTO).
"""

import hashlib
import io
import json
import logging
import re
import shutil
import threading
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from app import metrics
from app.config import get_settings
from app.errors import ConflictError, NotFoundError
from app.storage.xlsx_store import _lock_for

log = logging.getLogger(__name__)
WORKBOOKS = ("orders.xlsx", "cart.xlsx", "escalations.xlsx", "safety_log.xlsx")
FOLDERS = ("faqs", "uploads")
_NAME = re.compile(r"^\d{8}-\d{6}(-[a-z0-9-]+)?$")
_ORDER = re.compile(r"^(\d{8}-\d{6})(.*?)(?:-(\d+))?$")
_name_lock = threading.Lock()
_last_order: tuple[str, int] | None = None


def _name_order(name: str) -> tuple[str, int]:
    """Creation order of backup names: the timestamp, then the -2, -3 ... of backups made in the same
    second (plain text order would put "...115513" after "...115513-3" once ".zip.enc" follows)."""
    m = _ORDER.match(name)
    return (m.group(1), int(m.group(3) or 1)) if m else (name, 0)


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
    global _last_order
    with _name_lock:
        # two backups in the same second get -2, -3 ...; never a name that sorts before the previous
        # backup's, even if pruning freed it, so name order is creation order (copies are pruned by name)
        while target.exists() or (_last_order is not None and _name_order(target.name) <= _last_order):
            n += 1
            target = s.backups_dir / f"{name}-{n}"
        _last_order = _name_order(target.name)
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
    if s.backup_copy_dir:
        try:
            manifest["copy"] = str(export_copy(target.name))
            metrics.inc("novashop_backup_copies_total", result="ok")
        except Exception as e:  # the local backup still exists; the alert NovaShopBackupCopyFailing fires
            log.error("Off-machine copy of backup %s failed: %s", target.name, e)
            metrics.inc("novashop_backup_copies_total", result="failed")
            manifest["copy_error"] = str(e)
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


# ---- encrypted copies off the machine ------------------------------------------------------------

COPY_PREFIX, COPY_SUFFIX = "novashop-", ".zip.enc"


def generate_key() -> str:
    from cryptography.fernet import Fernet

    return Fernet.generate_key().decode()


def _fernet(key: str | None = None):
    from cryptography.fernet import Fernet

    key = key or get_settings().backup_encryption_key
    if not key:
        raise ConflictError("BACKUP_ENCRYPTION_KEY is not set: run `python scripts/backup.py keygen` and add it "
                            "to .env (copies are never written unencrypted).")
    try:
        return Fernet(key.encode())
    except ValueError as e:
        raise ConflictError("BACKUP_ENCRYPTION_KEY is not a valid key (use `scripts/backup.py keygen`).") from e


def export_copy(name: str, to: Path | None = None) -> Path:
    """One encrypted file holding the whole backup, written to BACKUP_COPY_DIR (or `to`)."""
    folder = _folder(name)
    target_dir = to or get_settings().backup_copy_dir
    if not target_dir:
        raise ConflictError("BACKUP_COPY_DIR is not set.")
    fernet = _fernet()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            z.write(path, path.relative_to(folder).as_posix())
    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out = target_dir / f"{COPY_PREFIX}{name}{COPY_SUFFIX}"
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(fernet.encrypt(buf.getvalue()))
    tmp.replace(out)  # a sync client never picks up a half-written file
    prune_copies(target_dir)
    return out


def list_copies(folder: Path | None = None) -> list[Path]:
    folder = folder or get_settings().backup_copy_dir
    if not folder or not Path(folder).exists():
        return []
    return sorted((p for p in Path(folder).iterdir() if p.name.startswith(COPY_PREFIX) and p.name.endswith(COPY_SUFFIX)),
                  key=_copy_order, reverse=True)


def _copy_order(path: Path) -> tuple[str, int]:
    return _name_order(path.name.removeprefix(COPY_PREFIX).removesuffix(COPY_SUFFIX))


def prune_copies(folder: Path, keep: int | None = None) -> None:
    keep = get_settings().backup_keep if keep is None else keep
    for old in list_copies(folder)[max(keep, 1):]:
        old.unlink(missing_ok=True)


def import_copy(path: Path, key: str | None = None) -> str:
    """Decrypt a copy into data/backups/ (e.g. on a new machine) and return the backup's name."""
    from cryptography.fernet import InvalidToken

    path = Path(path)
    name = path.name.removeprefix(COPY_PREFIX).removesuffix(COPY_SUFFIX)
    if not _NAME.match(name):
        raise NotFoundError(f"{path.name} is not a NovaShop backup copy")
    try:
        data = _fernet(key).decrypt(path.read_bytes())
    except InvalidToken as e:
        raise ConflictError(f"{path.name} can't be decrypted: wrong key, or the file was changed.") from e
    target = get_settings().backups_dir / name
    if target.exists():
        raise ConflictError(f"Backup {name} already exists in {target.parent}.")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for member in z.namelist():  # never write outside the backup folder
            dest = (target / member).resolve()
            if not dest.is_relative_to(target.resolve()):
                raise ConflictError(f"{path.name} holds an unsafe path: {member}")
        z.extractall(target)
    bad = verify(name)
    if bad:
        shutil.rmtree(target, ignore_errors=True)
        raise ConflictError(f"{path.name} is damaged ({', '.join(bad[:5])}).")
    return name
