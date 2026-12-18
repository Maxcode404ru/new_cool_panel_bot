import inspect
import json
import re
from pathlib import Path

from app.services import user_service

BASELINE_PATH = Path(__file__).parent / "user_service_surface.json"

_PINNED_PRIVATE = ("_apply_remnawave_data",)

_OWNED_PREFIX = "app.services.user"

_OWN_MODULE_PATH = re.compile(r"\bapp\.services\.user(?:_service|\.[a-z_]+)?\.")


def _normalise(signature: str) -> str:
    return _OWN_MODULE_PATH.sub("", signature)


def collect_surface() -> dict:
    surface = {}
    for name in dir(user_service):
        if name.startswith("_") and name not in _PINNED_PRIVATE:
            continue
        value = getattr(user_service, name)
        if inspect.ismodule(value):
            continue
        if not getattr(value, "__module__", "").startswith(_OWNED_PREFIX):
            continue
        if inspect.isfunction(value) or inspect.iscoroutinefunction(value):
            surface[name] = {
                "kind": "coroutine" if inspect.iscoroutinefunction(value) else "function",
                "signature": _normalise(str(inspect.signature(value))),
            }
        elif inspect.isclass(value):
            surface[name] = {"kind": "class", "bases": [b.__name__ for b in value.__bases__]}
        else:
            surface[name] = {"kind": type(value).__name__}
    return dict(sorted(surface.items()))


def test_user_service_public_surface_is_unchanged():
    assert BASELINE_PATH.exists(), (
        f"{BASELINE_PATH.name} is missing — regenerate it with "
        "`python -m tests.test_user_service_surface --write`"
    )
    expected = json.loads(BASELINE_PATH.read_text())
    actual = collect_surface()

    missing = sorted(set(expected) - set(actual))
    added = sorted(set(actual) - set(expected))
    assert not missing, f"names no longer exported by user_service: {missing}"
    assert not added, (
        f"names newly exported by user_service: {added} — regenerate the "
        "baseline if this is intended"
    )

    changed = {
        name: {"expected": expected[name], "actual": actual[name]}
        for name in expected
        if expected[name] != actual[name]
    }
    assert not changed, "user_service surface changed:\n" + json.dumps(changed, indent=2)


if __name__ == "__main__":
    import sys

    if "--write" in sys.argv:
        surface = collect_surface()
        BASELINE_PATH.write_text(json.dumps(surface, indent=2) + "\n")
        print(f"wrote {BASELINE_PATH} ({len(surface)} names)")
