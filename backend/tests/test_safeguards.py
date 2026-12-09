"""Backups and restore, masking sensitive data in replies, and cleaning uploaded files."""

import io
import json
import re

import pytest
from PIL import Image

from app import metrics
from app.config import get_settings
from app.errors import ConflictError
from app.services import backup_service, chat_service, faq_service
from tests import files

# ---- backups -------------------------------------------------------------------------------------


def _cart_ids(client) -> list[str]:
    return [i["item_id"] for i in client.get("/api/cart").json()["items"]]


def test_backup_holds_every_data_file_with_checksums(client):
    m = backup_service.create("manual")
    paths = {f["path"] for f in m["files"]}
    assert {"orders.xlsx", "cart.xlsx", "escalations.xlsx"} <= paths
    assert any(p.startswith("faqs/") and p.endswith(".md") for p in paths)
    folder = get_settings().backups_dir / m["name"]
    assert json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["reason"] == "manual"
    assert backup_service.verify(m["name"]) == []
    assert backup_service.list_backups()[0]["name"] == m["name"]


def test_restore_brings_back_the_data_and_keeps_a_pre_restore_copy(client):
    before = _cart_ids(client)
    m = backup_service.create()
    assert client.delete(f"/api/cart/items/{before[0]}").status_code == 200
    faq_service.add_learned_faq(faq_service.FaqCreate(question="Do you gift wrap?", answer="Yes, for ₹99 at checkout.",
                                                            category="Orders"))
    assert _cart_ids(client) != before

    result = backup_service.restore(m["name"])
    assert _cart_ids(client) == before
    assert not (get_settings().faqs_dir / "learned_faq.md").exists()  # learned after the backup
    pre = result["pre_restore_backup"]
    assert pre.endswith("pre-restore") and backup_service.verify(pre) == []
    backup_service.restore(pre)  # a restore can be undone
    assert _cart_ids(client) == before[1:]


def test_a_damaged_backup_is_not_restored(client):
    m = backup_service.create()
    (get_settings().backups_dir / m["name"] / "cart.xlsx").write_bytes(b"not a workbook")
    assert backup_service.verify(m["name"]) == ["cart.xlsx"]
    client.delete(f"/api/cart/items/{_cart_ids(client)[0]}")
    after = _cart_ids(client)
    with pytest.raises(ConflictError):
        backup_service.restore(m["name"])
    assert _cart_ids(client) == after


def test_only_the_newest_backups_are_kept(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_keep", 3)
    names = [backup_service.create()["name"] for _ in range(5)]
    assert [b["name"] for b in backup_service.list_backups()] == names[::-1][:3]


def test_backup_schedule(client, monkeypatch):
    assert backup_service.due() is False  # BACKUP_INTERVAL_H=0 in tests: off
    monkeypatch.setattr(get_settings(), "backup_interval_h", 24)
    assert backup_service.due() is True  # none yet
    backup_service.create()
    assert backup_service.due() is False and backup_service.latest_age_hours() < 0.1


def test_backup_api_health_and_metrics(client):
    r = client.post("/api/backups")
    assert r.status_code == 201
    name = r.json()["name"]
    assert client.get("/api/backups").json()[0]["name"] == name
    assert client.get(f"/api/backups/{name}/verify").json() == {"name": name, "intact": True, "damaged": []}
    assert client.get("/api/backups/../../etc/verify").status_code == 404
    assert client.get("/api/backups/20200101-000000/verify").status_code == 404
    assert client.get("/api/health").json()["last_backup_hours_ago"] == 0.0
    assert re.search(r"^novashop_backup_age_hours (0|[0-9.e-]+)$", client.get("/metrics").text, re.M)


# ---- sensitive data in replies -------------------------------------------------------------------


@pytest.mark.parametrize("leak, kept", [
    ("Your card 4111 1111 1111 1111 was charged.", "1111"),
    ("Use CVV 123 at checkout.", "CVV"),
    ("Your password is hunter22.", "password"),
    ("The key is sk-proj-abcdefghijklmnopqrstu.", "[hidden key]"),
    ("SSN 123-45-6789 on file.", "•••-••-••••"),
])
def test_replies_never_echo_sensitive_data(client, monkeypatch, leak, kept):
    real = chat_service._answer

    async def leaky(req, files, on_event=None):
        response, fallback = await real(req, files, on_event)
        return response.model_copy(update={"reply": leak}), fallback

    monkeypatch.setattr(chat_service, "_answer", leaky)
    metrics.reset()
    reply = client.post("/api/chat", json={"conversation_id": "leak", "message": "Where is my order?"}).json()["reply"]
    assert kept in reply and "•" in reply or "[hidden key]" in reply
    for secret in ("4111 1111 1111 1111", "123 at", "hunter22", "sk-proj-abcdefghijklmnopqrstu", "123-45-6789"):
        assert secret not in reply
    assert metrics.value("novashop_replies_masked_total") >= 1


def test_ordinary_replies_are_left_alone(client):
    reply = client.post("/api/chat", json={"conversation_id": "ok", "message": "Where is my order NV558721?"}).json()["reply"]
    assert "NV558721" in reply and "•" not in reply


# ---- uploaded files ------------------------------------------------------------------------------


def _upload(client, name, data, ctype):
    return client.post("/api/attachments", files={"file": (name, data, ctype)})


def test_photo_location_and_camera_data_are_removed(client):
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # camera make
    exif[0x8825] = {1: "N", 2: (12.0, 58.0, 0.0)}  # GPS
    photo = files.image("JPEG", (32, 24), exif=exif.tobytes())
    assert Image.open(io.BytesIO(photo)).getexif()  # the upload has metadata
    r = _upload(client, "damage.jpg", photo, "image/jpeg")
    assert r.status_code == 201
    stored = client.get(f"/api/attachments/{r.json()['attachment_id']}").content
    img = Image.open(io.BytesIO(stored))
    assert img.size == (32, 24) and not img.getexif()


def test_data_hidden_after_an_image_is_dropped(client):
    r = _upload(client, "box.png", files.PNG + b"<script>alert(1)</script>", "image/png")
    stored = client.get(f"/api/attachments/{r.json()['attachment_id']}").content
    assert b"<script>" not in stored and Image.open(io.BytesIO(stored)).size == (4, 4)


def test_fake_images_are_refused(client):
    r = _upload(client, "fake.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")
    assert r.status_code == 415 and "could not be read as an image" in r.json()["detail"]


def test_huge_images_are_refused(client):
    out = io.BytesIO()
    Image.new("1", (8000, 6000)).save(out, "PNG")  # 48 million pixels, a few KB on disk
    r = _upload(client, "bomb.png", out.getvalue(), "image/png")
    assert r.status_code == 413 and "too large an image" in r.json()["detail"]


@pytest.mark.parametrize("active", [b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile"])
def test_pdfs_with_active_content_are_refused(client, active):
    pdf = b"%PDF-1.4\n1 0 obj << /OpenAction << " + active + b" (x) >> >> endobj\n%%EOF\n"
    r = _upload(client, "receipt.pdf", pdf, "application/pdf")
    assert r.status_code == 415 and "active content" in r.json()["detail"]
