import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message, User

from src.bot.db.repository import DeadlineRepository
from src.bot.handlers.manage import (
    EditDeadlineStates,
    cb_delete_cancel,
    cb_delete_confirm,
    cb_done,
    cb_edit_clear,
    cb_edit_field,
    cmd_delete,
    cmd_done,
    cmd_edit,
    fsm_edit_value,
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


def test_cmd_done_and_callback_validation_and_notifications():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        try:
            d1 = await repo.create(100, "Лаба 7", datetime(2026, 12, 20, 23, 59))
            d2 = await repo.create(100, "Курсовая", datetime(2026, 12, 25, 23, 59))
            await repo.schedule_notifications_for_deadline(
                d1, now_utc=datetime(2026, 12, 10, 12, 0)
            )

            # Отсутствует ID
            msg_bad = _make_message(user_id=100)
            await cmd_done(msg_bad, CommandObject(prefix="/", command="done", args=None), repo=repo)
            assert "Укажите ID" in msg_bad.answer.call_args[0][0]

            # Чужая задача недоступна
            msg_foreign = _make_message(user_id=200)
            await cmd_done(
                msg_foreign,
                CommandObject(prefix="/", command="done", args=str(d1.id)),
                repo=repo,
            )
            assert "не найден" in msg_foreign.answer.call_args[0][0]

            # Успешное закрытие командой
            msg_ok = _make_message(user_id=100)
            await cmd_done(
                msg_ok,
                CommandObject(prefix="/", command="done", args=str(d1.id)),
                repo=repo,
            )
            assert "отмечен выполненным" in msg_ok.answer.call_args[0][0]

            updated = await repo.get_by_id(d1.id)
            assert updated is not None and updated.status == "completed"
            cursor = await repo._conn.execute(
                "SELECT status FROM notifications WHERE deadline_id = ?", (d1.id,)
            )
            statuses = {row["status"] for row in await cursor.fetchall()}
            assert statuses == {"cancelled"}

            # Повторный вызов
            msg_again = _make_message(user_id=100)
            await cmd_done(
                msg_again,
                CommandObject(prefix="/", command="done", args=str(d1.id)),
                repo=repo,
            )
            assert "уже отмечен выполненным" in msg_again.answer.call_args[0][0]

            # Закрытие через inline-кнопку
            cb = _make_callback(f"done:{d2.id}", user_id=100)
            await cb_done(cb, repo=repo)
            done2 = await repo.get_by_id(d2.id)
            assert done2 is not None and done2.status == "completed"
            assert "выполнен" in cb.message.edit_text.call_args[0][0]
        finally:
            await repo.close()

    asyncio.run(scenario())


def test_cmd_delete_confirmation_flow():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        try:
            d1 = await repo.create(100, "Удаляемая задача", datetime(2026, 12, 20, 23, 59))

            msg = _make_message(user_id=100)
            await cmd_delete(
                msg, CommandObject(prefix="/", command="delete", args=str(d1.id)), repo=repo
            )
            kb = msg.answer.call_args[1]["reply_markup"]
            callbacks = [b.callback_data for b in kb.inline_keyboard[0]]
            assert f"delete_yes:{d1.id}" in callbacks
            assert f"delete_no:{d1.id}" in callbacks

            # Отмена удаления сохраняет запись
            await cb_delete_cancel(_make_callback(f"delete_no:{d1.id}", 100))
            assert await repo.get_by_id(d1.id) is not None

            # Чужой пользователь не может удалить
            await cb_delete_confirm(_make_callback(f"delete_yes:{d1.id}", 200), repo=repo)
            assert await repo.get_by_id(d1.id) is not None

            # Владелец подтверждает удаление
            yes_cb = _make_callback(f"delete_yes:{d1.id}", 100)
            await cb_delete_confirm(yes_cb, repo=repo)
            assert await repo.get_by_id(d1.id) is None
            assert "удалён" in yes_cb.message.edit_text.call_args[0][0]
        finally:
            await repo.close()

    asyncio.run(scenario())


def test_cmd_edit_fsm_updates_fields_and_reschedules():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        state = _make_state(100)
        now = datetime(2026, 12, 10, 12, 0)
        try:
            d1 = await repo.create(
                100, "Старое название", datetime(2026, 12, 20, 23, 59), hours=4.0, weight=10.0
            )
            msg = _make_message(user_id=100)
            await cmd_edit(
                msg,
                CommandObject(prefix="/", command="edit", args=str(d1.id)),
                repo=repo,
                state=state,
            )
            assert "Выберите поле" in msg.answer.call_args[0][0]

            # Редактирование названия
            await cb_edit_field(_make_callback(f"edit_field:{d1.id}:title", 100), state, repo=repo)
            assert await state.get_state() == EditDeadlineStates.waiting_value.state
            await fsm_edit_value(_make_message("Новое название", 100), state, repo=repo, now=now)
            assert await state.get_state() is None
            updated = await repo.get_by_id(d1.id)
            assert updated is not None and updated.title == "Новое название"

            # Ошибка валидации часов оставляет в состоянии, затем очистка
            await cb_edit_field(_make_callback(f"edit_field:{d1.id}:hours", 100), state, repo=repo)
            bad_hours_msg = _make_message("999", 100)
            await fsm_edit_value(bad_hours_msg, state, repo=repo, now=now)
            assert await state.get_state() == EditDeadlineStates.waiting_value.state
            await cb_edit_clear(_make_callback("edit_clear", 100), state, repo=repo)
            cleared = await repo.get_by_id(d1.id)
            assert cleared is not None and cleared.hours is None

            # Изменение даты с перерасчётом уведомлений
            await cb_edit_field(_make_callback(f"edit_field:{d1.id}:due_date", 100), state, repo=repo)
            new_date = (now + timedelta(days=15)).strftime("%d.%m.%Y 20:00")
            await fsm_edit_value(_make_message(new_date, 100), state, repo=repo, now=now)
            cursor = await repo._conn.execute(
                "SELECT offset_days FROM notifications WHERE deadline_id = ? AND status = 'pending'",
                (d1.id,),
            )
            offsets = {row["offset_days"] for row in await cursor.fetchall()}
            assert offsets == {1, 3, 7}
        finally:
            await repo.close()

    asyncio.run(scenario())
