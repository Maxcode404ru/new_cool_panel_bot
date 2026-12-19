import json
import logging

from services import stars_receipts
from services.api import ApiHttpError

RESERVATION_ID = "5a6d22c9-cc6d-49a7-af6f-4dc765ec57f1"


def _spool(monkeypatch, tmp_path):
    path = tmp_path / "stars_receipts.json"
    monkeypatch.setattr(stars_receipts, "SPOOL_PATH", path)
    return path


def _receipt(**overrides) -> dict:
    receipt = {
        "kind": "reservation",
        "reservation_id": RESERVATION_ID,
        "telegram_id": 77,
        "stars_amount": 50,
        "telegram_charge_id": "charge-secret-id",
        "language_code": "ru",
        "created_at": 0,
        "attempts": 0,
        "next_attempt_at": 0,
    }
    receipt.update(overrides)
    return receipt


async def test_retryable_failure_is_kept_with_backoff(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)

    async def unavailable(*_args):
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", unavailable)
    receipt = _receipt()
    stars_receipts.persist(receipt)

    outcome = await stars_receipts.attempt(receipt)

    assert outcome["status"] == "retry"
    [stored] = stars_receipts.pending()
    assert stored["attempts"] == 1
    assert stored["next_attempt_at"] > 0


async def test_retry_delay_is_capped(monkeypatch):
    assert stars_receipts._retry_delay(0) == stars_receipts.RETRY_INTERVAL_SECONDS
    assert stars_receipts._retry_delay(50) == stars_receipts.MAX_BACKOFF_SECONDS


async def test_charge_conflict_is_kept_for_support_without_logging_identifiers(
    monkeypatch, tmp_path, caplog,
):
    _spool(monkeypatch, tmp_path)

    async def conflict(*_args):
        raise ApiHttpError(409, "/api/payments/stars/settle", "stars_charge_conflict")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", conflict)
    receipt = _receipt()
    stars_receipts.persist(receipt)

    with caplog.at_level(logging.ERROR, logger="services.stars_receipts"):
        outcome = await stars_receipts.attempt(receipt)

    assert outcome["status"] == "support"
    [stored] = stars_receipts.pending()
    assert stored["needs_support"] is True
    assert "charge-secret-id" not in caplog.text
    assert "77" not in caplog.text


async def test_definitive_settlement_removes_the_receipt(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)

    async def settled(*_args):
        return {"status": "balance_refunded", "user": {"balance": "100.00"}}

    monkeypatch.setattr(stars_receipts.api, "settle_stars", settled)
    receipt = _receipt()
    stars_receipts.persist(receipt)

    outcome = await stars_receipts.attempt(receipt)

    assert outcome == {"status": "balance_refunded", "user": {"balance": "100.00"}, "detail": None}
    assert stars_receipts.pending() == []


async def test_duplicate_successful_payment_persist_does_not_reset_retry_state(
    monkeypatch, tmp_path,
):
    _spool(monkeypatch, tmp_path)
    stars_receipts.persist(_receipt(attempts=3, next_attempt_at=999))
    stars_receipts.persist(_receipt())

    [stored] = stars_receipts.pending()
    assert stored["attempts"] == 3
    assert stored["next_attempt_at"] == 999


async def test_deliver_due_skips_support_and_future_receipts(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    settle_calls = []

    async def settled(receipt_id, *_args):
        settle_calls.append(receipt_id)
        return {"status": "completed", "user": {}}

    monkeypatch.setattr(stars_receipts.api, "settle_stars", settled)
    stars_receipts.persist(_receipt(telegram_charge_id="charge-support", needs_support=True))
    stars_receipts.persist(_receipt(telegram_charge_id="charge-future", next_attempt_at=9e12))
    stars_receipts.persist(_receipt(telegram_charge_id="charge-due"))

    async def notify(*_args):
        return None

    delivered = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert delivered == 1
    assert settle_calls == [RESERVATION_ID]
    remaining = {item["telegram_charge_id"] for item in stars_receipts.pending()}
    assert remaining == {"charge-support", "charge-future"}


def test_corrupt_spool_is_set_aside_not_overwritten(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    path.write_text("{not json", encoding="utf-8")

    assert stars_receipts._load() == {}
    assert not path.exists()
    backups = list(tmp_path.glob("stars_receipts.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"


def test_non_utf8_spool_is_set_aside_not_overwritten(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    payload = b"\xff\xfe\x00not utf-8"
    path.write_bytes(payload)

    assert stars_receipts._load() == {}
    assert not path.exists()
    backups = list(tmp_path.glob("stars_receipts.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == payload


def test_non_object_spool_is_set_aside_not_overwritten(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    path.write_text("[1, 2]", encoding="utf-8")

    assert stars_receipts._load() == {}
    assert not path.exists()
    backups = list(tmp_path.glob("stars_receipts.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "[1, 2]"


def test_corrupt_spool_that_cannot_be_set_aside_is_never_overwritten(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    path.write_text("{not json", encoding="utf-8")

    def failing_link(*_args, **_kwargs):
        raise OSError("synthetic link failure")

    monkeypatch.setattr(stars_receipts.os, "link", failing_link)

    assert stars_receipts._load() is None
    assert path.read_text(encoding="utf-8") == "{not json"
    assert stars_receipts.persist(_receipt()) is False
    assert path.read_text(encoding="utf-8") == "{not json"


def test_two_corrupt_spools_in_one_second_are_both_preserved(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    monkeypatch.setattr(stars_receipts.time, "time", lambda: 1_700_000_000)

    for payload in ("{first", "{second"):
        path.write_text(payload, encoding="utf-8")
        path.chmod(0o640)
        assert stars_receipts._load() == {}

    backups = list(tmp_path.glob("stars_receipts.json.corrupt-*"))
    assert len(backups) == 2
    assert sorted(backup.read_text(encoding="utf-8") for backup in backups) == [
        "{first",
        "{second",
    ]
    assert {backup.stat().st_mode & 0o777 for backup in backups} == {0o640}


def test_quarantine_retries_when_the_name_already_exists(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    existing = tmp_path / "stars_receipts.json.corrupt-collision"
    existing.write_text("older diagnostic", encoding="utf-8")
    real_name = stars_receipts._quarantine_name
    names = iter(["stars_receipts.json.corrupt-collision"])
    monkeypatch.setattr(
        stars_receipts, "_quarantine_name", lambda: next(names, None) or real_name()
    )
    path.write_text("{corrupt", encoding="utf-8")

    assert stars_receipts._load() == {}

    assert existing.read_text(encoding="utf-8") == "older diagnostic"
    backups = list(tmp_path.glob("stars_receipts.json.corrupt-*"))
    assert len(backups) == 2
    assert sorted(backup.read_text(encoding="utf-8") for backup in backups) == [
        "older diagnostic",
        "{corrupt",
    ]


def test_quarantine_unlink_failure_keeps_bytes_and_reports_failure(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    path.write_text("{not json", encoding="utf-8")
    real_unlink = stars_receipts.os.unlink

    def failing_unlink(target):
        if str(target) == str(path):
            raise OSError("synthetic unlink failure")
        return real_unlink(target)

    monkeypatch.setattr(stars_receipts.os, "unlink", failing_unlink)

    assert stars_receipts._load() is None
    assert path.read_text(encoding="utf-8") == "{not json"
    backups = list(tmp_path.glob("stars_receipts.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not json"


def test_spool_round_trip_is_json_and_atomic(monkeypatch, tmp_path):
    path = _spool(monkeypatch, tmp_path)
    stars_receipts.persist(_receipt())

    data = json.loads(path.read_text(encoding="utf-8"))
    assert list(data) == ["reservation:charge-secret-id"]
    assert data["reservation:charge-secret-id"]["reservation_id"] == RESERVATION_ID
    assert not list(tmp_path.glob(".stars-receipts-*"))


async def test_repeated_delivery_does_not_reset_stored_backoff(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    calls = []

    async def unavailable(*_args):
        calls.append(1)
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", unavailable)
    stars_receipts.persist(_receipt())

    await stars_receipts.attempt(_receipt())
    [stored] = stars_receipts.pending()
    assert stored["attempts"] == 1

    # A repeated successful_payment delivery carries a fresh dict.
    outcome = await stars_receipts.attempt(_receipt())
    assert outcome["status"] == "retry"
    assert len(calls) == 1  # skipped while the stored backoff is active

    data = stars_receipts._load()
    data["reservation:charge-secret-id"]["next_attempt_at"] = 0
    stars_receipts._save(data)
    await stars_receipts.attempt(_receipt())

    [stored] = stars_receipts.pending()
    assert stored["attempts"] == 2


def test_unwritable_spool_returns_false_without_raising(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)

    def fail_mkstemp(*_args, **_kwargs):
        raise OSError("read-only spool")

    monkeypatch.setattr(stars_receipts.tempfile, "mkstemp", fail_mkstemp)

    assert stars_receipts.persist(_receipt()) is False
    assert stars_receipts.pending() == []


def _freeze_time(monkeypatch, now: float = 1_700_000_000.0):
    clock = {"now": now}

    class FakeTime:
        @staticmethod
        def time() -> float:
            return clock["now"]

    monkeypatch.setattr(stars_receipts, "time", FakeTime)
    return clock


async def test_deliver_due_limits_attempts_when_every_receipt_retries(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    clock = _freeze_time(monkeypatch)
    calls: list[str] = []

    async def unavailable(_reservation_id, _telegram_id, _stars_amount, charge_id):
        calls.append(charge_id)
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", unavailable)
    for index in range(25):
        stars_receipts.persist(_receipt(telegram_charge_id=f"charge-{index:02d}"))

    notifications: list[tuple[str, str]] = []

    async def notify(_bot, receipt, outcome):
        notifications.append((receipt["telegram_charge_id"], outcome["status"]))

    delivered = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert delivered == 0
    assert calls == [f"charge-{index:02d}" for index in range(20)]
    assert notifications == []
    stored = {item["telegram_charge_id"]: item for item in stars_receipts.pending()}
    assert len(stored) == 25
    retried = [item for item in stored.values() if item.get("attempts") == 1]
    untouched = [item for item in stored.values() if not item.get("attempts")]
    assert len(retried) == 20
    assert len(untouched) == 5
    assert all(item["next_attempt_at"] == clock["now"] + stars_receipts._retry_delay(1)
               for item in retried)
    assert all(item.get("next_attempt_at", 0) == 0 for item in untouched)

    calls.clear()
    delivered_again = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert delivered_again == 0
    assert calls == [f"charge-{index:02d}" for index in range(20, 25)]
    assert notifications == []
    stored = {item["telegram_charge_id"]: item for item in stars_receipts.pending()}
    assert len(stored) == 25
    assert all(item.get("attempts") == 1 for item in stored.values())
    assert all(item["next_attempt_at"] > clock["now"] for item in stored.values())


async def test_deliver_due_mixed_outcomes_keep_limit_and_notification_semantics(
    monkeypatch, tmp_path,
):
    _spool(monkeypatch, tmp_path)
    _freeze_time(monkeypatch)
    outcomes = (
        ["completed"] * 8
        + ["balance_refunded"] * 4
        + ["refunded"] * 3
        + ["support"] * 3
        + ["retry"] * 7
    )
    calls: list[str] = []

    async def backend(_reservation_id, _telegram_id, _stars_amount, charge_id):
        index = int(charge_id.rsplit("-", 1)[1])
        calls.append(charge_id)
        status = outcomes[index]
        if status == "completed":
            return {"status": "completed", "user": {"index": index}}
        if status == "balance_refunded":
            return {"status": "balance_refunded", "user": {"index": index}}
        if status == "refunded":
            raise ApiHttpError(409, "/api/payments/stars/settle", "gift_refunded_to_balance")
        if status == "support":
            raise ApiHttpError(409, "/api/payments/stars/settle", "stars_charge_conflict")
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", backend)
    for index in range(25):
        stars_receipts.persist(_receipt(telegram_charge_id=f"charge-{index:02d}"))

    notifications: list[tuple[str, str]] = []

    async def notify(_bot, receipt, outcome):
        notifications.append((receipt["telegram_charge_id"], outcome["status"]))

    delivered = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert len(calls) == 20
    assert delivered == 18
    assert len(notifications) == 18
    assert [charge for charge, _ in notifications] == [f"charge-{index:02d}" for index in range(18)]
    assert [status for _, status in notifications].count("completed") == 8
    assert [status for _, status in notifications].count("balance_refunded") == 4
    assert [status for _, status in notifications].count("refunded") == 3
    assert [status for _, status in notifications].count("support") == 3
    stored = {item["telegram_charge_id"]: item for item in stars_receipts.pending()}
    assert len(stored) == 10
    assert {key for key in stored} == {
        "charge-18", "charge-19",
        *{f"charge-{index:02d}" for index in range(20, 25)},
        "charge-15", "charge-16", "charge-17",
    }
    assert stored["charge-15"]["needs_support"] is True
    assert stored["charge-18"]["attempts"] == 1
    assert stored["charge-19"]["attempts"] == 1
    assert not stored["charge-20"].get("attempts")

    calls.clear()
    notifications.clear()
    delivered_again = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert len(calls) == 5
    assert delivered_again == 0
    assert notifications == []
    stored = {item["telegram_charge_id"]: item for item in stars_receipts.pending()}
    assert len(stored) == 10
    assert all(stored[f"charge-{index:02d}"]["attempts"] == 1 for index in range(18, 25))


async def test_deliver_due_skipped_receipts_do_not_consume_slots(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    clock = _freeze_time(monkeypatch)
    calls: list[str] = []

    async def unavailable(_reservation_id, _telegram_id, _stars_amount, charge_id):
        calls.append(charge_id)
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", unavailable)
    for index in range(3):
        stars_receipts.persist(_receipt(telegram_charge_id=f"aaa-support-{index}",
                                        needs_support=True))
        stars_receipts.persist(_receipt(telegram_charge_id=f"aab-future-{index}",
                                        next_attempt_at=clock["now"] + 1000))
    for index in range(25):
        stars_receipts.persist(_receipt(telegram_charge_id=f"zzz-due-{index:02d}"))

    async def notify(*_args):
        return None

    delivered = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert delivered == 0
    assert len(calls) == 20
    assert all(charge.startswith("zzz-due-") for charge in calls)
    stored = {item["telegram_charge_id"]: item for item in stars_receipts.pending()}
    assert len(stored) == 31
    assert all(stored[f"aaa-support-{index}"]["needs_support"] is True for index in range(3))
    assert all(stored[f"aab-future-{index}"]["next_attempt_at"] == clock["now"] + 1000
               for index in range(3))
    assert sum(1 for index in range(25)
               if stored[f"zzz-due-{index:02d}"].get("attempts") == 1) == 20
    assert sum(1 for index in range(25)
               if not stored[f"zzz-due-{index:02d}"].get("attempts")) == 5


async def test_attempt_preserves_in_flight_guard(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    receipt = _receipt(telegram_charge_id="charge-in-flight")
    stars_receipts.persist(receipt)
    key = stars_receipts.receipt_key(receipt)
    called = []

    async def forbidden(*_args):
        called.append(1)
        raise AssertionError("in-flight receipt must not call the backend")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", forbidden)
    stars_receipts._in_flight.add(key)
    try:
        outcome = await stars_receipts.attempt(receipt)
    finally:
        stars_receipts._in_flight.discard(key)

    assert outcome == {"status": "retry", "user": None, "detail": "in_flight"}
    assert called == []
    assert [item["telegram_charge_id"] for item in stars_receipts.pending()] == ["charge-in-flight"]


async def test_deliver_due_rechecks_spool_after_await_and_does_not_charge_slot(
    monkeypatch, tmp_path,
):
    _spool(monkeypatch, tmp_path)
    clock = _freeze_time(monkeypatch)
    calls: list[str] = []

    async def backend(_reservation_id, _telegram_id, _stars_amount, charge_id):
        calls.append(charge_id)
        if charge_id == "charge-00":
            data = stars_receipts._load()
            data["reservation:charge-05"]["next_attempt_at"] = clock["now"] + 1000
            data["reservation:charge-06"]["needs_support"] = True
            assert stars_receipts._save(data)
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", backend)
    for index in range(25):
        stars_receipts.persist(_receipt(telegram_charge_id=f"charge-{index:02d}"))

    async def notify(*_args):
        return None

    delivered = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert delivered == 0
    assert len(calls) == 20
    assert "charge-05" not in calls and "charge-06" not in calls
    assert calls[:5] == [f"charge-{index:02d}" for index in range(5)]
    stored = {item["telegram_charge_id"]: item for item in stars_receipts.pending()}
    assert len(stored) == 25
    assert stored["charge-05"]["next_attempt_at"] == clock["now"] + 1000
    assert not stored["charge-05"].get("attempts")
    assert stored["charge-06"]["needs_support"] is True
    assert not stored["charge-06"].get("attempts")
    assert sum(1 for item in stored.values() if item.get("attempts") == 1) == 20


async def test_stored_needs_support_and_backoff_do_not_call_backend(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    clock = _freeze_time(monkeypatch)
    calls: list[str] = []

    async def backend(_reservation_id, _telegram_id, _stars_amount, charge_id):
        calls.append(charge_id)
        raise AssertionError("stored skipped receipt must not call backend")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", backend)
    support = _receipt(telegram_charge_id="charge-support", needs_support=True)
    backoff = _receipt(
        telegram_charge_id="charge-backoff",
        next_attempt_at=clock["now"] + 1000,
    )
    stars_receipts.persist(support)
    stars_receipts.persist(backoff)

    support_outcome = await stars_receipts.attempt(support)
    backoff_outcome = await stars_receipts.attempt(backoff)

    assert support_outcome == {
        "status": "support", "user": None, "detail": "needs_support", "skipped": True,
    }
    assert backoff_outcome == {
        "status": "retry", "user": None, "detail": "backoff", "skipped": True,
    }
    assert calls == []
    assert {item["telegram_charge_id"] for item in stars_receipts.pending()} == {
        "charge-support", "charge-backoff",
    }


async def test_deliver_due_skips_receipt_removed_by_concurrent_handler(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    _freeze_time(monkeypatch)
    calls: list[str] = []

    async def backend(_reservation_id, _telegram_id, _stars_amount, charge_id):
        calls.append(charge_id)
        if charge_id == "charge-00":
            data = stars_receipts._load()
            data.pop("reservation:charge-01", None)
            assert stars_receipts._save(data)
            raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")
        return {"status": "completed", "user": {"charge": charge_id}}

    monkeypatch.setattr(stars_receipts.api, "settle_stars", backend)
    for index in range(3):
        stars_receipts.persist(_receipt(telegram_charge_id=f"charge-{index:02d}"))
    notifications: list[str] = []

    async def notify(_bot, receipt, outcome):
        notifications.append(receipt["telegram_charge_id"])

    delivered = await stars_receipts.deliver_due(bot=object(), notify=notify)

    assert delivered == 1
    assert calls == ["charge-00", "charge-02"]
    assert notifications == ["charge-02"]
    stored = {item["telegram_charge_id"] for item in stars_receipts.pending()}
    assert stored == {"charge-00"}


async def test_deliver_due_counts_in_flight_attempts_against_limit(monkeypatch, tmp_path):
    _spool(monkeypatch, tmp_path)
    _freeze_time(monkeypatch)
    calls: list[str] = []

    async def backend(_reservation_id, _telegram_id, _stars_amount, charge_id):
        calls.append(charge_id)
        raise ApiHttpError(503, "/api/payments/stars/settle", "stars_fulfillment_pending")

    monkeypatch.setattr(stars_receipts.api, "settle_stars", backend)
    for index in range(21):
        stars_receipts.persist(_receipt(telegram_charge_id=f"charge-{index:02d}"))
    first = _receipt(telegram_charge_id="charge-00")
    key = stars_receipts.receipt_key(first)
    stars_receipts._in_flight.add(key)
    try:
        delivered = await stars_receipts.deliver_due(bot=object(), notify=lambda *_: None)
    finally:
        stars_receipts._in_flight.discard(key)

    assert delivered == 0
    assert len(calls) == 19
    assert "charge-00" not in calls
    stored = {item["telegram_charge_id"]: item for item in stars_receipts.pending()}
    assert not stored["charge-00"].get("attempts")
    assert sum(1 for item in stored.values() if item.get("attempts") == 1) == 19


async def test_unreadable_spool_is_not_overwritten(monkeypatch, tmp_path):
    spool_dir = tmp_path / "spool-as-directory"
    spool_dir.mkdir()
    monkeypatch.setattr(stars_receipts, "SPOOL_PATH", spool_dir)

    def must_not_save(_data):
        raise AssertionError("an unreadable spool must never be overwritten")

    monkeypatch.setattr(stars_receipts, "_save", must_not_save)

    stars_receipts.persist(_receipt())
    stars_receipts.remove(_receipt())
    stars_receipts._update(_receipt(), attempts=1)

    assert stars_receipts.pending() == []
