import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message, User

from src.bot.db.repository import DeadlineRepository
from src.bot.handlers.add import (
    AddDeadlineStates,
    cb_add_cancel,
    cmd_add,
    fsm_add_confirm_save,
    fsm_add_date_preset,
    fsm_add_date_text,
    fsm_add_hours_skip,
    fsm_add_time_default,
    fsm_add_title,
    fsm_add_weight_text,
)


def _make_state(user_id: int = 100) -> FSMContext:
    storage = MemoryStorage()
    key = StorageKey(bot_id=1, chat_id=user_id, user_id=user_id)
    return FSMContext(storage=storage, key=key)


def _make_message(text: str | None = None, user_id: int = 100) -> MagicMock:
    msg = MagicMock(spec=Message)
    msg.from_user = User(id=user_id, is_bot=False, first_name="Андрей", username="kq06")
    msg.text = text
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


def test_fsm_add_full_dialog_with_quick_date_and_save():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        state = _make_state(100)
        now = datetime(2026, 12, 10, 12, 0)
        try:
            start_msg = _make_message(user_id=100)
            await cmd_add(
                start_msg,
                CommandObject(prefix="/", command="add", args=None),
                repo=repo,
                state=state,
            )
            assert await state.get_state() == AddDeadlineStates.waiting_title.state

            # Пустое название отклоняется
            await fsm_add_title(_make_message("   ", 100), state)
            assert await state.get_state() == AddDeadlineStates.waiting_title.state

            # Валидное название -> ожидание даты
            await fsm_add_title(_make_message("Курсовая по ИИ", 100), state)
            assert await state.get_state() == AddDeadlineStates.waiting_date.state

            # Быстрая кнопка «Завтра»
            await fsm_add_date_preset(_make_callback("add_date:tomorrow", 100), state, now=now)
            assert await state.get_state() == AddDeadlineStates.waiting_time.state

            # Пропуск времени -> 23:59
            await fsm_add_time_default(_make_callback("add_time:default", 100), state, now=now)
            assert await state.get_state() == AddDeadlineStates.waiting_hours.state

            # Пропуск часов
            await fsm_add_hours_skip(_make_callback("add_hours:skip", 100), state)
            assert await state.get_state() == AddDeadlineStates.waiting_weight.state

            # Ввод веса -> подтверждение
            await fsm_add_weight_text(_make_message("25", 100), state)
            assert await state.get_state() == AddDeadlineStates.confirm.state

            # Сохранение
            save_cb = _make_callback("add_confirm:save", 100)
            await fsm_add_confirm_save(save_cb, state, repo=repo)
            assert await state.get_state() is None

            items = await repo.list_by_user(100)
            assert len(items) == 1
            assert items[0].title == "Курсовая по ИИ"
            assert items[0].due_date == datetime(2026, 12, 11, 23, 59)
            assert items[0].hours is None
            assert items[0].weight == 25.0
        finally:
            await repo.close()

    asyncio.run(scenario())


def test_fsm_add_manual_datetime_skips_time_and_cancel_clears_state():
    async def scenario():
        state = _make_state(200)
        now = datetime(2026, 12, 10, 12, 0)
        future_str = (now + timedelta(days=5)).strftime("%d.%m.%Y 18:30")

        await state.set_state(AddDeadlineStates.waiting_date)
        await state.update_data(title="Лаба 7")
        await fsm_add_date_text(_make_message(future_str, 200), state, now=now)
        assert await state.get_state() == AddDeadlineStates.waiting_hours.state

        await cb_add_cancel(_make_callback("add_cancel", 200), state)
        assert await state.get_state() is None
        assert await state.get_data() == {}

    asyncio.run(scenario())
