"""database/client.py — Supabase client singleton."""

from supabase import Client, create_client

from config import settings
from utils.logger import get_logger

logger = get_logger(__name__)

_client: Client | None = None


def get_client() -> Client:
    """Return the shared Supabase client, creating it on first call."""
    global _client
    if _client is None:
        _client = create_client(settings.supabase_url, settings.supabase_service_key)
        logger.info("Supabase client initialised", extra={"url": settings.supabase_url})
    return _client
