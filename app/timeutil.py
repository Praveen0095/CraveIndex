"""Date helpers in the owner's time zone."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

APP_TIMEZONE = ZoneInfo("Asia/Kolkata")


def today_local() -> date:
    return datetime.now(APP_TIMEZONE).date()
