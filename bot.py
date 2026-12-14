import asyncio
import json
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path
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
TZ = ZoneInfo(os.environ.get("TZ_NAME", "Asia/Tashkent"))

DAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
DB_FILE = Path(os.environ.get("DATA_FILE", "data.json"))

bot = Bot(TOKEN)
dp = Dispatcher()


# ---------- Хранилище: data.json, ключ — id пользователя ----------
def load_db() -> dict:
    if os.path.exists(DB_FILE):
        try:
            with DB_FILE.open(encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Cannot read data file {DB_FILE}") from exc
        if not isinstance(data, dict):
            raise RuntimeError(f"Data file {DB_FILE} must contain a JSON object")
        return data
    return {}


def save_db() -> None:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=DB_FILE.parent,
            prefix=f"{DB_FILE.name}.",
            suffix=".tmp",
            delete=False,
        ) as f:
            temp_path = Path(f.name)
            json.dump(db, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, DB_FILE)
    finally:
        if temp_path and temp_path.exists():
            temp_path.unlink()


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


def normalize_webapp_payload(raw: str) -> tuple[dict, list]:
    if len(raw.encode("utf-8")) > 4096:
        raise ValueError("payload is too large")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise ValueError("unsupported payload")

    raw_schedule = payload.get("sch")
    raw_deadlines = payload.get("dl")
    if not isinstance(raw_schedule, dict) or not isinstance(raw_deadlines, list):
        raise ValueError("invalid schedule or deadlines")
    if len(raw_deadlines) > 100:
        raise ValueError("too many deadlines")

    schedule = {}
    for weekday, lessons in raw_schedule.items():
        if weekday not in {str(day) for day in range(7)} or not isinstance(lessons, list):
            raise ValueError("invalid weekday")
        if len(lessons) > 80:
            raise ValueError("too many lessons")
        normalized = []
        for lesson in lessons:
            if not isinstance(lesson, list) or len(lesson) != 4:
                raise ValueError("invalid lesson")
            start, end, subject, room = lesson
            if not all(isinstance(value, str) for value in lesson):
                raise ValueError("lesson fields must be text")
            if not re.fullmatch(r"\d{2}:\d{2}", start) or (
                end and not re.fullmatch(r"\d{2}:\d{2}", end)
            ):
                raise ValueError("invalid lesson time")
            datetime.strptime(start, "%H:%M")
            if end:
                datetime.strptime(end, "%H:%M")
                if end <= start:
                    raise ValueError("lesson ends before it starts")
            subject, room = subject.strip(), room.strip()
            if not subject or len(subject) > 60 or len(room) > 60:
                raise ValueError("invalid lesson text")
            normalized.append([start, end, subject, room])
        schedule[weekday] = normalized

    deadlines = []
    for item in raw_deadlines:
        if not isinstance(item, list) or len(item) != 3:
            raise ValueError("invalid deadline")
        title, subject, date_text = item
        if not all(isinstance(value, str) for value in item):
            raise ValueError("deadline fields must be text")
        title, subject = title.strip(), subject.strip()
        if not title or len(title) > 80 or len(subject) > 60:
            raise ValueError("invalid deadline text")
        date.fromisoformat(date_text)
        deadlines.append([title, subject, date_text])

    return schedule, deadlines


# ---------- Команды ----------
@dp.message(CommandStart())
async def start(message: Message):
    if message.chat.type != "private":
        return await message.answer("Откройте приложение в личном чате с ботом командой /start.")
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
    if message.chat.type != "private" or not message.from_user:
        return await message.answer("Синхронизировать Mini App можно только в личном чате с ботом.")
    try:
        sch, dl = normalize_webapp_payload(message.web_app_data.data)
    except (ValueError, AttributeError, TypeError):
        return await message.answer("Не удалось прочитать данные. Проверьте расписание и повторите синхронизацию.")
    uid = str(message.from_user.id)
    previous = db.get(uid)
    db[uid] = {"sch": sch, "dl": dl}
    try:
        save_db()
    except OSError:
        if previous is None:
            db.pop(uid, None)
        else:
            db[uid] = previous
        return await message.answer("Не удалось сохранить данные на хостинге. Попробуйте позже.")
    lessons = sum(len(v) for v in sch.values())
    await message.answer(
        f"Данные сохранены. Пар: {lessons}, дедлайнов: {len(dl)}.\n"
        "Команды: /today, /week, /deadlines"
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


async def main():
    # Запуск по кнопке меню не поддерживает sendData, поэтому оставляем только кнопку клавиатуры
    await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

