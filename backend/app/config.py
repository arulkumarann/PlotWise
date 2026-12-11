"""Process-level settings read from the environment / .env (secrets live here)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Env(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ROOT / "backend" / ".env"),
        extra="ignore",
        case_sensitive=False,
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    tngis_user: str = ""
    tngis_password: str = ""

    database_url: str = f"sqlite:///{(ROOT / 'data' / 'plotwise.db').as_posix()}"
    data_dir: Path = ROOT / "data"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000"
    headless: bool = True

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
