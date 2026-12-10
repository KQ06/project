import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage
from aiogram.types import CallbackQuery, Message, User

from src.bot.db.repository import DeadlineRepository
from src.bot.handlers.list import format_remaining
from src.bot.handlers.manage import cb_snooze
from src.bot.handlers.timezone import cmd_timezone, fsm_tz_text, parse_timezone_input
from src.bot.parsing import ParseError, parse_time_str
from src.bot.services.reminders import ReminderService


def test_parse_time_str_valid_and_invalid():
    assert parse_time_str("09:30") == (9, 30)
    with pytest.raises(ParseError):
        parse_time_str("25:99")


def test_format_remaining_variants():
    now = datetime(2026, 12, 10, 12, 0)
    assert format_remaining(now + timedelta(minutes=15), now) == "осталось 15 мин"
    assert format_remaining(now - timedelta(hours=3), now) == "просрочен на 3 ч"
    assert format_remaining(now - timedelta(days=2), now) == "просрочен на 2 дн."
    assert format_remaining(now, now) == "срок истёк"


def test_reminder_retry_on_network_error_and_snooze():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        bot = MagicMock(spec=Bot)
        bot.send_message = AsyncMock(
            side_effect=[
                TelegramNetworkError(
                    method=SendMessage(chat_id=1, text="x"), message="timeout"
                ),
                None,
            ]
        )
        service = ReminderService(
            bot=bot, repo=repo, max_attempts=2, retry_base_delay=0.001
        )
        try:
            d = await repo.create(1, "Лаба", datetime(2026, 12, 12, 23, 59))
            await repo.schedule_notifications_for_deadline(
                d, now_utc=datetime(2026, 12, 10, 5, 0)
            )
            sent = await service.send_due_reminders(now_utc=datetime(2026, 12, 11, 6, 5))
            assert sent == 1
            assert bot.send_message.await_count == 2

            cursor = await repo._conn.execute(
                "SELECT id FROM notifications WHERE deadline_id = ?", (d.id,)
            )
            notif_id = (await cursor.fetchone())["id"]

            cb = MagicMock(spec=CallbackQuery)
            cb.from_user = User(id=1, is_bot=False, first_name="Андрей")
            cb.data = f"snooze:{notif_id}"
            cb.message = MagicMock(spec=Message)
            cb.message.edit_reply_markup = AsyncMock()
            cb.answer = AsyncMock()

            snooze_now = datetime(2026, 12, 11, 7, 0)
            await cb_snooze(cb, repo=repo, now_utc=snooze_now)
            cursor = await repo._conn.execute(
                "SELECT status, planned_at FROM notifications WHERE id = ?", (notif_id,)
            )
            row = await cursor.fetchone()
            assert row["status"] == "pending"
            assert row["planned_at"] == "2026-12-11 10:00:00"
        finally:
            await repo.close()

    asyncio.run(scenario())


def test_timezone_direct_command_and_invalid_input():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        storage = MemoryStorage()
        state = FSMContext(
            storage=storage, key=StorageKey(bot_id=1, chat_id=10, user_id=10)
        )
        try:
            with pytest.raises(ValueError):
                parse_timezone_input("Mars/Olympus")
            with pytest.raises(ValueError):
                parse_timezone_input("+20")

            msg = MagicMock(spec=Message)
            msg.from_user = User(id=10, is_bot=False, first_name="Андрей")
            msg.answer = AsyncMock()
            await cmd_timezone(
                msg,
                CommandObject(prefix="/", command="timezone", args="+5"),
                repo=repo,
                state=state,
            )
            profile = await repo.get_user(10)
            assert profile is not None and profile.timezone == "Asia/Yekaterinburg"

            msg_text = MagicMock(spec=Message)
            msg_text.from_user = User(id=10, is_bot=False, first_name="Андрей")
            msg_text.text = "Europe/Minsk"
            msg_text.answer = AsyncMock()
            await fsm_tz_text(msg_text, state, repo=repo)
            profile = await repo.get_user(10)
            assert profile is not None and profile.timezone == "Europe/Minsk"
        finally:
            await repo.close()

    asyncio.run(scenario())
