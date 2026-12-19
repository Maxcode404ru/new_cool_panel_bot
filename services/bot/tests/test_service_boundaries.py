import pathlib


ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_error_reporting_uses_backend_transport_only():
    sources = "\n".join(
        (ROOT / path).read_text(encoding="utf-8")
        for path in ("main.py", "services/api.py", "utils/error_log.py")
    )

    assert "telegram_" + "notify" not in sources
    assert "send_" + "document" not in sources
    assert "ERROR_" + "CHAT" not in sources
    assert "NOTIFICATION_" + "CHAT" not in sources
    assert "/api/system/errors" in sources


def test_runtime_configuration_has_no_technical_destinations(monorepo_root):
    config = (ROOT / "config.py").read_text(encoding="utf-8")
    example = (monorepo_root / ".env.example").read_text(encoding="utf-8")

    assert "error_" + "chat" not in config.lower()
    assert "notification_" + "chat" not in config.lower()
    assert "ERROR_" + "CHAT" not in example
    assert "NOTIFICATION_" + "CHAT" not in example
