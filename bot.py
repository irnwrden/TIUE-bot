import asyncio
import json
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    KeyboardButton,
    MenuButtonDefault,
    Message,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

TOKEN = os.environ["BOT_TOKEN"]                        # токен от @BotFather
WEBAPP_URL = os.environ["WEBAPP_URL"]                  # https://irnwrden.github.io/TIUE-bot/
TZ = ZoneInfo(os.environ.get("TZ_NAME", "Europe/Moscow"))  # ваш часовой пояс
LESSON_LEAD_MIN = 15                                   # за сколько минут напоминать о паре
DEADLINE_HOUR = 9                                      # во сколько напоминать о дедлайнах

DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
DB_FILE = "data.json"

bot = Bot(TOKEN)
dp = Dispatcher()


# ---------- Хранилище: data.json, ключ — id пользователя ----------
def load_db() -> dict:
    if os.path.exists(DB_FILE):
        with open(DB_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_db() -> None:
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False)


db = load_db()


def lessons_of(uid, weekday: int) -> list:
    sch = db.get(str(uid), {}).get("sch", {})
    return sorted(sch.get(str(weekday), []), key=lambda l: l[0])


def fmt_lesson(l: list) -> str:
    start, end, subject, room = l
    t = f"{start}–{end}" if end else start
    return f"{t}  {subject}" + (f" ({room})" if room else "")


def left_label(days: int) -> str:
    if days < 0:
        return f"просрочено на {-days} дн."
    if days == 0:
        return "сегодня"
    if days == 1:
        return "завтра"
    return f"через {days} дн."


# ---------- Команды ----------
@dp.message(CommandStart())
async def start(message: Message):
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Расписание", web_app=WebAppInfo(url=WEBAPP_URL))]],
        resize_keyboard=True,
    )
    await message.answer(
        "Откройте приложение кнопкой «Расписание», заполните пары и дедлайны "
        "и нажмите «Синхронизировать с ботом».\n\n"
        "Команды: /today, /week, /deadlines",
        reply_markup=kb,
    )


@dp.message(F.web_app_data)
async def on_sync(message: Message):
    try:
        data = json.loads(message.web_app_data.data)
        sch, dl = data.get("sch", {}), data.get("dl", [])
    except (ValueError, AttributeError):
        return await message.answer("Не удалось прочитать данные из приложения.")
    db[str(message.from_user.id)] = {"sch": sch, "dl": dl}
    save_db()
    lessons = sum(len(v) for v in sch.values())
    await message.answer(
        f"Синхронизировано. Пар: {lessons}, дедлайнов: {len(dl)}.\n"
        "Напоминания включены. Команды: /today, /week, /deadlines"
    )


@dp.message(Command("today"))
async def today(message: Message):
    wd = datetime.now(TZ).weekday()
    items = lessons_of(message.from_user.id, wd)
    if not items:
        return await message.answer(f"{DAYS[wd]}: пар нет (или расписание ещё не синхронизировано).")
    await message.answer(f"{DAYS[wd]}\n" + "\n".join(fmt_lesson(l) for l in items))


@dp.message(Command("week"))
async def week(message: Message):
    blocks = []
    for wd in range(7):
        items = lessons_of(message.from_user.id, wd)
        if items:
            blocks.append(f"{DAYS[wd]}\n" + "\n".join(fmt_lesson(l) for l in items))
    await message.answer("\n\n".join(blocks) or "Расписание пустое. Заполните его в приложении и синхронизируйте.")


@dp.message(Command("deadlines"))
async def deadlines(message: Message):
    today_ = datetime.now(TZ).date()
    dl = sorted(db.get(str(message.from_user.id), {}).get("dl", []), key=lambda d: d[2])
    if not dl:
        return await message.answer("Дедлайнов нет.")
    lines = []
    for title, subject, date_str in dl:
        days = (datetime.strptime(date_str, "%Y-%m-%d").date() - today_).days
        lines.append(f"{title}" + (f" ({subject})" if subject else "") + f" — {date_str}, {left_label(days)}")
    await message.answer("\n".join(lines))


# ---------- Напоминания ----------
sent: set = set()  # чтобы не слать одно и то же дважды (сбрасывается при перезапуске)


async def safe_send(uid: str, text: str):
    try:
        await bot.send_message(int(uid), text)
    except Exception:
        pass  # пользователь заблокировал бота или чат недоступен


async def reminders():
    while True:
        now = datetime.now(TZ)
        for uid, data in list(db.items()):
            # Пары: за LESSON_LEAD_MIN минут до начала
            for l in data.get("sch", {}).get(str(now.weekday()), []):
                try:
                    h, m = map(int, l[0].split(":"))
                except ValueError:
                    continue
                start_dt = now.replace(hour=h, minute=m, second=0, microsecond=0)
                delta = start_dt - now
                key = (uid, now.date(), l[0], l[2])
                if timedelta(0) < delta <= timedelta(minutes=LESSON_LEAD_MIN) and key not in sent:
                    sent.add(key)
                    mins = int(delta.total_seconds() // 60) + 1
                    await safe_send(uid, f"Через {mins} мин пара:\n{fmt_lesson(l)}")

            # Дедлайны: утром, если срок сегодня или завтра
            if now.hour == DEADLINE_HOUR and now.minute < 5:
                for title, subject, date_str in data.get("dl", []):
                    days = (datetime.strptime(date_str, "%Y-%m-%d").date() - now.date()).days
                    key = (uid, now.date(), "dl", title)
                    if days in (0, 1) and key not in sent:
                        sent.add(key)
                        await safe_send(uid, f"Дедлайн {left_label(days)}: {title}" + (f" ({subject})" if subject else ""))
        await asyncio.sleep(60)


async def main():
    # Запуск по кнопке меню не поддерживает sendData, поэтому оставляем только кнопку клавиатуры
    await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
    asyncio.create_task(reminders())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
