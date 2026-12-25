import pytest
from pydantic import ValidationError

from upb_assistant.config import Settings


def test_default_settings() -> None:
    settings = Settings(_env_file=None)

    assert settings.app_env == "development"
    assert settings.log_level == "INFO"
    assert settings.llm_provider == "gemini"
    assert settings.embedding_dimensions == 768


def test_settings_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "512")

    settings = Settings(_env_file=None)

    assert settings.app_env == "production"
    assert settings.log_level == "WARNING"
    assert settings.embedding_dimensions == 512


def test_settings_reject_invalid_app_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "invalid")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_cors_origin_list_parses_and_normalizes_origins() -> None:
    settings = Settings(
        _env_file=None,
        cors_origins=" https://app.example.com/ , http://localhost:3000 , ",
    )
    assert settings.cors_origin_list == [
        "https://app.example.com",
        "http://localhost:3000",
    ]

    empty = Settings(_env_file=None, cors_origins="   ")
    assert empty.cors_origin_list == []


def test_settings_reject_invalid_rate_limit_and_retrieval_bounds() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, rate_limit_requests=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, retrieval_min_similarity=1.5)


def test_database_url_normalizes_postgres_schemes() -> None:
    neon = Settings(
        _env_file=None,
        database_url="postgresql://user:pass@ep-demo.neon.tech/neondb?sslmode=require",
    )
    assert neon.database_url == (
        "postgresql+psycopg://user:pass@ep-demo.neon.tech/neondb?sslmode=require"
    )

    legacy = Settings(_env_file=None, database_url="postgres://user:pass@host:5432/db")
    assert legacy.database_url == "postgresql+psycopg://user:pass@host:5432/db"

    already_psycopg = Settings(
        _env_file=None, database_url="postgresql+psycopg://user:pass@host:5432/db"
    )
    assert already_psycopg.database_url == "postgresql+psycopg://user:pass@host:5432/db"

    sqlite = Settings(_env_file=None, database_url="sqlite:///:memory:")
    assert sqlite.database_url == "sqlite:///:memory:"
