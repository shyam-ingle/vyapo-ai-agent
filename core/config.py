import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    db_path: str
    verify_token: str
    allow_unsigned_webhooks: bool
    llm_model: str = ""   # empty = the agent is off
    database_url: str = ""      # Supabase Postgres connection string (DATABASE_URL)
    use_local_db: bool = True     # USE_LOCAL_DB decides the database. The env default is false (Supabase); True here keeps tests local

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_path=os.getenv("VYAPO_DB_PATH", str(ROOT / "local_database.db")),
            verify_token=os.getenv("WHATSAPP_VERIFY_TOKEN", ""),
            allow_unsigned_webhooks=os.getenv("ALLOW_UNSIGNED_WEBHOOKS", "").lower() == "true",
            llm_model=os.getenv("VYAPO_LLM_MODEL", ""),
            database_url=os.getenv("DATABASE_URL", ""),
            use_local_db=os.getenv("USE_LOCAL_DB", "false").strip().lower() in ("1", "true", "yes"),
        )
