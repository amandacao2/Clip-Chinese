"""Application settings, read from the environment (12-factor)."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CLIPZH_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    log_json: bool = True

    # HTTP
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    public_base_url: str = "http://localhost:8080"

    # Datastores
    database_url: str = "postgresql+asyncpg://clipzh:clipzh@localhost:5432/clipzh"
    db_pool_size: int = 10
    redis_url: str = "redis://localhost:6379/0"

    # Object storage (S3 / MinIO)
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_public_endpoint_url: str | None = None
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr = SecretStr("minioadmin")
    s3_secret_key: SecretStr = SecretStr("minioadmin")
    s3_bucket: str = "clipzh-media"
    presign_ttl_s: int = 3600

    # Auth
    jwt_secret: SecretStr = SecretStr("dev-only-change-me-dev-only-change-me")
    jwt_algorithm: str = "HS256"
    access_token_ttl_s: int = 15 * 60
    refresh_token_ttl_s: int = 30 * 24 * 3600
    cookie_secure: bool = False

    # Rate limits (requests per window)
    rate_limit_auth: str = "10/60"
    rate_limit_upload: str = "20/3600"
    rate_limit_explain: str = "30/60"

    # Uploads
    max_upload_bytes: int = 200 * 1024 * 1024
    max_duration_s: float = 300.0

    # Jobs
    job_timeout_s: int = 1800
    job_max_tries: int = 3
    worker_concurrency: int = 2
    tmp_dir: str = "/tmp/clipzh"  # noqa: S108

    # ML providers
    asr_provider: Literal["faster_whisper", "fake"] = "faster_whisper"
    whisper_model: str = "small"
    whisper_compute_type: str = "auto"
    ocr_provider: Literal["paddle", "tesseract", "none", "fake"] = "paddle"
    tesseract_lang: str = "chi_sim"
    ocr_fps: float = 2.5
    ocr_band: float = 0.4  # bottom fraction of the frame searched for subtitles
    device: Literal["auto", "cpu", "cuda"] = "auto"
    model_cache_dir: str | None = None

    llm_provider: Literal["openai", "ollama", "fake"] = "openai"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "gpt-4o-mini"
    llm_timeout_s: float = 60.0

    embedding_provider: Literal["sentence_transformers", "openai", "ollama", "fake"] = (
        "sentence_transformers"
    )
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024  # must match the vector(1024) columns
    embedding_base_url: str | None = None
    api_local_embedder: bool = False
    embedding_api_key: SecretStr | None = None
    embedding_batch_size: int = 32
    # Retrieval thresholds: a grammar hit needs a matching pattern marker and a fused score
    # above retrieval_min_score, or a dense similarity above retrieval_min_dense.
    retrieval_min_score: float = 0.3
    retrieval_min_dense: float = 0.6

    # NLP / reference data
    jieba_user_dict: str | None = None
    cedict_path: str | None = None  # default: CC-CEDICT bundled with the pycccedict package
    hsk_url: str = "https://raw.githubusercontent.com/drkameleon/complete-hsk-vocabulary/main/complete.min.json"
    cache_dir: str = ".cache/clipzh"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str) and not v.startswith("["):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
