import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FLAGS_DIR = Path(__file__).resolve().parent.parent / "assets" / "flags"
_FLAG_CODE = re.compile(r"^[a-z]{2}(?:-[a-z]{2,3})?$")
_REGIONAL_INDICATOR_BASE = 0x1F1E6
_SPECIAL_EMOJI = {
    "gb-eng": "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F",
    "gb-sct": "\U0001F3F4\U000E0067\U000E0062\U000E0073\U000E0063\U000E0074\U000E007F",
    "gb-wls": "\U0001F3F4\U000E0067\U000E0062\U000E0077\U000E006C\U000E0073\U000E007F",
    "gb-nir": "\U0001F1EC\U0001F1E7",
    "us-hi": "\U0001F1FA\U0001F1F8",
    "iq-kr": "\U0001F1EE\U0001F1F6",
    "es-cn": "\U0001F1EA\U0001F1F8",
    "es-pv": "\U0001F1EA\U0001F1F8",
}


@dataclass(frozen=True)
class FlagInfo:
    code: str
    name: str


def normalize_flag_code(value: str) -> str:
    return value.strip().lower()


def is_valid_flag_code(value: str) -> bool:
    return bool(_FLAG_CODE.fullmatch(normalize_flag_code(value)))


@lru_cache(maxsize=1)
def flag_catalog() -> tuple[FlagInfo, ...]:
    payload = json.loads((FLAGS_DIR / "catalog.json").read_text(encoding="utf-8"))
    return tuple(FlagInfo(code=item["code"], name=item["name"]) for item in payload)


@lru_cache(maxsize=1)
def _flags_by_code() -> dict[str, FlagInfo]:
    return {flag.code: flag for flag in flag_catalog()}


def get_flag(code: str) -> FlagInfo | None:
    return _flags_by_code().get(normalize_flag_code(code))


def flag_url(code: str) -> str:
    return f"/api/flags/{normalize_flag_code(code)}.svg"


def flag_emoji(code: str) -> str:
    code = normalize_flag_code(code)
    if code in _SPECIAL_EMOJI:
        return _SPECIAL_EMOJI[code]
    if len(code) != 2 or not code.isascii() or not code.isalpha():
        return ""
    return "".join(
        chr(_REGIONAL_INDICATOR_BASE + ord(letter) - ord("A")) for letter in code.upper()
    )


@lru_cache(maxsize=256)
def flag_svg(code: str) -> bytes | None:
    code = normalize_flag_code(code)
    if get_flag(code) is None:
        return None
    try:
        return (FLAGS_DIR / f"{code}.svg").read_bytes()
    except FileNotFoundError:
        return None
