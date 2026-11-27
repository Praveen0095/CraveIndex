"""Central configuration. Tunable constants live here."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# Dish finder: balanced score = amount + BALANCED_KM_PENALTY * distance_km (lower is better).
BALANCED_KM_PENALTY = 20.0

# Input limits.
MAX_AMOUNT = 100000.0
MIN_RATING = 1
MAX_RATING = 5
MAX_TEXT_LENGTH = 200

# Dish finder shows at most this many cards.
RESULT_LIMIT = 10

# Local development default. Render supplies DATABASE_URL in production.
DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/craving_index"


def normalize_database_url(url: str) -> str:
    """Make sure the URL uses the psycopg 3 driver that SQLAlchemy expects."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def get_database_url() -> str:
    return normalize_database_url(os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL).strip())


LOCAL_HOSTS = ("localhost:*", "127.0.0.1:*", "[::1]:*")


@dataclass(frozen=True)
class Settings:
    database_url: str
    app_token: str = field(repr=False)
    cookie_secure: bool = True
    # Public host names the MCP endpoint may be reached under (for example the Render host).
    extra_allowed_hosts: tuple[str, ...] = ()

    @property
    def mcp_allowed_hosts(self) -> list[str]:
        return list(LOCAL_HOSTS) + list(self.extra_allowed_hosts)

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.environ.get("APP_TOKEN", "").strip()
        if not token:
            raise RuntimeError(
                "APP_TOKEN is not set. Set it in the environment before starting the app."
            )
        secure = os.environ.get("COOKIE_SECURE", "true").strip().lower() != "false"

        hosts: list[str] = []
        render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
        if render_host:
            hosts.append(render_host)
        for item in os.environ.get("ALLOWED_HOSTS", "").split(","):
            if item.strip():
                hosts.append(item.strip())

        return cls(
            database_url=get_database_url(),
            app_token=token,
            cookie_secure=secure,
            extra_allowed_hosts=tuple(hosts),
        )
