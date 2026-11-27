"""Shared fixtures. Tests run against a real PostgreSQL database.

Set TEST_DATABASE_URL to point somewhere else. Every test starts with empty tables.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, normalize_database_url
from app.db import Database
from app.main import create_app

TEST_TOKEN = "test-token-for-pytest-only"
TEST_DATABASE_URL = normalize_database_url(
    os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@localhost:5432/craving_index_test",
    )
)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=TEST_DATABASE_URL,
        app_token=TEST_TOKEN,
        cookie_secure=False,
        extra_allowed_hosts=("testserver",),
    )


@pytest.fixture
def db(settings: Settings) -> Iterator[Database]:
    database = Database(settings.database_url)
    database.drop_all()
    database.create_all()
    yield database
    database.drop_all()
    database.dispose()


@pytest.fixture
def session(db: Database):
    with db.session() as session:
        yield session


@pytest.fixture
def client(settings: Settings, db: Database) -> Iterator[TestClient]:
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def logged_in_client(client: TestClient) -> TestClient:
    response = client.post("/login", data={"token": TEST_TOKEN}, follow_redirects=False)
    assert response.status_code == 303
    return client
