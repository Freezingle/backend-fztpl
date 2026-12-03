"""Unit tests for application settings and their production guards."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

SAFE_SECRET = "a-production-grade-secret-value-0123456789"


def build_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "development",
        "jwt_secret_key": SAFE_SECRET,
        "debug": False,
        "backend_cors_origins": ["https://app.example.com"],
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_cors_origins_parse_comma_separated_string() -> None:
    settings = build_settings(backend_cors_origins="https://a.example.com, https://b.example.com")

    assert settings.backend_cors_origins == ["https://a.example.com", "https://b.example.com"]


def test_cors_origins_parse_json_array_string() -> None:
    settings = build_settings(
        backend_cors_origins='["https://a.example.com", "https://b.example.com"]'
    )

    assert settings.backend_cors_origins == ["https://a.example.com", "https://b.example.com"]


def test_cors_origins_reject_invalid_url() -> None:
    with pytest.raises(ValidationError):
        build_settings(backend_cors_origins=["not-a-url"])


def test_debug_string_release_is_disabled() -> None:
    settings = build_settings(debug="release")

    assert settings.debug is False


def test_jwt_secret_must_be_long_enough() -> None:
    with pytest.raises(ValidationError):
        build_settings(jwt_secret_key="too-short")


def test_access_token_lifetime_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        build_settings(access_token_expire_minutes=0)


def test_refresh_token_lifetime_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        build_settings(refresh_token_expire_days=0)


def test_production_requires_a_real_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY must be changed in production"):
        build_settings(app_env="production", jwt_secret_key="change-this-local-development-secret")


def test_production_forbids_debug_mode() -> None:
    with pytest.raises(ValidationError, match="DEBUG must be disabled in production"):
        build_settings(app_env="production", debug=True)


def test_production_forbids_wildcard_cors_with_credentials() -> None:
    with pytest.raises(
        ValidationError, match="Wildcard CORS origins are not allowed in production"
    ):
        build_settings(app_env="production", backend_cors_origins=["*"])


def test_production_accepts_hardened_settings() -> None:
    settings = build_settings(app_env="production")

    assert settings.app_env == "production"
    assert settings.debug is False
