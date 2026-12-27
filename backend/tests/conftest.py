"""Shared pytest fixtures providing an isolated DB per test via FastAPI dependency override."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.agent.providers import reset_provider_cooldowns
from app.api import auth as auth_api
from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app, reset_mcp_limiters

settings.lifecycle_worker_enabled = False
# Pin IST clock to 19:00 so both 10:00-23:00 and 18:00-02:00 windows are open in default tests.
settings.serving_clock_iso = "2026-12-27T19:00:00+05:30"


@pytest.fixture(autouse=True)
def _reset_eval_rate_limit() -> Generator[None, None, None]:
    auth_api._login_limiter.reset()
    auth_api._signup_limiter.reset()
    auth_api._eval_requests.clear()
    reset_provider_cooldowns()
    reset_mcp_limiters()
    yield
    auth_api._eval_requests.clear()
    reset_provider_cooldowns()
    reset_mcp_limiters()


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    db_file = tmp_path / "test.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app, base_url="http://localhost") as tc:
        yield tc
    app.dependency_overrides.clear()
