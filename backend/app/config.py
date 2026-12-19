"""Central configuration.

All settings come from environment variables (or a local .env file).
Nothing secret is ever hardcoded here.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- App ---
    app_name: str = "ServiceDesk AI"
    environment: str = "development"
    database_url: str = "sqlite:///./data/servicedesk.db"
    cors_origins: str = "http://localhost:5173"

    # --- Auth ---
    secret_key: str = "CHANGE_ME_IN_DOT_ENV"
    access_token_minutes: int = 60

    # Password given to the demo users created by `python -m app.seed` (development only).
    seed_password: str = ""

    # --- AI mode: "local" (no IBM needed) or "ibm" ---
    ai_mode: str = "local"

    # --- Knowledge base / RAG (local mode) ---
    # "auto": semantic model if installed and loadable, else lexical.
    # "semantic" / "lexical": force one (semantic fails loudly if unavailable).
    embedder: str = "auto"
    semantic_model: str = "BAAI/bge-small-en-v1.5"
    model_cache_dir: str = "data/models"
    uploads_dir: str = "data/uploads"
    max_upload_mb: int = 10
    max_pdf_pages: int = 300
    max_extracted_chars: int = 2_000_000
    chunk_chars: int = 900
    chunk_overlap_chars: int = 150
    rag_top_k: int = 5
    # Leave unset to use each embedder's calibrated default (see eval/README).
    rag_min_score: float | None = None
    rag_min_term_coverage: float | None = None

    # --- Workflow automation (Phase 7, local only) ---
    automation_enabled: bool = True          # False = tickets are created exactly as before, no workflows run
    scheduler_enabled: bool = True           # the in-process SLA/recovery loop
    scheduler_interval_seconds: int = 60

    # --- IBM watsonx.ai (leave blank to stay in local mode) ---
    watsonx_ai_url: str = ""
    watsonx_ai_apikey: str = ""
    watsonx_ai_project_id: str = ""

    # --- IBM watsonx Assistant ---
    watsonx_assistant_url: str = ""
    watsonx_assistant_apikey: str = ""
    watsonx_assistant_environment_id: str = ""

    # --- IBM watsonx Orchestrate ---
    watsonx_orchestrate_url: str = ""
    watsonx_orchestrate_apikey: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def watsonx_ai_configured(self) -> bool:
        return bool(self.watsonx_ai_url and self.watsonx_ai_apikey and self.watsonx_ai_project_id)

    @property
    def watsonx_assistant_configured(self) -> bool:
        return bool(self.watsonx_assistant_url and self.watsonx_assistant_apikey)

    @property
    def watsonx_orchestrate_configured(self) -> bool:
        return bool(self.watsonx_orchestrate_url and self.watsonx_orchestrate_apikey)


@lru_cache
def get_settings() -> Settings:
    return Settings()
