"""
Application configuration loaded from environment variables.
"""

from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import Optional


class Settings(BaseSettings):
    # Supabase Cloud
    SUPABASE_URL: str = "https://your-project.supabase.co"
    SUPABASE_ANON_KEY: str = "your-anon-key-here"
    SUPABASE_SERVICE_ROLE_KEY: Optional[str] = None
    CLIENT_SUPPLIER_DEVICE_ID: str = "SILARIS-SUPPLIER-DEVICE-01"

    # Serial / RFID
    ALLOWED_DRIVERS: str = "cp210"

    # Sync Worker
    SYNC_LOOP_INTERVAL_SECONDS: int = 30
    SYNC_MAX_RETRY_BEFORE_PERMANENT_FAIL: int = 10

    # HTTP Timeouts
    HTTPX_TIMEOUT_SYNC_SECONDS: int = 10
    HTTPX_TIMEOUT_ADMIN_SECONDS: int = 15

    # Database
    DATABASE_URL: str = "sqlite:///./local.db"

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()
