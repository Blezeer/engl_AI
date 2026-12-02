import os
from dataclasses import dataclass
from datetime import timedelta

from dotenv import load_dotenv


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"Set {name} in .env")
    return value


def positive_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        if value > 0:
            return value
    except ValueError:
        pass
    raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True)
class Settings:
    bot_token: str
    database_url: str
    ollama_url: str
    model: str
    model_timeout: int
    reminder_after: timedelta
    contact_check_seconds: int

    @classmethod
    def from_env(cls):
        load_dotenv()
        return cls(
            bot_token=required("BOT_TOKEN"),
            database_url=required("DATABASE_URL"),
            ollama_url=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
            model=os.getenv("LLM_MODEL", "qwen3:4b"),
            model_timeout=positive_int("LLM_TIMEOUT_SECONDS", 120),
            reminder_after=timedelta(hours=positive_int("REMINDER_AFTER_HOURS", 24)),
            contact_check_seconds=positive_int("CONTACT_CHECK_SECONDS", 30),
        )

