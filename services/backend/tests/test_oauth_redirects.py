import pytest

from app.config import settings
from app.services.external_auth.redirects import provider_callback_url


def _set_origins(monkeypatch, value: str) -> None:
    monkeypatch.setattr(settings, "allowed_origins", value)


def test_empty_base_uses_the_first_valid_https_allowed_origin(monkeypatch):
    _set_origins(
        monkeypatch,
        ",".join(
            (
                "http://dev.example.com",
                "https://bad.example.com/path",
                "https://user:password@bad.example.com",
                "https://vpn.example.com:8443/",
                "https://later.example.com",
            )
        ),
    )
    monkeypatch.setattr(settings, "oauth_redirect_base_url", "")

    assert settings.get_oauth_redirect_base_url() == "https://vpn.example.com:8443"


def test_explicit_base_wins_over_allowed_origins(monkeypatch):
    _set_origins(monkeypatch, "https://site.example.com")
    monkeypatch.setattr(settings, "oauth_redirect_base_url", "http://auth.example.com:8080/")

    assert settings.get_oauth_redirect_base_url() == "http://auth.example.com:8080"


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("telegram", "https://auth.example.com/api/auth/telegram/callback"),
        ("google", "https://auth.example.com/api/auth/google/callback"),
        ("yandex", "https://auth.example.com/api/auth/yandex/callback"),
        ("discord", "https://auth.example.com/api/auth/discord/callback"),
        ("github", "https://auth.example.com/api/auth/github/callback"),
    ],
)
def test_every_provider_uses_the_same_canonical_builder(monkeypatch, provider, expected):
    monkeypatch.setattr(settings, "oauth_redirect_base_url", "https://auth.example.com")

    assert provider_callback_url(provider) == expected


@pytest.mark.parametrize(
    "value",
    [
        "https://auth.example.com/api",
        "https://auth.example.com/path",
        "https://auth.example.com?x=1",
        "https://auth.example.com#fragment",
        "https://user:password@auth.example.com",
        " https://auth.example.com",
        "https://auth.example.com ",
        "https://auth.example.com\\path",
        "ftp://auth.example.com",
        "https://auth.example.com:bad",
        "https://auth.example.com:0",
        "not-an-origin",
    ],
)
def test_invalid_explicit_base_is_rejected(monkeypatch, value):
    monkeypatch.setattr(settings, "oauth_redirect_base_url", value)

    with pytest.raises(RuntimeError, match="OAUTH_REDIRECT_BASE_URL"):
        settings.get_oauth_redirect_base_url()


def test_empty_base_requires_an_https_allowed_origin(monkeypatch):
    _set_origins(monkeypatch, "http://dev.example.com")
    monkeypatch.setattr(settings, "oauth_redirect_base_url", "")

    with pytest.raises(RuntimeError, match="ALLOWED_ORIGINS"):
        settings.get_oauth_redirect_base_url()
