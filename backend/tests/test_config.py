from app.core.config import Settings


def test_cors_origins_from_comma_string(monkeypatch) -> None:
    monkeypatch.setenv("CLIPZH_CORS_ORIGINS", "https://a.example, https://b.example")
    assert Settings().cors_origins == ["https://a.example", "https://b.example"]


def test_secrets_are_masked() -> None:
    s = Settings(jwt_secret="topsecret-value-1234567890-abcdef")  # type: ignore[arg-type]
    assert "topsecret" not in repr(s)
