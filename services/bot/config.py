import re
from ipaddress import ip_address
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _is_valid_hostname(hostname: str | None) -> bool:
    if not hostname:
        return False
    try:
        ip_address(hostname)
        return True
    except ValueError:
        return len(hostname) <= 253 and all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in hostname.removesuffix(".").split(".")
        ) and not re.fullmatch(r"[0-9.]+", hostname)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
        alias_generator=str.upper,
        populate_by_name=True,
    )

    bot_token: str = Field(repr=False)
    bot_username: str
    backend_url: str = "http://backend:8080"
    internal_api_key: SecretStr

    @field_validator("*", mode="before")
    @classmethod
    def reject_placeholders(cls, value, info: ValidationInfo):
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if isinstance(raw, str) and (
            re.search(r"<[A-Z0-9_]+>", raw, re.IGNORECASE)
            or raw.strip().casefold() in {"change_me", "changeme", "required", "your_token_here"}
        ):
            raise ValueError(f"{info.field_name.upper()} must not contain a placeholder")
        return value

    @field_validator("bot_token")
    @classmethod
    def validate_bot_token(cls, value: str) -> str:
        if not re.fullmatch(r"[1-9][0-9]*:[A-Za-z0-9_-]{35}", value):
            raise ValueError("BOT_TOKEN must be a valid Telegram bot token")
        return value

    @field_validator("bot_username")
    @classmethod
    def validate_bot_username(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", value) or not value.lower().endswith("bot"):
            raise ValueError("BOT_USERNAME must be a bot username without @")
        return value

    @field_validator("internal_api_key")
    @classmethod
    def validate_internal_api_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("INTERNAL_API_KEY must be set")
        return value

    @field_validator("backend_url")
    @classmethod
    def validate_url(cls, value: str, info: ValidationInfo) -> str:
        name = info.field_name.upper()
        try:
            parsed = urlsplit(value)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            raise ValueError(f"{name} must be a valid absolute HTTP(S) URL") from None

        valid_host = _is_valid_hostname(hostname)

        if (
            parsed.scheme not in {"http", "https"}
            or not valid_host
            or parsed.username is not None
            or parsed.password is not None
            or any(char.isspace() or ord(char) < 32 for char in value)
            or "\\" in value
            or parsed.fragment
            or port == 0
            or parsed.netloc.endswith(":")
            or parsed.query
        ):
            raise ValueError(f"{name} must be an absolute HTTP(S) URL without credentials or fragments")

        local_http_hosts = {"backend", "localhost", "127.0.0.1", "::1"}
        if parsed.scheme == "http" and hostname.casefold() not in local_http_hosts:
            raise ValueError("BACKEND_URL must use HTTPS outside the trusted local backend network")

        return value.rstrip("/")


settings = Settings()
