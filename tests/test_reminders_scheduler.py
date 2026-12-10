import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from src.bot.db.repository import DeadlineRepository
from src.bot.services.reminders import ReminderService
from src.bot.services.scheduler import create_scheduler


def test_scheduler_registers_jobs_and_lifecycle():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        bot = MagicMock(spec=Bot)
        service = ReminderService(bot=bot, repo=repo)
        digest_cb = AsyncMock(return_value=0)
        try:
            scheduler = create_scheduler(
                service, interval_minutes=15, digest_callback=digest_cb
            )
            job_ids = {job.id for job in scheduler.get_jobs()}
            assert {"check_reminders", "weekly_digest"}.issubset(job_ids)
            scheduler.start()
            assert scheduler.running is True
            scheduler.shutdown(wait=False)
        finally:
            await repo.close()

    asyncio.run(scenario())


def test_reminder_scheduling_skips_missed_and_prevents_duplicates():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        bot = MagicMock(spec=Bot)
        bot.send_message = AsyncMock()
        service = ReminderService(bot=bot, repo=repo, retry_base_delay=0.01)
        try:
            await repo.ensure_user(100, username="kq06", first_name="Андрей")
            # Срок через 10 дней -> должны создаться отметки за 7, 3 и 1 день
            now_utc = datetime(2026, 12, 10, 5, 0)
            d_far = await repo.create(
                100, "Курсовая <AI>", datetime(2026, 12, 20, 23, 59)
            )
            count_far = await repo.schedule_notifications_for_deadline(
                d_far, now_utc=now_utc
            )
            assert count_far == 3

            # Срок через 2 дня -> отметки за 7 и 3 дня уже в прошлом, остаётся только за 1 день
            d_near = await repo.create(100, "Лаба 7", datetime(2026, 12, 12, 23, 59))
            count_near = await repo.schedule_notifications_for_deadline(
                d_near, now_utc=now_utc
            )
            assert count_near == 1

            # 2026-12-11 09:00 MSK == 2026-12-11 06:00 UTC (наступает уведомление по d_near)
            send_time_utc = datetime(2026, 12, 11, 6, 5)
            sent_first = await service.send_due_reminders(now_utc=send_time_utc)
            assert sent_first == 1
            bot.send_message.assert_awaited_once()
            sent_text = bot.send_message.call_args.kwargs["text"]
            assert "Лаба 7" in sent_text
            assert "за 1 дн." in sent_text

            # Повторный запуск не должен отправлять дубль
            sent_second = await service.send_due_reminders(
                now_utc=send_time_utc + timedelta(minutes=15)
            )
            assert sent_second == 0
            assert bot.send_message.await_count == 1
        finally:
            await repo.close()

    asyncio.run(scenario())


def test_reminder_disables_blocked_user():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        bot = MagicMock(spec=Bot)
        bot.send_message = AsyncMock(
            side_effect=TelegramForbiddenError(
                method=SendMessage(chat_id=100, text="x"),
                message="Forbidden: bot was blocked by the user",
            )
        )
        service = ReminderService(bot=bot, repo=repo, retry_base_delay=0.01)
        try:
            now_utc = datetime(2026, 12, 10, 5, 0)
            d = await repo.create(100, "Тест блокировки", datetime(2026, 12, 12, 23, 59))
            await repo.schedule_notifications_for_deadline(d, now_utc=now_utc)

            sent = await service.send_due_reminders(now_utc=datetime(2026, 12, 11, 6, 5))
            assert sent == 0

            profile = await repo.get_user(100)
            assert profile is not None and profile.is_active is False
            cursor = await repo._conn.execute(
                "SELECT status FROM notifications WHERE deadline_id = ?", (d.id,)
            )
            row = await cursor.fetchone()
            assert row["status"] == "failed"
        finally:
            await repo.close()

    asyncio.run(scenario())
