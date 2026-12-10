import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Location, Message, User

from src.bot.db.repository import DeadlineRepository
from src.bot.handlers.timezone import (
    TimezoneStates,
    cb_tz_hour,
    cb_tz_set,
    cmd_timezone,
    fsm_tz_location,
    parse_timezone_input,
    timezone_from_coordinates,
)


def _make_state(user_id: int = 100) -> FSMContext:
    storage = MemoryStorage()
    key = StorageKey(bot_id=1, chat_id=user_id, user_id=user_id)
    return FSMContext(storage=storage, key=key)


def _make_message(
    text: str | None = None, user_id: int = 100, location: Location | None = None
) -> MagicMock:
    msg = MagicMock(spec=Message)
    msg.from_user = User(id=user_id, is_bot=False, first_name="Андрей", username="kq06")
    msg.text = text
    msg.location = location
    msg.answer = AsyncMock()
    msg.edit_text = AsyncMock()
    return msg


def _make_callback(data: str, user_id: int = 100) -> MagicMock:
    cb = MagicMock(spec=CallbackQuery)
    cb.from_user = User(id=user_id, is_bot=False, first_name="Андрей", username="kq06")
    cb.data = data
    cb.message = _make_message(user_id=user_id)
    cb.answer = AsyncMock()
    return cb


def test_parse_timezone_input_and_coordinates():
    assert parse_timezone_input("Europe/Minsk") == "Europe/Minsk"
    assert parse_timezone_input("+5") == "Asia/Yekaterinburg"
    assert parse_timezone_input("UTC+3") == "Europe/Moscow"
    assert parse_timezone_input("UTC-4") == "Etc/GMT+4"
    assert timezone_from_coordinates(60.6) == "Europe/Samara"
    assert timezone_from_coordinates(75.0) == "Asia/Yekaterinburg"


def test_timezone_command_callbacks_and_recalculation():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        state = _make_state(100)
        try:
            d = await repo.create(100, "Экзамен", datetime(2026, 12, 25, 23, 59))
            await repo.schedule_notifications_for_deadline(
                d, now_utc=datetime(2026, 12, 10, 0, 0)
            )

            # Начальное planned_at для T-1 в Europe/Moscow (UTC+3), 09:00 -> 06:00 UTC
            cursor = await repo._conn.execute(
                "SELECT planned_at FROM notifications WHERE deadline_id = ? AND offset_days = 1",
                (d.id,),
            )
            assert (await cursor.fetchone())["planned_at"] == "2026-12-24 06:00:00"

            # Открываем /timezone без аргументов -> клавиатура и состояние
            msg = _make_message(user_id=100)
            await cmd_timezone(
                msg,
                CommandObject(prefix="/", command="timezone", args=None),
                repo=repo,
                state=state,
            )
            assert await state.get_state() == TimezoneStates.waiting_timezone.state

            # Меняем пояс на Asia/Yekaterinburg (UTC+5) -> 09:00 местного = 04:00 UTC
            await cb_tz_set(_make_callback("tz_set:Asia/Yekaterinburg", 100), state, repo=repo)
            assert await state.get_state() is None
            cursor = await repo._conn.execute(
                "SELECT planned_at FROM notifications WHERE deadline_id = ? AND offset_days = 1",
                (d.id,),
            )
            assert (await cursor.fetchone())["planned_at"] == "2026-12-24 04:00:00"

            # Меняем час напоминаний на 12:00 местного -> 07:00 UTC
            await cb_tz_hour(_make_callback("tz_hour:12", 100), state, repo=repo)
            cursor = await repo._conn.execute(
                "SELECT planned_at FROM notifications WHERE deadline_id = ? AND offset_days = 1",
                (d.id,),
            )
            assert (await cursor.fetchone())["planned_at"] == "2026-12-24 07:00:00"

            # Геолокация (Москва ~37.6° в.д. -> UTC+3)
            await state.set_state(TimezoneStates.waiting_timezone)
            loc_msg = _make_message(
                user_id=100, location=Location(latitude=55.75, longitude=37.62)
            )
            await fsm_tz_location(loc_msg, state, repo=repo)
            profile = await repo.get_user(100)
            assert profile is not None and profile.timezone == "Europe/Moscow"
        finally:
            await repo.close()

    asyncio.run(scenario())
