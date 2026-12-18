import json

import pytest

from app.services import notify

URL = "/api/system/errors"


def _report(**overrides):
    body = {
        "service": "bot",
        "counts": {"aiogram.event": 2, "services.api": 1},
        "lines": ["line one", "line two", "line three"],
    }
    body.update(overrides)
    return body


@pytest.fixture
def delivered(monkeypatch):
    calls = []

    async def fake_report(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(notify, "notify_error_report", fake_report)
    return calls


# ─── Endpoint ───────────────────────────────────────────────────────────────


async def test_a_report_without_the_internal_key_is_forbidden(client, delivered):
    response = await client.post(URL, json=_report())
    assert response.status_code == 403
    assert delivered == []


async def test_a_report_with_a_wrong_internal_key_is_forbidden(client, delivered):
    response = await client.post(URL, json=_report(), headers={"X-Internal-Key": "wrong"})
    assert response.status_code == 403
    assert delivered == []


async def test_an_accepted_report_is_delivered_under_the_service_category(client, internal_auth, delivered):
    response = await client.post(URL, json=_report(dropped_lines=4), headers=internal_auth)
    assert response.status_code == 202
    assert response.json() == {"accepted": True}
    assert delivered == [{
        "category": "Bot",
        "type_counts": {"aiogram.event": 2, "services.api": 1},
        "total": 3,
        "raw_log_text": "line one\nline two\nline three",
        "dropped_lines": 4,
    }]


async def test_warning_only_report_is_accepted_and_keeps_warning_context(
    client, internal_auth, delivered, monkeypatch
):
    from app import logging_setup

    written = []
    monkeypatch.setattr(
        logging_setup,
        "write_service_log",
        lambda config, service, level, lines: written.append((service, level, lines)),
    )

    response = await client.post(
        URL,
        json=_report(
            counts={"shared.logger": 2},
            lines=[],
            warning_counts={"shared.logger": 3, "warning.logger": 1},
            warnings=["warning one", "warning two"],
        ),
        headers=internal_auth,
    )

    assert response.status_code == 202
    assert response.json() == {"accepted": True}
    assert delivered == [{
        "category": "Bot",
        "type_counts": {"shared.logger": 5, "warning.logger": 1},
        "total": 2,
        "raw_log_text": "warning one\nwarning two",
        "dropped_lines": 0,
    }]
    assert written == [("bot", "ERROR", []), ("bot", "WARNING", ["warning one", "warning two"])]


@pytest.mark.parametrize(
    "overrides",
    [
        {"service": "worker"},
        {"lines": []},
        {"lines": ["x" * 8001]},
        {"lines": ["x"] * 5001},
        {"counts": {"logger": -1}},
        {"counts": {f"logger{index}": 1 for index in range(201)}},
        {"dropped_lines": -1},
    ],
)
async def test_an_invalid_report_is_rejected(client, internal_auth, delivered, overrides):
    response = await client.post(URL, json=_report(**overrides), headers=internal_auth)
    assert response.status_code == 422
    assert delivered == []


async def test_empty_report_error_has_a_stable_number(client, internal_auth, delivered):
    response = await client.post(
        URL,
        json=_report(lines=[], warnings=[]),
        headers=internal_auth,
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "error_report_empty"}
    assert response.headers["x-error-number"] == "E5008"
    assert delivered == []


async def test_a_rejected_report_does_not_echo_its_payload(client, internal_auth, delivered):
    response = await client.post(URL, json=_report(lines=["x"] * 5001), headers=internal_auth)
    assert response.status_code == 422
    assert '"x"' not in response.text
    assert len(response.text) < 2000


async def test_an_oversized_report_is_rejected(client, internal_auth, delivered):
    payload = json.dumps(_report(lines=["x" * 8000] * 300))
    response = await client.post(
        URL, content=payload, headers={**internal_auth, "Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert delivered == []


async def test_malformed_json_is_rejected(client, internal_auth, delivered):
    response = await client.post(
        URL, content=b"{not json", headers={**internal_auth, "Content-Type": "application/json"}
    )
    assert response.status_code == 422
    assert delivered == []


# ─── Report text ────────────────────────────────────────────────────────────


def _capture_send(monkeypatch):
    sent = []

    async def fake_send(event_key, text, document=None, error_channel=False):
        sent.append((event_key, text, document, error_channel))

    monkeypatch.setattr(notify, "_send", fake_send)
    return sent


async def test_the_report_names_dropped_lines_and_escapes_logger_names(monkeypatch):
    sent = _capture_send(monkeypatch)
    await notify.notify_error_report(
        category="Bot", type_counts={"<script>": 1}, total=1, raw_log_text="boom", dropped_lines=7,
    )
    event_key, text, document, error_channel = sent[0]
    assert (event_key, error_channel) == ("error_report", True)
    assert "Потеряно строк: 7" in text
    assert "&lt;script&gt;" in text and "<script>" not in text
    assert document[0].startswith("errors_bot_") and document[1] == b"boom"


async def test_a_report_without_dropped_lines_keeps_the_existing_format(monkeypatch):
    sent = _capture_send(monkeypatch)
    await notify.notify_error_report(category="Backend", type_counts={"app": 2}, total=2, raw_log_text="x")
    text = sent[0][1]
    assert "Потеряно" not in text
    assert "🔢 Всего: 2\n\n🕐 " in text
