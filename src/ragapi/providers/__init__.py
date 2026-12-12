"""Answer providers: offline (default) and Gemini (live mode, never run by CI)."""

from ..settings import Settings
from .base import Provider


def make_provider(settings: Settings) -> Provider:
    if settings.provider == "gemini":
        from .gemini import GeminiProvider

        if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value().strip():
            raise ValueError("RAG_PROVIDER=gemini needs GEMINI_API_KEY")
        return GeminiProvider.from_api_key(settings.gemini_api_key.get_secret_value())
    from .offline import OfflineProvider

    return OfflineProvider()
