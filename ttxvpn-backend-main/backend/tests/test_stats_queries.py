from decimal import Decimal

import pytest
from sqlalchemy import event

from app.services.stats import get_user_stats


@pytest.mark.asyncio
async def test_user_stats_aggregate_in_one_query(db, make_user):
    await make_user(
        telegram_id=930000001,
        trial_used=True,
        subscription_status="active",
        balance=Decimal("12.25"),
    )
    await make_user(
        telegram_id=930000002,
        is_banned=True,
        balance=Decimal("-2.25"),
    )

    statements = []

    def record_select(_connection, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", record_select)
    try:
        stats = await get_user_stats(db)
    finally:
        event.remove(engine, "before_cursor_execute", record_select)

    assert len(statements) == 1
    assert stats == {
        "total": 2,
        "trial": 1,
        "active": 1,
        "banned": 1,
        "total_balance": Decimal("10.00"),
    }
