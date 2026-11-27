from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from keyboards.inline import support_keyboard
from keyboards.reply import BTN_SUPPORT
from utils.emoji import e

router = Router()


@router.message(F.text.in_(BTN_SUPPORT))
async def kb_support(message: Message, state: FSMContext, t: dict) -> None:
    await state.clear()
    await message.answer(
        t["support_header"].format(e_support=e("info")),
        parse_mode="HTML",
        reply_markup=support_keyboard(t),
    )
