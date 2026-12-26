# src/researchops/config.py  (Week 1 version)
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (or .env locally)."""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str
    tavily_api_key: str

    model_smart: str = "claude-sonnet-5-5"   # planning, final writing
    model_fast: str = "claude-haiku-5-5"     # summaries, extraction, verification
    # Not in S1.4 (D2): Haiku/Sonnet 5.5 think by default, and thinking tokens count toward
    # max_tokens. Off keeps the plan's tight limits (e.g. verify: 400) safe. True = model default.
    llm_thinking: bool = False
    llm_timeout_s: float = 60.0
    llm_max_concurrency: int = 4             # max LLM calls in flight per process
    max_sources_per_query: int = 5
    # Week 4 (S4.1b): Langfuse tracing. Optional: without both keys, tracing is off.
    # langfuse 5.3 names the URL base_url (env LANGFUSE_BASE_URL); S4.1b's LANGFUSE_HOST is deprecated.
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"     # EU region; US: https://us.cloud.langfuse.com


@lru_cache
def get_settings() -> Settings:
    # Cached: read once. Fails at startup if a required key is missing.
    return Settings()
