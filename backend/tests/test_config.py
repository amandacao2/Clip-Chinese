from app.core.config import Settings


def test_cors_origins_from_comma_string(monkeypatch) -> None:
    monkeypatch.setenv("CLIPZH_CORS_ORIGINS", "https://a.example, https://b.example")
    assert Settings().cors_origins == ["https://a.example", "https://b.example"]


def test_secrets_are_masked() -> None:
    s = Settings(jwt_secret="topsecret-value-1234567890-abcdef")  # type: ignore[arg-type]
    assert "topsecret" not in repr(s)


def test_production_requires_real_secret_and_explicit_origins() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(env="prod")
    with pytest.raises(ValidationError, match="CORS_ORIGINS"):
        Settings(env="prod", jwt_secret="x" * 40, cors_origins=["*"])
    ok = Settings(env="prod", jwt_secret="x" * 40, cors_origins=["https://app.example"])
    assert ok.env == "prod"
