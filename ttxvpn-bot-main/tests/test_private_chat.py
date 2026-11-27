from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.enums import ChatType
from aiogram.types import Chat, Message, User

from middlewares.private_chat import PrivateChatMiddleware
from middlewares.spam_guard import SpamGuardMiddleware
from middlewares.throttling import ThrottlingMiddleware


def _chat(chat_id: int, chat_type: ChatType):
    return SimpleNamespace(id=chat_id, type=chat_type)


def _user(user_id: int):
    return SimpleNamespace(id=user_id)


async def test_private_message_reaches_handler():
    middleware = PrivateChatMiddleware()
    event = SimpleNamespace(chat=_chat(7, ChatType.PRIVATE), from_user=_user(7))
    handler = AsyncMock(return_value="handled")

    result = await middleware(handler, event, {})

    assert result == "handled"
    handler.assert_awaited_once_with(event, {})


async def test_group_message_does_not_reach_handler():
    middleware = PrivateChatMiddleware()
    event = SimpleNamespace(chat=_chat(-100, ChatType.SUPERGROUP), from_user=_user(7))
    handler = AsyncMock()

    result = await middleware(handler, event, {})

    assert result is None
    handler.assert_not_awaited()


async def test_group_callback_is_answered_without_running_handler():
    middleware = PrivateChatMiddleware()
    message = SimpleNamespace(chat=_chat(-100, ChatType.GROUP))
    event = SimpleNamespace(message=message, from_user=_user(7), answer=AsyncMock())
    handler = AsyncMock()

    result = await middleware(handler, event, {})

    assert result is None
    event.answer.assert_awaited_once_with()
    handler.assert_not_awaited()


async def test_successful_payment_receipt_reaches_settlement_handler_in_group():
    middleware = PrivateChatMiddleware()
    event = SimpleNamespace(
        chat=_chat(-100, ChatType.SUPERGROUP),
        from_user=_user(7),
        successful_payment=object(),
    )
    handler = AsyncMock(return_value="settled")

    result = await middleware(handler, event, {})

    assert result == "settled"
    handler.assert_awaited_once_with(event, {})


async def test_successful_payment_bypasses_captcha_and_message_throttle():
    event = Message.model_construct(
        chat=Chat.model_construct(id=-100, type=ChatType.SUPERGROUP),
        from_user=User.model_construct(id=7),
        successful_payment=object(),
    )

    for middleware in (SpamGuardMiddleware(), ThrottlingMiddleware()):
        handler = AsyncMock(return_value="settled")
        result = await middleware(handler, event, {})

        assert result == "settled"
        handler.assert_awaited_once_with(event, {})


async def test_private_callback_must_match_private_chat_owner():
    middleware = PrivateChatMiddleware()
    message = SimpleNamespace(chat=_chat(9, ChatType.PRIVATE))
    event = SimpleNamespace(message=message, from_user=_user(7), answer=AsyncMock())
    handler = AsyncMock()

    result = await middleware(handler, event, {})

    assert result is None
    event.answer.assert_awaited_once_with()
    handler.assert_not_awaited()
