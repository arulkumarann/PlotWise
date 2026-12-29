"""Process-level settings read from the environment / .env (secrets live here)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
# PLOTWISE_ENV_FILE lets tests (or other deployments) point at a different env file.
ENV_FILES = (Path(os.environ["PLOTWISE_ENV_FILE"]),) if os.environ.get("PLOTWISE_ENV_FILE") else (ROOT / ".env", ROOT / "backend" / ".env")


class Env(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        extra="ignore",
        case_sensitive=False,
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
        # CAPTCHA OCR (separate key from the main GEMINI_API_KEY; the main one is never used for CAPTCHAs)
    captcha_gemini_api_key: str = ""
    captcha_gemini_model: str = "gemini-helium"
    tngis_user: str = ""
    tngis_password: str = ""
    # optional web-search providers (any one is enough; see README)
    jina_api_key: str = ""
    tavily_api_key: str = ""
    serper_api_key: str = ""
    brave_api_key: str = ""

    database_url: str = f"sqlite:///{(ROOT / 'data' / 'plotwise.db').as_posix()}"
    data_dir: Path = ROOT / "data"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000"
    cors_origin_regex: str = ""  # e.g. https://.*\\.vercel\\.app$ : every Vercel address, so a new deployment URL needs no change here
    headless: bool = True

    # WhatsApp receiver (Phase 1). Read-only: nothing in this app ever sends a message from the number.
    wa_verify_token: str = ""  # typed into the provider when subscribing; Meta's GET check must carry exactly this
    wa_webhook_key: str = ""  # secret path segment: the webhook URL is /api/whatsapp/webhook/<this>
    wa_app_secret: str = ""  # OPTIONAL: only if the provider signs bodies (X-Hub-Signature-256) with an app secret we hold
    wa_business_number: str = ""  # OPTIONAL: Subham's number (digits), to tell his own messages from the sender's
    dualhook_api_key: str = ""  # read-only use: only the two GET calls that fetch received media. It can also send, so no code may ever call a send route
    # Where downloaded WhatsApp media is kept (Cloudflare R2, S3-compatible). Empty = media is not downloaded.
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    r2_endpoint: str = ""  # optional; default https://<account id>.r2.cloudflarestorage.com
    media_max_mb: int = 25
    lead_worker: bool = True  # background loop that reads new messages into leads and moves lead analyses along (off in tests)

    # Sign-in for a hosted copy: one shared username/password. Leave empty locally and the app stays open.
    auth_user: str = Field(default="", validation_alias="PLOTWISE_USER")
    auth_password: str = Field(default="", validation_alias="PLOTWISE_PASSWORD")
    auth_secret: str = Field(default="", validation_alias="PLOTWISE_SECRET")  # optional; derived from the password if empty
    require_auth: bool = Field(default=False, validation_alias="PLOTWISE_REQUIRE_AUTH")  # hosted copy: refuse to start without a login
    auth_token_days: int = Field(default=14, validation_alias="PLOTWISE_TOKEN_DAYS")

    @classmethod
    def settings_customise_sources(
        cls, settings_cls: type[BaseSettings], init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource, dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # The project's .env wins over variables already set in the OS (a stale global key must not shadow it).
        return init_settings, dotenv_settings, env_settings, file_secret_settings

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def has_media_store(self) -> bool:
        return bool(self.r2_access_key_id and self.r2_secret_access_key and self.r2_bucket and (self.r2_account_id or self.r2_endpoint))

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def has_tngis(self) -> bool:
        return bool(self.tngis_user and self.tngis_password)


@lru_cache
def env() -> Env:
    e = Env()
    e.data_dir.mkdir(parents=True, exist_ok=True)
    (e.data_dir / "ec").mkdir(exist_ok=True)
    return e
