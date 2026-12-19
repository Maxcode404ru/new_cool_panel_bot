import os
import pathlib
import sys

os.environ["INTERNAL_API_KEY"] = "test-only-internal-api-key"
os.environ["BOT_TOKEN"] = "123456789:" + "T" * 35
os.environ["BOT_USERNAME"] = "ExampleTestBot"

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from services import api, backend_health, runtime_config  # noqa: E402

EXPLICIT_MONOREPO_ROOT = os.environ.get("TTXVPN_ROOT")
MONOREPO_ROOT = pathlib.Path(EXPLICIT_MONOREPO_ROOT) if EXPLICIT_MONOREPO_ROOT else ROOT.parent.parent


@pytest.fixture(scope="session")
def monorepo_root() -> pathlib.Path:
    """Root checkout for the shared template and docs.

    The bot image contains only the service context; the standard test run
    mounts the root template and docs read-only and sets TTXVPN_ROOT.
    """
    if not (MONOREPO_ROOT / ".env.example").is_file():
        if EXPLICIT_MONOREPO_ROOT:
            pytest.fail(f"TTXVPN_ROOT={MONOREPO_ROOT} does not contain .env.example")
        pytest.skip("monorepo root is outside the bot image; set TTXVPN_ROOT to a mounted checkout")
    return MONOREPO_ROOT


@pytest.fixture(autouse=True)
def _reset_backend_monitor():
    backend_health.monitor.reset()
    yield
    backend_health.monitor.reset()


@pytest.fixture(autouse=True)
def _synthetic_public_origin():
    previous = api._branding_public_origin_cache
    api._branding_public_origin_cache = "https://cabinet.example.invalid"
    yield
    api._branding_public_origin_cache = previous


@pytest.fixture(autouse=True)
def _synthetic_runtime_settings():
    previous = runtime_config._cached
    runtime_config._cached = runtime_config.BotRuntimeSettings(
        stars_min_amount=1, heartbeat_interval_seconds=30
    )
    yield
    runtime_config._cached = previous
