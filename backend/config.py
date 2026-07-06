"""
# config.py — App Configuration (forced reload) settings loaded from .env via pydantic-settings.
A single `settings` singleton is imported everywhere in the codebase.
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# The .env file lives in the project root, one level above this backend/ folder
_ENV_FILE = Path(__file__).parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Supabase ──────────────────────────────────────────────────────────
    supabase_url: str
    supabase_service_key: str

    # ── Deepgram ──────────────────────────────────────────────────────────
    deepgram_api_key: str
    deepgram_endpointing: int = 1500

    # ── OpenAI ────────────────────────────────────────────────────────────
    openai_api_key: str

    # ── ElevenLabs ────────────────────────────────────────────────────────
    elevenlabs_api_key: str
    elevenlabs_voice_id: str = "EXAVITQu4vr4xnSDxMaL"  # Sarah (Free tier compatible)

    # ── Notifications — SendPK (SMS) ─────────────────────────────────────
    sendpk_username: str = ""
    sendpk_password: str = ""

    # ── Notifications — Resend (Email) ───────────────────────────────────
    resend_api_key: str = ""
    resend_from_email: str = "SmileCare Dental <onboarding@resend.dev>"

    # ── Cron — Reminder endpoint secret ──────────────────────────────────
    cron_secret: str = ""

    # ── App ───────────────────────────────────────────────────────────────
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    base_url: str = "https://your-ngrok-or-domain.com"
    use_db_session: bool = False


# Singleton — import this everywhere
settings = Settings()
