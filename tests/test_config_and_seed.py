import pytest
from sqlalchemy import func, select

import seed
from app.config import Settings, normalize_database_url
from app.models import Dish, Entry, PendingEntry, Venue


def test_app_refuses_to_start_without_token(monkeypatch):
    monkeypatch.delenv("APP_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="APP_TOKEN is not set"):
        Settings.from_env()


def test_blank_token_also_refuses_to_start(monkeypatch):
    monkeypatch.setenv("APP_TOKEN", "   ")
    with pytest.raises(RuntimeError):
        Settings.from_env()


def test_token_is_not_shown_in_settings_repr():
    settings = Settings(database_url="postgresql+psycopg://x", app_token="secret-value")
    assert "secret-value" not in repr(settings)


def test_render_style_database_url_is_normalized():
    assert (
        normalize_database_url("postgres://user:pw@host/db")
        == "postgresql+psycopg://user:pw@host/db"
    )
    assert (
        normalize_database_url("postgresql://user:pw@host/db")
        == "postgresql+psycopg://user:pw@host/db"
    )


def test_seed_loads_sample_data_once(db):
    message = seed.seed(db)
    assert "Loaded" in message
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(Venue)) == len(seed.SAMPLE_VENUES)
        assert session.scalar(select(func.count()).select_from(Entry)) == len(seed.SAMPLE_MEALS)
        assert session.scalar(select(func.count()).select_from(PendingEntry)) == len(
            seed.SAMPLE_PENDING
        )
        assert session.scalar(select(func.count()).select_from(Dish)) >= 3

    second = seed.seed(db)
    assert "already present" in second


def test_seed_reset_reloads_data(db):
    seed.seed(db)
    message = seed.seed(db, reset=True)
    assert "Loaded" in message
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(Entry)) == len(seed.SAMPLE_MEALS)
