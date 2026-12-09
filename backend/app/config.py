from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent

# Load backend/.env into the process environment too, so libraries that read os.environ themselves
# (CrewAI: CREWAI_TRACING_ENABLED, CREWAI_DISABLE_TELEMETRY; the OpenAI SDK) see it. Variables that
# are already set (shell, Playwright, tests) win over the file.
load_dotenv(BACKEND_DIR / ".env", override=False)


class Settings(BaseSettings):
    """App settings, read from environment variables or backend/.env."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    data_dir: Path = BACKEND_DIR / "data"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    currency: str = "INR"
    log_level: str = "INFO"  # for the app's own loggers (app.*), e.g. the one-line summary of each chat

    # Chat attachments (proof such as a photo of a damaged item): PNG, JPG or PDF up to this size.
    upload_max_mb: float = 5.0
    upload_max_files: int = 3          # per chat message and per escalation email
    # A second escalation for the same issue (same order, or same subject without an order) is refused
    # within this many hours of the first one.
    escalation_dedupe_hours: int = 24
    # Escalation emails that failed are retried in the background: every ESCALATION_RETRY_INTERVAL_S
    # (0 = off), after a delay that grows 4x per attempt from ESCALATION_RETRY_BACKOFF_S, up to
    # ESCALATION_MAX_ATTEMPTS tries in all; then the ticket is marked "failed".
    escalation_retry_interval_s: float = 60
    escalation_retry_backoff_s: float = 60
    escalation_max_attempts: int = 5
    # A ticket still "sending" after this many seconds was cut off mid-send (the process stopped): it is
    # marked needs_check instead of being sent again, so the team never gets the same email twice.
    escalation_sending_stale_s: int = 300
    # Backups of the workbooks, FAQ documents and ticket files to data/backups/: at startup when the newest
    # is older than BACKUP_INTERVAL_H, then every BACKUP_INTERVAL_H hours (0 = off); the newest BACKUP_KEEP
    # are kept. Restore with scripts/backup.py restore <name>.
    backup_interval_h: float = 24
    backup_keep: int = 7
    # Off-machine copy: every backup is also written, encrypted (Fernet: AES-128 + HMAC), as one file to
    # BACKUP_COPY_DIR, e.g. a synced cloud folder or a network share. Generate the key with
    # `python scripts/backup.py keygen` and keep it somewhere else too: without it the copies can't be read.
    backup_copy_dir: Path | None = None
    backup_encryption_key: str = ""

    @field_validator("backup_copy_dir", mode="before")
    @classmethod
    def _blank_means_off(cls, v: object) -> object:
        """BACKUP_COPY_DIR= (left empty in .env) means no copies, not "the current folder"."""
        return None if isinstance(v, str) and not v.strip() else v
    # Cancelling or deleting an order from chat waits for the customer to press Confirm on a card;
    # an unconfirmed request expires after this many minutes.
    action_confirm_minutes: int = 15
    # Answers the Support Agent learns from chat wait for review (POST /api/faqs/{id}/approve) before
    # search uses them. False = they are used at once.
    learned_faq_review: bool = True
    # Safety gate before the agents: prompt injection, abuse and personal data (card numbers, SSNs,
    # passwords) are refused and written to safety_log.xlsx.
    safety_gate: bool = True
    # Optional second safety check with OpenAI's moderation model (needs OPENAI_API_KEY). It runs after
    # the rule-based gate and lets the message through if the moderation call fails.
    safety_moderation: bool = False
    # Uploaded files that were never sent to support are deleted at startup after this many hours.
    upload_retention_hours: int = 48
    # Per client IP limits on chat messages and uploads per minute; 0 turns a limit off.
    rate_limit_chat_per_min: int = 20
    rate_limit_uploads_per_min: int = 10

    # Chat engine: "agents" = CrewAI multi-agent crew (needs OPENAI_API_KEY),
    # "rules" = offline keyword router, "auto" = agents when a key is set, else rules.
    chat_engine: Literal["auto", "agents", "rules"] = "auto"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    openai_base_url: str = ""  # optional: Azure/OpenAI-compatible gateway
    openai_temperature: float | None = None  # None = the model's default
    chat_history_turns: int = 6   # user+assistant pairs kept per conversation (each is resent on every LLM call)
    sample_dates_follow_today: bool = True  # move the sample orders' dates forward each day (app/sample_dates.py)
    quick_order_status: bool = True  # plain "where is order NV…?" answered from orders.xlsx, no LLM call
    agent_max_turns: int = 6      # agent turns per message (each handoff starts one); stops handoff loops
    agent_max_iter: int = 6       # tool-call iterations per agent turn
    fast_routing: bool = True     # obvious order / support messages skip the Managing Agent's LLM call (fast_route.py)
    agent_warmup: bool = True     # load CrewAI and run one offline flow at startup, so the first message isn't slow
    # A stuck LLM call must not hang the chat: each call gives up after OPENAI_TIMEOUT_S, a whole reply
    # after CHAT_TIMEOUT_S (in "auto" mode the keyword router then answers instead).
    openai_timeout_s: float = 30
    chat_timeout_s: float = 90

    # FAQ RAG: "openai" embeddings (text-embedding-3-small) or an offline "hash" embedder;
    # "auto" = openai when OPENAI_API_KEY is set.
    rag_embeddings: Literal["auto", "openai", "hash"] = "auto"
    openai_embedding_model: str = "text-embedding-3-small"
    # "hybrid" = cosine similarity + RAG_BM25_WEIGHT * normalised BM25 score; "dense" = vectors only;
    # "hybrid_rrf" = Reciprocal Rank Fusion of both (kept for comparison; it scored worse, see eval/RESULTS.md)
    rag_retrieval: Literal["hybrid", "dense", "hybrid_rrf"] = "hybrid"
    rag_top_k: int = 3              # FAQs the Support Agent gets per search
    rag_bm25_weight: float = 0.07   # middle of the 0.04-0.10 range that scored best in eval/run_eval.py
    rag_rrf_k: int = 60             # RRF constant (hybrid_rrf only)

    # Escalation email. "mcp": sent by a Gmail MCP server that holds the Google sign-in (OAuth);
    # "smtp": sent by smtp.gmail.com with GMAIL_USER + GMAIL_APP_PASSWORD.
    gmail_transport: Literal["mcp", "smtp"] = "mcp"
    gmail_mcp_command: str = "npx -y @olaservo/server-gmail-autoauth-mcp"
    gmail_mcp_tool: str = "send_email"
    gmail_mcp_timeout_s: float = 60
    gmail_user: str = ""
    gmail_app_password: str = ""
    support_inbox: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_data_dir(self) -> Path:
        d = self.data_dir
        return d if d.is_absolute() else (BACKEND_DIR / d).resolve()

    @property
    def orders_path(self) -> Path:
        return self.resolved_data_dir / "orders.xlsx"


    @property
    def cart_path(self) -> Path:
        return self.resolved_data_dir / "cart.xlsx"

    @property
    def escalations_path(self) -> Path:
        return self.resolved_data_dir / "escalations.xlsx"

    @property
    def safety_log_path(self) -> Path:
        return self.resolved_data_dir / "safety_log.xlsx"

    @property
    def uploads_dir(self) -> Path:
        return self.resolved_data_dir / "uploads"

    @property
    def backups_dir(self) -> Path:
        return self.resolved_data_dir / "backups"

    @property
    def faqs_dir(self) -> Path:
        return self.resolved_data_dir / "faqs"

    @property
    def use_agents(self) -> bool:
        return self.chat_engine == "agents" or (self.chat_engine == "auto" and bool(self.openai_api_key))

    @property
    def vector_db_dir(self) -> Path:
        return self.resolved_data_dir / "vector_db"

    @property
    def learned_faqs_path(self) -> Path:
        return self.faqs_dir / "learned_faq.md"

    @property
    def escalation_inbox(self) -> str:
        return self.support_inbox or self.gmail_user

    @property
    def gmail_enabled(self) -> bool:
        if self.gmail_transport == "mcp":
            return bool(self.gmail_mcp_command.strip() and self.escalation_inbox)
        return bool(self.gmail_user and self.gmail_app_password)


@lru_cache
def get_settings() -> Settings:
    return Settings()
