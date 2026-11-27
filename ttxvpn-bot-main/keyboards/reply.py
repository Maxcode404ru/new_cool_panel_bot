from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

from utils.emoji import e_icon

# Each button is a set of its label across all supported locales, so message
# handlers can match on F.text.in_(...) regardless of the user's language.
BTN_PROFILE = {"Профиль", "Profile"}
BTN_SETTINGS = {"Настройки", "Settings"}
BTN_INFO = {"Информация", "Info"}
BTN_REFERRAL = {"Рефералы", "Referrals"}
BTN_SUPPORT = {"Поддержка", "Support"}

ALL_BUTTONS = BTN_PROFILE | BTN_SETTINGS | BTN_INFO | BTN_REFERRAL | BTN_SUPPORT


def main_reply_keyboard(t: dict) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=t["btn_profile"], icon_custom_emoji_id=e_icon("user")),
                KeyboardButton(text=t["btn_settings"], icon_custom_emoji_id=e_icon("settings")),
            ],
            [
                KeyboardButton(text=t["btn_info"], icon_custom_emoji_id=e_icon("info")),
                KeyboardButton(text=t["btn_referral"], icon_custom_emoji_id=e_icon("referral")),
            ],
            [
                KeyboardButton(text=t["btn_support"], icon_custom_emoji_id=e_icon("info")),
            ],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )
