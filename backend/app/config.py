"""Process-level settings read from the environment / .env (secrets live here)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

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
    headless: bool = True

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
