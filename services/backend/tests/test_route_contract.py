import json
from pathlib import Path
from typing import get_args, get_origin

from fastapi.routing import APIRoute

from app.config import settings
from app.main import app

BASELINE_PATH = Path(__file__).parent / "route_contract.json"

_IGNORED_DEPENDENCIES = {"app.database.get_db"}


def _qualified(call) -> str:
    qualname = getattr(call, "__qualname__", None) or getattr(call, "__name__", None)
    if qualname is None:
        call = type(call)
        qualname = call.__qualname__
    return f"{getattr(call, '__module__', '?')}.{qualname}"


def _collect_dependencies(dependant, seen: set[str]) -> None:
    for sub in dependant.dependencies:
        if sub.call is not None:
            seen.add(_qualified(sub.call))
        _collect_dependencies(sub, seen)


def _annotation_repr(annotation) -> str:
    if annotation is None or annotation is type(None):
        return "None"
    origin = get_origin(annotation)
    if origin is not None:
        args = ", ".join(_annotation_repr(a) for a in get_args(annotation))
        origin_name = getattr(origin, "__name__", None) or str(origin)
        return f"{origin_name}[{args}]"
    return getattr(annotation, "__name__", None) or str(annotation)


def _response_model_contract(model):
    if model is None:
        return None
    origin = get_origin(model)
    if origin is not None:
        args = [_response_model_contract(arg) for arg in get_args(model)]
        origin_name = getattr(origin, "__name__", None) or str(origin)
        return {"container": origin_name, "of": args}

    fields = getattr(model, "model_fields", None)
    if fields is None:
        return {"name": getattr(model, "__name__", str(model))}
    return {
        "name": model.__name__,
        "fields": {
            field_name: {
                "type": _annotation_repr(field.annotation),
                "required": field.is_required(),
            }
            for field_name, field in sorted(fields.items())
        },
    }


def _portable_path(path: str) -> str:
    for setting_name in ("heleket_webhook_path", "platega_webhook_path"):
        configured = getattr(settings, setting_name)
        if configured and path == configured:
            return f"{{{setting_name}}}"
    return path


def collect_route_contract() -> list[dict]:
    entries: list[dict] = []
    for router in app.routes:
        if not hasattr(router, "effective_route_contexts"):
            continue
        for context in router.effective_route_contexts():
            route = context.original_route
            if not isinstance(route, APIRoute):
                continue
            if route.path == "/{path:path}":
                continue

            dependencies: set[str] = set()
            _collect_dependencies(route.dependant, dependencies)

            for method in sorted(context.methods):
                entries.append(
                    {
                        "method": method,
                        "path": _portable_path(context.path),
                        "dependencies": sorted(dependencies - _IGNORED_DEPENDENCIES),
                        "response_model": _response_model_contract(context.response_model),
                        "status_code": context.status_code,
                    }
                )
    entries.sort(key=lambda e: (e["path"], e["method"]))
    return entries


def _key(entry: dict) -> str:
    return f"{entry['method']} {entry['path']}"


def test_http_surface_matches_committed_baseline():
    assert BASELINE_PATH.exists(), (
        f"{BASELINE_PATH.name} is missing — regenerate it with "
        "`python -m tests.test_route_contract --write`"
    )
    expected = json.loads(BASELINE_PATH.read_text())
    actual = collect_route_contract()

    expected_by_key = {_key(e): e for e in expected}
    actual_by_key = {_key(e): e for e in actual}

    removed = sorted(set(expected_by_key) - set(actual_by_key))
    added = sorted(set(actual_by_key) - set(expected_by_key))
    assert not removed, f"routes disappeared from the API: {removed}"
    assert not added, (
        "routes appeared that the committed contract does not describe: "
        f"{added} — regenerate the baseline if this is intended"
    )

    changed = []
    for key in sorted(expected_by_key):
        if expected_by_key[key] != actual_by_key[key]:
            changed.append(
                {"route": key, "expected": expected_by_key[key], "actual": actual_by_key[key]}
            )
    assert not changed, "route contract changed:\n" + json.dumps(changed, indent=2, ensure_ascii=False)


def test_every_non_public_route_still_requires_authentication():
    public_paths = {
        "/api/2328pay",
        "/api/anore",
        "/api/rollypay",
        "/api/moxin",
        "{heleket_webhook_path}",
        "{platega_webhook_path}",
        "/api/auth/providers",
        "/api/auth/telegram/login",
        "/api/auth/telegram/callback",
        "/api/auth/telegram/webapp",
        "/api/auth/telegram/login-code",
        "/api/auth/telegram/login-code/status",
        "/api/auth/{provider}/login",
        "/api/auth/{provider}/callback",
        "/api/security/turnstile/config",
        "/api/security/turnstile/challenge",
        "/api/security/turnstile/verify",
        "/api/information/news",
        "/api/information/news/{broadcast_id}",
        "/api/information/media/{media_asset_id}",
        "/api/information/faq",
        "/api/information/documents",
        "/api/information/documents/{slug}",
        "/api/information/visibility",
        "/api/branding",
        "/api/branding/logo",
        "/api/branding/font",
        "/api/branding/qr",
        "/api/flags",
        "/api/flags/{code}.svg",
        "/api/maintenance",
        "/api/version",
        "/api/health/live",
        "/api/health/ready",
        "/api/health/dependencies",
        "/api/me/balance/payment-methods",
        "/api/payment-methods",
    }
    auth_markers = (
        "require_internal_key",
        "require_pitr_config_key",
        "require_admin",
        "require_admin_sse",
        "get_current_session",
        "get_current_session_sse",
        "get_current_user",
        "get_optional_current_user",
        "require_internal_or_cabinet_key",
        "get_internal_or_cabinet_session",
    )

    unauthenticated = []
    for entry in collect_route_contract():
        if entry["path"] in public_paths:
            continue
        if any(marker in dep for dep in entry["dependencies"] for marker in auth_markers):
            continue
        unauthenticated.append(f"{entry['method']} {entry['path']}")

    assert not unauthenticated, (
        "these routes resolve no authentication dependency and are not listed as public: "
        f"{sorted(unauthenticated)}"
    )


if __name__ == "__main__":
    import sys

    if "--write" in sys.argv:
        BASELINE_PATH.write_text(
            json.dumps(collect_route_contract(), indent=2, ensure_ascii=False) + "\n"
        )
        print(f"wrote {BASELINE_PATH} ({len(collect_route_contract())} routes)")
