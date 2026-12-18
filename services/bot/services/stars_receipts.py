"""Durable delivery of already-charged Telegram Stars receipts.

The bot owns no business database, but a Stars charge is money already taken
from the user. Before the backend is called, the receipt (reservation or
legacy payload plus the Telegram charge id) is written to a small file-backed
spool; the backend call is then retried from that spool until it gives a
definitive answer. The spool lives on the `/app/state` named volume, so it survives a bot process
restart, a container recreation and a backend outage. The backend also records
every receipt it observes, which keeps a charged payment reconcilable even if
the spool is lost.

Only payment identifiers needed for settlement are stored; nothing is logged
with a charge id or a Telegram id.
"""

import asyncio
import itertools
import json
import logging
import os
import tempfile
import time
from pathlib import Path

from services import api

logger = logging.getLogger(__name__)

SPOOL_PATH = Path("state/stars_receipts.json")
RETRY_INTERVAL_SECONDS = 30.0
MAX_BACKOFF_SECONDS = 15 * 60.0
MAX_RECEIPTS_PER_PASS = 20

_in_flight: set[str] = set()
_quarantine_sequence = itertools.count()

# One bot process per token owns this spool (see AGENT.md). Within that
# process every spool operation is synchronous, so a read-modify-write cannot
# interleave with another coroutine. Concurrent access from several processes
# is not supported: `_save` would lose the other writer's receipts.


def receipt_key(receipt: dict) -> str:
    return f"{receipt.get('kind')}:{receipt.get('telegram_charge_id')}"


def _quarantine_name() -> str:
    return (
        f"{SPOOL_PATH.name}.corrupt-{int(time.time())}-{os.getpid()}-"
        f"{next(_quarantine_sequence)}"
    )


def _fsync_spool_directory() -> None:
    descriptor = os.open(SPOOL_PATH.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _set_aside() -> bool:
    """Move a corrupt spool out of the way; False keeps the spool read-only.

    The quarantine name is only a hint: the file is hard-linked to it, which
    atomically refuses an existing name (EEXIST), and the original name is
    unlinked afterwards. No previously saved quarantine is ever overwritten,
    the bytes and mode are the original inode's, and a failure leaves the
    original spool readable instead of reporting a false success.
    """
    for _ in range(100):
        backup = SPOOL_PATH.with_name(_quarantine_name())
        try:
            os.link(SPOOL_PATH, backup)
        except FileExistsError:
            continue
        except OSError as exc:
            logger.error(
                "Stars receipt spool was invalid and could not be set aside (%s)",
                type(exc).__name__,
            )
            return False
        try:
            _fsync_spool_directory()
            os.unlink(SPOOL_PATH)
            _fsync_spool_directory()
        except OSError as exc:
            # No bytes are lost: the original and/or the quarantine link
            # still resolve to the preserved inode.
            logger.error(
                "Stars receipt spool quarantine is incomplete (%s)",
                type(exc).__name__,
            )
            return False
        logger.error("Stars receipt spool was invalid and has been set aside")
        return True
    logger.error("Stars receipt spool was invalid and no free quarantine name exists")
    return False


def _load() -> dict | None:
    """Current spool, `{}` when absent, or None when it cannot be read.

    None means "do not write": overwriting an unreadable file with a partial
    dict would silently drop charged receipts.
    """
    try:
        raw = SPOOL_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        logger.error("Stars receipt spool could not be read (%s)", type(exc).__name__)
        return None
    except ValueError:
        # Invalid UTF-8 or invalid JSON: keep the original bytes for support.
        return {} if _set_aside() else None
    if not isinstance(data, dict):
        return {} if _set_aside() else None
    return data


def _save(data: dict) -> bool:
    temporary = None
    try:
        SPOOL_PATH.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            dir=SPOOL_PATH.parent, prefix=".stars-receipts-"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            try:
                os.close(descriptor)
            except OSError:
                pass
            raise
        os.replace(temporary, SPOOL_PATH)
        directory = os.open(SPOOL_PATH.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return True
    except OSError as exc:
        logger.error("Stars receipt spool could not be written (%s)", type(exc).__name__)
        return False
    finally:
        if temporary is not None and os.path.exists(temporary):
            try:
                os.unlink(temporary)
            except OSError:
                pass


def persist(receipt: dict) -> bool:
    data = _load()
    if data is None:
        return False
    key = receipt_key(receipt)
    existing = data.get(key)
    if existing is not None:
        # A repeated successful_payment delivery keeps the original retry
        # schedule but refreshes nothing secret.
        return True
    data[key] = receipt
    return _save(data)


def remove(receipt: dict) -> bool:
    data = _load()
    if data is None:
        return False
    if data.pop(receipt_key(receipt), None) is None:
        return True
    return _save(data)


def pending() -> list[dict]:
    data = _load()
    if data is None:
        return []
    return [receipt for receipt in data.values() if isinstance(receipt, dict)]


def _update(receipt: dict, **fields) -> bool:
    data = _load()
    if data is None:
        return False
    current = data.get(receipt_key(receipt))
    if current is None:
        return False
    current.update(fields)
    data[receipt_key(receipt)] = current
    return _save(data)


def _retry_delay(attempts: int) -> float:
    return min(RETRY_INTERVAL_SECONDS * (2 ** min(attempts, 5)), MAX_BACKOFF_SECONDS)


_REFUND_DETAILS = frozenset({
    "gift_refunded_to_balance",
    "payment_refunded_to_balance",
})
_RETRY_DETAILS = frozenset({
    "account_changed_retry",
    "stars_fulfillment_pending",
})
_SUPPORT_DETAILS = frozenset({
    "stars_reservation_not_approved",
    "stars_charge_conflict",
    "stars_reservation_mismatch",
    "stars_reservation_not_found",
    "stars_rate_reconciliation_required",
    "invalid_stars_receipt",
    "stars_request_conflict",
})


def _classify_failure(exc: BaseException) -> str:
    if isinstance(exc, api.ApiRateLimitError):
        return "retry"
    if isinstance(exc, api.ApiCooldownError):
        return "retry"
    if isinstance(exc, api.ApiHttpError):
        if exc.detail in _REFUND_DETAILS:
            return "refunded"
        if exc.detail in _RETRY_DETAILS:
            return "retry"
        if exc.detail in _SUPPORT_DETAILS:
            return "support"
        if exc.status >= 500:
            return "retry"
        return "support"
    if api.is_backend_unavailable(exc):
        return "retry"
    return "support"


async def _call_backend(receipt: dict) -> dict:
    kind = receipt.get("kind")
    if kind == "reservation":
        response = await api.settle_stars(
            receipt["reservation_id"],
            receipt["telegram_id"],
            receipt["stars_amount"],
            receipt["telegram_charge_id"],
        )
        return {
            "status": response.get("status"),
            "user": response.get("user"),
        }
    if kind == "legacy_topup":
        user = await api.activate_balance_stars(
            telegram_id=receipt["telegram_id"],
            telegram_charge_id=receipt["telegram_charge_id"],
            stars_amount=receipt["stars_amount"],
        )
        return {"status": "completed", "user": user}
    if kind == "legacy_subscription":
        user = await api.activate_subscription_stars(
            telegram_id=receipt["telegram_id"],
            plan_id=receipt["plan_id"],
            telegram_charge_id=receipt["telegram_charge_id"],
            stars_amount=receipt["stars_amount"],
            period_id=receipt.get("period_id"),
            quoted_plan_price_rub=receipt.get("quoted_plan_price_rub"),
            promo_code=receipt.get("promo_code"),
            is_gift=bool(receipt.get("is_gift")),
            device_addon_quantity=receipt.get("device_addon_quantity", 0),
            quoted_total_rub=receipt.get("quoted_total_rub"),
        )
        return {"status": "completed", "user": user}
    raise ValueError("unsupported Stars receipt kind")


async def attempt(receipt: dict) -> dict:
    """Deliver one receipt once and persist the result.

    Returns `{"status", "user", "detail"}` where status is `completed`,
    `balance_refunded` or `refunded` (definitive), `retry` (kept for the next
    pass) or `support` (kept for manual review, never retried automatically).
    Already stored backoff/`needs_support` entries return `skipped=True`
    without a backend call.
    """
    key = receipt_key(receipt)
    if key in _in_flight:
        return {"status": "retry", "user": None, "detail": "in_flight"}
    _in_flight.add(key)
    try:
        stored = (_load() or {}).get(key) or {}
        if stored.get("needs_support"):
            # needs_support is terminal until manual support review; a
            # repeated delivery must not call the backend again.
            return {
                "status": "support", "user": None,
                "detail": "needs_support", "skipped": True,
            }
        if stored and float(stored.get("next_attempt_at") or 0) > time.time():
            # A repeated successful_payment delivery must not bypass the
            # backoff persisted by an earlier failed attempt.
            return {
                "status": "retry", "user": None,
                "detail": "backoff", "skipped": True,
            }
        try:
            result = await _call_backend(receipt)
        except Exception as exc:
            status = _classify_failure(exc)
            detail = exc.detail if isinstance(exc, api.ApiHttpError) else type(exc).__name__
            if status == "retry":
                attempts = int(stored.get("attempts") or 0) + 1
                _update(
                    receipt,
                    attempts=attempts,
                    next_attempt_at=time.time() + _retry_delay(attempts),
                )
            elif status == "support":
                _update(receipt, needs_support=True)
                logger.error(
                    "Stars receipt needs support: kind=%s detail=%s",
                    receipt.get("kind"),
                    detail,
                )
            else:
                remove(receipt)
            return {"status": status, "user": None, "detail": detail}

        status = result.get("status")
        if status not in {"completed", "balance_refunded"}:
            _update(receipt, needs_support=True)
            logger.error("Stars receipt returned an unexpected status")
            return {"status": "support", "user": None, "detail": "unexpected_status"}
        remove(receipt)
        return {"status": status, "user": result.get("user"), "detail": None}
    finally:
        _in_flight.discard(key)


async def deliver_due(bot, notify) -> int:
    """One bounded retry pass; returns the number of receipts delivered."""
    now = time.time()
    delivered = 0
    attempted = 0
    for receipt in pending():
        if attempted >= MAX_RECEIPTS_PER_PASS:
            break
        if receipt.get("needs_support"):
            continue
        if float(receipt.get("next_attempt_at") or 0) > now:
            continue
        fresh_data = _load()
        if fresh_data is not None:
            fresh = fresh_data.get(receipt_key(receipt))
            if not isinstance(fresh, dict):
                # Another coroutine already settled/removed this receipt.
                continue
            if fresh.get("needs_support"):
                continue
            if float(fresh.get("next_attempt_at") or 0) > time.time():
                continue
        attempted += 1
        outcome = await attempt(receipt)
        if outcome.get("skipped"):
            attempted -= 1
            continue
        if outcome["status"] in {"completed", "balance_refunded", "refunded", "support"}:
            delivered += 1
            try:
                await notify(bot, receipt, outcome)
            except Exception as exc:
                logger.warning(
                    "Stars receipt notification failed (%s)", type(exc).__name__
                )
    return delivered


async def retry_loop(bot, notify) -> None:
    """Replay undelivered receipts until the backend answers definitively."""
    while True:
        try:
            await deliver_due(bot, notify)
        except Exception as exc:
            logger.warning("Stars receipt retry pass failed (%s)", type(exc).__name__)
        await asyncio.sleep(RETRY_INTERVAL_SECONDS)
