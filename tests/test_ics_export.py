import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from aiogram.types import BufferedInputFile, Message, User

from src.bot.db.repository import Deadline, DeadlineRepository
from src.bot.handlers.analytics import cmd_export
from src.bot.services.ics_export import IcsExportService


def test_ics_export_service_rfc5545_and_timezone():
    deadlines = [
        Deadline(
            id=10,
            user_id=1,
            title="Лаба 7, GitHub; Pages",
            due_date=datetime(2026, 12, 20, 23, 59),
            hours=6.0,
            weight=15.0,
            status="active",
        ),
        Deadline(
            id=11,
            user_id=1,
            title="Закрытая задача",
            due_date=datetime(2026, 12, 15, 12, 0),
            status="completed",
        ),
    ]
    raw = IcsExportService.generate(
        deadlines,
        tz_name="Asia/Yekaterinburg",
        generated_at_utc=datetime(2026, 12, 10, 12, 0),
    )
    text = raw.decode("utf-8")
    assert "\r\n" in text
    assert "BEGIN:VCALENDAR" in text
    assert "END:VCALENDAR" in text
    assert text.count("BEGIN:VEVENT") == 1
    assert "UID:deadline-10@deadlinebot" in text
    # 20.12.2026 23:59 Asia/Yekaterinburg (UTC+5) == 18:59 UTC
    assert "DTSTART:20261220T185900Z" in text
    assert "SUMMARY:Лаба 7\\, GitHub\\; Pages" in text
    assert "BEGIN:VALARM" in text
    assert "TRIGGER:-P1D" in text


def test_cmd_export_sends_document_or_empty_notice():
    async def scenario():
        repo = await DeadlineRepository.from_path(":memory:")
        try:
            msg_empty = MagicMock(spec=Message)
            msg_empty.from_user = User(id=1, is_bot=False, first_name="Андрей")
            msg_empty.answer = AsyncMock()
            msg_empty.answer_document = AsyncMock()
            await cmd_export(msg_empty, repo=repo)
            assert "Нет активных дедлайнов" in msg_empty.answer.call_args[0][0]
            msg_empty.answer_document.assert_not_awaited()

            await repo.create(1, "Курсовая", datetime(2026, 12, 25, 23, 59), hours=10.0)
            msg = MagicMock(spec=Message)
            msg.from_user = User(id=1, is_bot=False, first_name="Андрей")
            msg.answer = AsyncMock()
            msg.answer_document = AsyncMock()
            await cmd_export(msg, repo=repo)
            msg.answer_document.assert_awaited_once()
            doc = msg.answer_document.call_args.kwargs["document"]
            assert isinstance(doc, BufferedInputFile)
            assert doc.filename == "deadlines.ics"
            assert b"BEGIN:VCALENDAR" in doc.data
        finally:
            await repo.close()

    asyncio.run(scenario())
