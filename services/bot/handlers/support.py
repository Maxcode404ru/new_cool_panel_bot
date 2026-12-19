from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from keyboards.inline import support_keyboard
from keyboards.reply import BTN_SUPPORT
from services import api
from utils.emoji import e

router = Router()


def support_text(t: dict, contact_url: str | None) -> str:
    text = t["support_header"].format(e_support=e("info"))
    if contact_url:
        text = f"{text}\n\n{t['support_direct_hint']}"
    return text


@router.message(F.text.in_(BTN_SUPPORT))
async def kb_support(message: Message, state: FSMContext, t: dict) -> None:
    await state.clear()
    contact_url = api.get_cached_support_url() or "https://t.me/PrismaVPN_support_bot"
    await message.answer(
        support_text(t, contact_url),
        parse_mode="HTML",
        reply_markup=support_keyboard(t, contact_url),
    )
