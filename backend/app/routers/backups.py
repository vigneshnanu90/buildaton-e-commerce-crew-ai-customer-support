from fastapi import APIRouter, status

from app.services import backup_service

router = APIRouter(prefix="/api/backups", tags=["Backups"])


@router.get("", summary="Backups of the data files, newest first")
def list_backups():
    return backup_service.list_backups()


@router.post("", status_code=status.HTTP_201_CREATED, summary="Back up the workbooks, FAQ documents and ticket files now")
def create_backup():
    return backup_service.create("manual")


@router.get("/{name}/verify", summary="Check a backup's files against their checksums")
def verify_backup(name: str):
    bad = backup_service.verify(name)
    return {"name": name, "intact": not bad, "damaged": bad}
