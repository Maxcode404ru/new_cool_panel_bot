from app.services import telegram_login_code


async def test_telegram_login_rate_limit_is_shared_by_database(db):
    limit = telegram_login_code._rate_limit_max_requests()

    allowed = [
        await telegram_login_code.check_rate_limit(db, "198.51.100.10")
        for _ in range(limit)
    ]
    beyond = await telegram_login_code.check_rate_limit(db, "198.51.100.10")
    other_address = await telegram_login_code.check_rate_limit(db, "198.51.100.11")

    assert allowed == [True] * limit
    assert beyond is False
    assert other_address is True, "the window must be per address, not global"
