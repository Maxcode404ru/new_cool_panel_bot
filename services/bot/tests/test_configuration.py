import pathlib
import re

import pytest
from pydantic import ValidationError

from config import Settings

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _template_variables(root: pathlib.Path) -> set[str]:
    text = (root / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"^([A-Z][A-Z0-9_]*)=", text, re.M))


def _runtime_sources() -> str:
    paths = [ROOT / "main.py", *ROOT.glob("*/**/*.py")]
    return "\n".join(
        p.read_text(encoding="utf-8") for p in paths if "tests" not in p.parts
    )


def test_env_example_matches_settings_fields(monorepo_root):
    fields = {name.upper() for name in Settings.model_fields}

    assert fields <= _template_variables(monorepo_root)


def test_every_setting_is_read_by_runtime_code():
    sources = _runtime_sources()
    unused = [name for name in Settings.model_fields if f"settings.{name}" not in sources]

    assert not unused, f"settings never read by the bot: {unused}"


def test_internal_api_key_is_required(monkeypatch):
    monkeypatch.delenv("INTERNAL_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("placeholder", ["", "change_me", "<REQUIRED>", "required"])
def test_internal_api_key_rejects_empty_or_placeholder_values(placeholder):
    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None, internal_api_key=placeholder)

    assert "input_value" not in str(raised.value)
    if placeholder:
        assert placeholder not in str(raised.value)


def test_local_docker_backend_may_use_http():
    settings = Settings(
        _env_file=None,
        internal_api_key="test-only-internal-api-key",
        backend_url="http://backend:8080/",
    )

    assert settings.backend_url == "http://backend:8080"


def test_remote_backend_requires_https():
    with pytest.raises(ValidationError) as raised:
        Settings(
            _env_file=None,
            internal_api_key="test-only-internal-api-key",
            backend_url="http://api.example.invalid",
        )

    assert "test-only-internal-api-key" not in str(raised.value)


def test_remote_https_backend_is_allowed():
    settings = Settings(
        _env_file=None,
        internal_api_key="test-only-internal-api-key",
        backend_url="https://api.example.invalid",
    )

    assert settings.backend_url == "https://api.example.invalid"


def test_example_format_defaults_and_documentation(monorepo_root):
    example = (monorepo_root / ".env.example").read_text(encoding="utf-8")
    docs = (monorepo_root / "docs" / "bot" / "configuration.md").read_text(encoding="utf-8")
    for line in example.splitlines():
        assert not line or re.fullmatch(r"### [A-Z0-9 &/-]+ ###|[A-Z][A-Z0-9_]*=.*", line)
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        field = Settings.model_fields.get(name.lower())
        if field is None:
            continue  # root template entries owned by other services
        assert f"`{name}`" in docs
        if field.is_required():
            assert value == "<REQUIRED>"
        else:
            expected = str(field.default).lower() if isinstance(field.default, bool) else str(field.default)
            assert value == expected


@pytest.mark.parametrize("name", list(Settings.model_fields))
@pytest.mark.parametrize("value", ["<REQUIRED>", "<OTHER_SETTING>", " <SECRET_42> "])
def test_every_setting_rejects_placeholders(name, value):
    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None, **{name.upper(): value})
    error = str(raised.value)
    assert name.upper() in error
    assert value not in error
    assert "input_value" not in error


@pytest.mark.parametrize("name", ["BOT_TOKEN", "BOT_USERNAME", "INTERNAL_API_KEY"])
def test_required_settings_reject_missing_values(monkeypatch, name):
    monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None)
    assert name in str(raised.value)


@pytest.mark.parametrize("name,value", [
    ("BOT_TOKEN", ""), ("BOT_TOKEN", "private-invalid-token"),
    ("BOT_TOKEN", "123456:" + "T" * 34), ("BOT_TOKEN", "123456:" + "T" * 35 + " "),
    ("BOT_USERNAME", ""), ("BOT_USERNAME", "@ExampleBot"),
    ("BOT_USERNAME", "bad/nameBot"), ("BOT_USERNAME", "ordinary_user"),
    ("INTERNAL_API_KEY", "   "),
])
def test_invalid_scalar_settings(name, value):
    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None, **{name: value})
    assert name in str(raised.value)
    assert "input_value" not in str(raised.value)
    assert "private-invalid" not in str(raised.value)


@pytest.mark.parametrize("name", ["BACKEND_URL"])
@pytest.mark.parametrize("url", [
    "", "relative/path", "ftp://example.invalid", "https://",
    "https://user:private-password@example.invalid",
    "https://example.invalid:private-invalid-port", "https://[private-invalid-host",
    "https://example.invalid:70000", "https://example.invalid:0",
    "https://example.invalid/a b", "https://example.invalid/\npath",
    "https://example.invalid\\path", "https://example.invalid/#fragment",
    "https://<PUBLIC_HOST>/path", "https://bad_host.invalid",
    "https://-bad.invalid", "https://example.invalid..", "https://999.999.999.999",
    "https://example.invalid:",
])
def test_invalid_urls_do_not_expose_values(name, url):
    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None, **{name: url})
    error = str(raised.value)
    assert name in error
    assert "private-" not in error
    assert "input_value" not in error


@pytest.mark.parametrize("url", ["http://localhost:8080", "http://127.0.0.1:8080", "http://[::1]:8080", "http://backend:8080"])
def test_local_backend_http_allowlist(url):
    assert Settings(_env_file=None, BACKEND_URL=url).backend_url == url


@pytest.mark.parametrize("name,url", [
    ("BACKEND_URL", "http://backend.example.invalid:8080"),
    ("BACKEND_URL", "http://backend@remote.example.invalid:8080"),
    ("BACKEND_URL", "https://example.invalid?key=private-query"),
])
def test_url_transport_and_backend_query_policy(name, url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{name: url})


def test_support_contact_url_is_not_a_local_setting():
    assert "support_contact_url" not in Settings.model_fields


def test_valid_config_and_secret_repr():
    settings = Settings(
        _env_file=None,
        BOT_TOKEN="123456:" + "T" * 35,
        BOT_USERNAME="ExampleTestBot",
        INTERNAL_API_KEY="test-only-internal-api-key",
    )
    assert settings.bot_token not in repr(settings)
    assert settings.internal_api_key.get_secret_value() not in repr(settings)


def test_startup_errors_are_safe_and_fail_before_polling(monorepo_root):
    import os
    import subprocess
    import sys

    environment = {
        key: value for key, value in os.environ.items()
        if key not in _template_variables(monorepo_root)
    }
    environment.update({
        "BOT_TOKEN": "private-invalid-token", "BOT_USERNAME": "ExampleTestBot",
        "INTERNAL_API_KEY": "private-test-api-key",
    })
    result = subprocess.run(
        [sys.executable, "main.py"], cwd=ROOT, env=environment,
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode != 0
    assert "BOT_TOKEN" in result.stderr
    for secret in ("private-invalid-token", "private-test-api-key"):
        assert secret not in result.stderr
    assert "Bot started" not in result.stderr
