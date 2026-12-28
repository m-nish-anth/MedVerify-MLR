"""One configuration path for CLI, API and worker. Local demonstration is loopback only."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
ROOT = Path(__file__).resolve().parent
ROLES = ("author", "reviewer", "medical", "safety", "curator", "auditor")
PRODUCTS = ("NORVASC", "LIPITOR", "COZAAR", "ZOCOR", "PLAVIX")
QUESTIONS = (
    "Does the selected indications section cover a fictional new use outside the listed indications?",
    "Does the selected label cover an unlisted population in this fictional training scenario?",
    "Which package configurations are listed in the How Supplied section?",
)


def flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() == "true"


@dataclass(frozen=True)
class Settings:
    url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///.data/medverify.db"))
    local: bool = field(default_factory=lambda: os.getenv("MEDVERIFY_ENV", "local") == "local")
    embedded: bool = field(
        default_factory=lambda: flag(
            "EMBEDDED_WORKER", "true" if os.getenv("MEDVERIFY_ENV", "local") == "local" else "false"
        )
    )
    readonly: bool = field(default_factory=lambda: flag("READ_ONLY"))
    data: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", ".data")))
    events: bool = field(default_factory=lambda: flag("ENABLE_EVENTS", "true"))
    exports: bool = field(default_factory=lambda: flag("ENABLE_EXPORTS", "true"))
    public_host: str = field(default_factory=lambda: os.getenv("PUBLIC_HOST", ""))

    def __post_init__(self):
        if not self.local and (not self.public_host or not self.url.startswith("postgresql")):
            raise ValueError("Private mode needs PUBLIC_HOST and PostgreSQL")
        self.data.mkdir(exist_ok=True, parents=True)
