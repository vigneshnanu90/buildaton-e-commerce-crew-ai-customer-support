import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """App client on a fresh copy of the sample data in a temp folder (never touches backend/data)."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GMAIL_USER", "")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "")
    monkeypatch.setenv("SUPPORT_INBOX", "")
    monkeypatch.setenv("GMAIL_TRANSPORT", "mcp")
    monkeypatch.setenv("OPENAI_API_KEY", "")  # API tests never call a real LLM
    monkeypatch.setenv("CHAT_ENGINE", "rules")
    monkeypatch.setenv("RAG_EMBEDDINGS", "hash")  # offline embeddings: no API calls in tests
    monkeypatch.setenv("RATE_LIMIT_CHAT_PER_MIN", "0")  # tests send many messages; test_hardening turns it on
    monkeypatch.setenv("RATE_LIMIT_UPLOADS_PER_MIN", "0")
    monkeypatch.setenv("SAFETY_MODERATION", "false")
    monkeypatch.setenv("FAST_ROUTING", "false")  # scripted agent tests start with the Managing Agent's handoff call
    monkeypatch.setenv("SAMPLE_DATES_FOLLOW_TODAY", "false")  # tests check the sample dates as written
    monkeypatch.setenv("ESCALATION_RETRY_INTERVAL_S", "0")  # retries are run by hand in test_governance
    monkeypatch.setenv("BACKUP_INTERVAL_H", "0")  # backups are made by hand in test_safeguards
    get_settings.cache_clear()
    from app.main import app

    with TestClient(app) as c:  # runs the lifespan, which seeds tmp_path
        yield c
    get_settings.cache_clear()
