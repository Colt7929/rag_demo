"""Centralized configuration for the Evidence Verification Agent backend."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)


class Settings(BaseSettings):
    """Application settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(
        default="postgresql+psycopg://postgres:ev_verify_dev@127.0.0.1:5432/evidence_verify",
        alias="DATABASE_URL",
    )
    data_dir: Path = Field(default=PROJECT_ROOT / "data", alias="DATA_DIR")
    chroma_dir: Path = Field(default=PROJECT_ROOT / "data" / "chroma", alias="CHROMA_DIR")
    bm25_path: Path = Field(default=PROJECT_ROOT / "data" / "bm25" / "index.json", alias="BM25_PATH")
    models_cache_dir: Path = Field(
        default=PROJECT_ROOT / "data" / "models_cache", alias="MODELS_CACHE_DIR"
    )
    uploads_dir: Path = Field(default=PROJECT_ROOT / "data" / "uploads", alias="UPLOADS_DIR")
    models_yaml_path: Path = Field(default=PROJECT_ROOT / "configs" / "models.yaml")
    prompts_dir: Path = Field(default=PROJECT_ROOT / "prompts")
    frontend_dist_dir: Path = Field(default=PROJECT_ROOT / "frontend" / "dist")

    # LLM OpenAI-compatible platforms
    dashscope_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        alias="DASHSCOPE_BASE_URL",
    )
    dashscope_api_key: str = Field(default="", alias="DASHSCOPE_API_KEY")
    deepseek_base_url: str = Field(
        default="https://api.deepseek.com/v1",
        alias="DEEPSEEK_BASE_URL",
    )
    deepseek_api_key: str = Field(default="", alias="DEEPSEEK_API_KEY")

    # Embedding / Reranker models
    embed_model_name: str = Field(default="BAAI/bge-base-zh-v1.5", alias="EMBED_MODEL_NAME")
    reranker_model_name: str = Field(default="BAAI/bge-reranker-base", alias="RERANKER_MODEL_NAME")
    model_device: str = Field(default="cuda", alias="MODEL_DEVICE")
    hf_endpoint: str = Field(default="https://hf-mirror.com", alias="HF_ENDPOINT")

    # Concurrency, timeouts & limits (4D activity timeout + RunBudget)
    max_upload_bytes: int = 20 * 1024 * 1024
    min_pdf_chars_per_page: int = 50
    llm_concurrency: int = 4
    llm_timeout_s: float = 45.0
    llm_connect_timeout_s: float = 10.0
    llm_first_chunk_timeout_s: float = 45.0
    llm_chunk_idle_timeout_s: float = 30.0
    llm_call_total_timeout_s: float = 120.0
    max_retry_delay_s: float = 30.0
    run_timeout_s: float = 180.0
    reasoning_run_timeout_s: float = 300.0
    embed_batch_size: int = 16

    # CRAG thresholds (dev-set calibrated defaults)
    crag_high_conf: float = Field(default=0.72, alias="CRAG_HIGH_CONF")
    crag_low_conf: float = Field(default=0.38, alias="CRAG_LOW_CONF")
    crag_entity_coverage_min: float = Field(default=0.5, alias="CRAG_ENTITY_COVERAGE_MIN")

    def resolve_path(self, p: Path) -> Path:
        return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()

    def ensure_dirs(self) -> None:
        for d in (
            self.resolve_path(self.data_dir),
            self.resolve_path(self.chroma_dir),
            self.resolve_path(self.bm25_path).parent,
            self.resolve_path(self.models_cache_dir),
            self.resolve_path(self.uploads_dir),
        ):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
