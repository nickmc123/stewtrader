from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STEWTRADER_", env_file=".env", extra="ignore")

    # Service
    api_key: str = ""  # required in production; empty disables auth (dev only)
    host: str = "127.0.0.1"
    port: int = 8080
    db_path: str = "stewtrader.db"

    # LLM (any OpenAI-compatible endpoint; Ollama's /v1 works out of the box)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "llama3.1"
    llm_api_key: str = "ollama"
    llm_timeout_seconds: float = 60.0

    # MT5 bridge (mt5linux RPyC server, or localhost on a Windows host)
    mt5_host: str = "localhost"
    mt5_port: int = 8001

    # Execution behavior
    confirm_required: bool = True
    confirmation_ttl_seconds: int = 300
    watcher_poll_seconds: float = 2.0

    # Risk limits
    allowed_symbols: str = ""  # comma-separated allowlist; empty = allow any symbol the broker offers
    max_volume_per_order: float = 1.0  # lots
    max_open_positions: int = 5
    max_total_volume: float = 3.0  # lots across all open positions
    max_risk_usd_per_order: float = 500.0
    max_daily_loss_usd: float = 1000.0

    @property
    def allowed_symbols_list(self) -> list[str]:
        return [s.strip().upper() for s in self.allowed_symbols.split(",") if s.strip()]


settings = Settings()
