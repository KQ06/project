import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import Message, User

from src.bot.db.repository import Deadline, DeadlineRepository
from src.bot.handlers.analytics import cmd_top
from src.bot.services.priority import PriorityService

NOW = datetime(2026, 12, 10, 12, 0)


def test_priority_calculation_and_levels():
    urgent = Deadline(
        id=1,
        user_id=1,
        title="Срочный диплом",
        due_date=NOW + timedelta(hours=12),
        hours=20.0,
        weight=100.0,
    )
    res_high = PriorityService.calculate(urgent, now=NOW)
    assert res_high.score >= 70
    assert res_high.emoji == "🔴"
    assert res_high.label == "высокий"

    overdue = Deadline(
        id=2,
        user_id=1,
        title="Просроченная лаба",
        due_date=NOW - timedelta(hours=3),
        hours=None,
        weight=None,
    )
    res_overdue = PriorityService.calculate(overdue, now=NOW)
    assert res_overdue.score == 75
    assert res_overdue.emoji == "🔴"

    far_low = Deadline(
        id=3,
        user_id=1,
        title="Дальняя мелочь",
        due_date=NOW + timedelta(days=20),
        hours=1.0,
        weight=0.0,
    )
    res_low = PriorityService.calculate(far_low, now=NOW)
    assert res_low.score < 40
    assert res_low.emoji == "🟢"


def test_cmd_top_returns_top_five_sorted_and_handles_empty():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        try:
            msg_empty = MagicMock(spec=Message)
            msg_empty.from_user = User(id=1, is_bot=False, first_name="Андрей")
            msg_empty.answer = AsyncMock()
            await cmd_top(msg_empty, repo=repo, now=NOW)
            assert "Активных дедлайнов нет" in msg_empty.answer.call_args[0][0]

            for i in range(1, 8):
                await repo.create(
                    1,
                    f"Задача {i}",
                    NOW + timedelta(days=i * 2),
                    hours=float(i * 2),
                    weight=float(i * 10),
                )
            d_top = await repo.create(
                1,
                "Критическая <сегодня>",
                NOW + timedelta(hours=5),
                hours=18.0,
                weight=90.0,
            )

            msg = MagicMock(spec=Message)
            msg.from_user = User(id=1, is_bot=False, first_name="Андрей")
            msg.answer = AsyncMock()
            await cmd_top(msg, repo=repo, now=NOW)
            text = msg.answer.call_args[0][0]
            assert "Топ приоритетных дедлайнов" in text
            assert f"№{d_top.id}" in text
            assert "Критическая &lt;сегодня&gt;" in text
            assert text.count("\n   📅") == 5
        finally:
            await repo.close()

    asyncio.run(scenario())
