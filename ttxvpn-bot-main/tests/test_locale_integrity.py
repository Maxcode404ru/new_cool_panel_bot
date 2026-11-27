import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOCALES = ROOT / "locales"
PLACEHOLDER = re.compile(r"\{(\w+)\}")
USAGE = re.compile(r"""(?<![A-Za-z0-9_])t\[\s*["'](\w+)["']\s*\]\s*(\.format\()?""")


def _load(code: str) -> dict:
    return json.loads((LOCALES / f"{code}.json").read_text(encoding="utf-8"))


def _sources() -> list[pathlib.Path]:
    return sorted(p for p in ROOT.rglob("*.py") if ".git" not in p.parts and "tests" not in p.parts)


def test_russian_and_english_locales_have_identical_keys():
    ru, en = _load("ru"), _load("en")
    assert set(ru) == set(en)


def test_russian_and_english_locales_have_identical_placeholders():
    ru, en = _load("ru"), _load("en")
    mismatched = {
        key
        for key in ru
        if set(PLACEHOLDER.findall(ru[key])) != set(PLACEHOLDER.findall(en[key]))
    }
    assert not mismatched


def test_every_used_locale_key_exists_in_both_languages():
    ru, en = _load("ru"), _load("en")
    used = {m.group(1) for path in _sources() for m in USAGE.finditer(path.read_text(encoding="utf-8"))}
    missing = {key for key in used if key not in ru or key not in en}
    assert not missing


def test_placeholder_locale_keys_are_formatted_before_rendering():
    """A key carrying {placeholders} must never reach the user unformatted."""
    ru = _load("ru")
    needs_format = {key for key, value in ru.items() if PLACEHOLDER.search(value)}

    offenders = []
    for path in _sources():
        lines = path.read_text(encoding="utf-8").splitlines()
        for lineno, line in enumerate(lines, 1):
            for match in USAGE.finditer(line):
                if match.group(1) in needs_format and not match.group(2):
                    context = "\n".join(lines[max(0, lineno - 3):lineno])
                    if "stars_invoice_title(" in context:
                        continue
                    offenders.append(f"{path.relative_to(ROOT)}:{lineno} {match.group(1)}")
    assert not offenders, "unformatted placeholder keys: " + ", ".join(offenders)


def test_all_locale_keys_are_referenced_by_code():
    ru = _load("ru")
    blob = "\n".join(path.read_text(encoding="utf-8") for path in _sources())
    unused = [key for key in ru if f'"{key}"' not in blob and f"'{key}'" not in blob]
    assert not unused, f"unused locale keys: {unused}"
