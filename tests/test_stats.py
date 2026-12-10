import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from aiogram import Bot
from aiogram.types import CallbackQuery, Message, User

from src.bot.db.repository import Deadline, DeadlineRepository
from src.bot.handlers.analytics import cb_digest_toggle, cmd_stats
from src.bot.services.stats import StatsService, send_weekly_digests


def test_stats_service_weekly_metrics_and_empty():
    # Четверг 10.12.2026 (неделя пн 07.12 — вс 13.12)
    now_local = datetime(2026, 12, 10, 15, 0)
    empty_stats = StatsService.calculate_weekly([], now_local=now_local)
    assert empty_stats.total == 0
    assert "На этой неделе дедлайнов не было" in StatsService.format_report(empty_stats)

    deadlines = [
        Deadline(
            id=1,
            user_id=1,
            title="Вовремя",
            due_date=datetime(2026, 12, 9, 23, 59),
            status="completed",
            completed_at=datetime(2026, 12, 9, 18, 0),
        ),
        Deadline(
            id=2,
            user_id=1,
            title="С опозданием",
            due_date=datetime(2026, 12, 8, 12, 0),
            status="completed",
            completed_at=datetime(2026, 12, 9, 10, 0),
        ),
        Deadline(
            id=3,
            user_id=1,
            title="Просрочено",
            due_date=datetime(2026, 12, 10, 10, 0),
            status="active",
        ),
        Deadline(
            id=4,
            user_id=1,
            title="В работе",
            due_date=datetime(2026, 12, 12, 23, 59),
            status="active",
        ),
        # Вне текущей недели (не должна учитываться)
        Deadline(
            id=5,
            user_id=1,
            title="Следующая неделя",
            due_date=datetime(2026, 12, 20, 23, 59),
            status="active",
        ),
    ]
    stats = StatsService.calculate_weekly(deadlines, now_local=now_local)
    assert stats.total == 4
    assert stats.completed_on_time == 1
    assert stats.completed_late == 1
    assert stats.overdue == 1
    assert stats.active_upcoming == 1
    assert stats.completion_rate == 25.0
    report = StatsService.format_report(stats)
    assert "25.0%" in report
    assert "█" in report


def test_cmd_stats_toggle_and_sunday_digest():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        bot = MagicMock(spec=Bot)
        bot.send_message = AsyncMock()
        try:
            d = await repo.create(100, "Лаба 7", datetime(2026, 12, 12, 20, 0))
            await repo.mark_done(d.id, 100, completed_at=datetime(2026, 12, 10, 18, 0))

            msg = MagicMock(spec=Message)
            msg.from_user = User(id=100, is_bot=False, first_name="Андрей")
            msg.answer = AsyncMock()
            await cmd_stats(msg, repo=repo, now_local=datetime(2026, 12, 10, 20, 0))
            assert "100.0%" in msg.answer.call_args[0][0]

            # Воскресенье 13.12.2026 18:00 MSK = 15:00 UTC -> отправляет дайджест
            sent_sun = await send_weekly_digests(
                bot, repo, now_utc=datetime(2026, 12, 13, 15, 0)
            )
            assert sent_sun == 1

            # Понедельник -> не отправляет
            sent_mon = await send_weekly_digests(
                bot, repo, now_utc=datetime(2026, 12, 14, 15, 0)
            )
            assert sent_mon == 0

            # Отключаем дайджест кнопкой
            cb = MagicMock(spec=CallbackQuery)
            cb.from_user = User(id=100, is_bot=False, first_name="Андрей")
            cb.data = "digest_toggle"
            cb.message = MagicMock(spec=Message)
            cb.message.edit_text = AsyncMock()
            cb.answer = AsyncMock()
            await cb_digest_toggle(cb, repo=repo, now_local=datetime(2026, 12, 13, 18, 0))

            sent_disabled = await send_weekly_digests(
                bot, repo, now_utc=datetime(2026, 12, 13, 15, 0)
            )
            assert sent_disabled == 0
        finally:
            await repo.close()

    asyncio.run(scenario())
