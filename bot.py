import asyncio
import os

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)

TOKEN = os.environ["BOT_TOKEN"]       # токен от @BotFather
WEBAPP_URL = os.environ["WEBAPP_URL"]  # HTTPS-адрес, где лежит index.html

bot = Bot(TOKEN)
dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Открыть расписание", web_app=WebAppInfo(url=WEBAPP_URL))
    ]])
    await message.answer("Расписание занятий и дедлайны в одном приложении.", reply_markup=kb)


async def main():
    # Кнопка «Расписание» рядом с полем ввода во всех чатах с ботом
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="Расписание", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
