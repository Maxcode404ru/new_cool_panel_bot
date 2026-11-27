from datetime import datetime, timezone

from sqlalchemy import text

from app.models import MigrationItem
from app.services.bedolaga_migration import runner
from tests.test_bedolaga_runner import _make_session


async def test_failed_item_with_aborted_transaction_and_long_error_does_not_stop_the_pass(db, monkeypatch):
    session = await _make_session(db)
    broken = MigrationItem(session_id=session.id, source_user_id=1, status="pending", snapshot={})
    healthy = MigrationItem(session_id=session.id, source_user_id=2, status="pending", snapshot={})
    db.add_all([broken, healthy])
    await db.commit()

    async def _execute_item(db_, session_, item):
        if item.source_user_id == 1:
            try:
                await db_.execute(text("SELECT 1 / 0"))
            except Exception:
                raise RuntimeError("panel said: " + "x" * 2000)
        item.status = "successful"
        item.completed_at = datetime.now(timezone.utc)
        await db_.commit()

    monkeypatch.setattr(runner, "execute_item", _execute_item)

    await runner.run_users_pass(db, session)

    await db.refresh(broken)
    await db.refresh(healthy)
    await db.refresh(session)
    assert broken.status == "failed"
    assert broken.error_code.startswith("unhandled_error:panel said: x")
    assert len(broken.error_code) == 500
    assert healthy.status == "successful"
    assert (session.failed, session.successful) == (1, 1)
