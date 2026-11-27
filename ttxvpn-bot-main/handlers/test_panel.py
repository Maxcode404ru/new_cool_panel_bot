from urllib.parse import urlsplit

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from config import settings

router = Router()


@router.message(Command("testpan"))
async def open_test_panel(message: Message, t: dict) -> None:
    cabinet = urlsplit(settings.web_app_url)
    preview = cabinet._replace(path="/testpan/", query="", fragment="").geturl()
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text=t["test_panel_button"], web_app=WebAppInfo(url=preview))
        ]]
    )
    await message.answer(t["test_panel_title"], reply_markup=keyboard)
