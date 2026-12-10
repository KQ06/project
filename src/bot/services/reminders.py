import asyncio
import html
import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import (
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.bot.db.repository import (
    Deadline,
    DeadlineRepository,
    PendingNotification,
    resolve_timezone,
)
from src.bot.handlers.list import format_remaining
from src.bot.services.priority import PriorityService

logger = logging.getLogger(__name__)


def reminder_keyboard(deadline_id: int, notification_id: int) -> InlineKeyboardMarkup:
    """Клавиатура быстрых действий под напоминанием."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Выполнено", callback_data=f"done:{deadline_id}"
                ),
                InlineKeyboardButton(
                    text="⏰ Напомнить позже",
                    callback_data=f"snooze:{notification_id}",
                ),
            ]
        ]
    )


def format_reminder_text(
    item: PendingNotification,
    now_utc: datetime | None = None,
) -> str:
    """Сформировать текст напоминания за 7/3/1 день до дедлайна."""
    ref_utc = now_utc or datetime.now(UTC).replace(tzinfo=None)
    tz: ZoneInfo = resolve_timezone(item.user_timezone)
    now_local = ref_utc.replace(tzinfo=UTC).astimezone(tz).replace(tzinfo=None)
    remaining = format_remaining(item.due_date, now_local)
    prio = PriorityService.calculate(
        Deadline(
            id=item.deadline_id,
            user_id=item.user_id,
            title=item.title,
            due_date=item.due_date,
            hours=item.hours,
            weight=item.weight,
        ),
        now=now_local,
    )
    return (
        f"⏰ <b>Напоминание (за {item.offset_days} дн.)</b>\n\n"
        f"• <b>Задача №{item.deadline_id}:</b> {html.escape(item.title)}\n"
        f"• <b>Срок:</b> {item.due_date:%d.%m.%Y %H:%M}\n"
        f"• <b>Осталось:</b> {remaining}\n"
        f"• <b>Приоритет:</b> {prio.emoji} {prio.score}/100 ({prio.label})"
    )


class ReminderService:
    """Сервис проверки и отправки запланированных напоминаний с журналом."""

    def __init__(
        self,
        bot: Bot,
        repo: DeadlineRepository,
        *,
        max_attempts: int = 3,
        retry_base_delay: float = 0.5,
    ) -> None:
        self._bot = bot
        self._repo = repo
        self._max_attempts = max_attempts
        self._retry_base_delay = retry_base_delay

    async def _send_with_retry(self, item: PendingNotification, text: str) -> str:
        kb = reminder_keyboard(item.deadline_id, item.id)
        for attempt in range(1, self._max_attempts + 1):
            try:
                await self._bot.send_message(
                    chat_id=item.user_id,
                    text=text,
                    parse_mode="HTML",
                    reply_markup=kb,
                )
                return "sent"
            except TelegramForbiddenError:
                logger.warning(
                    "User %s blocked the bot; disabling reminders", item.user_id
                )
                await self._repo.set_user_active(item.user_id, False)
                return "failed"
            except TelegramRetryAfter as exc:
                if attempt == self._max_attempts:
                    logger.error(
                        "RetryAfter exhausted for notification %s: %s", item.id, exc
                    )
                    return "failed"
                await asyncio.sleep(min(float(exc.retry_after), 5.0))
            except (TelegramNetworkError, OSError) as exc:
                if attempt == self._max_attempts:
                    logger.error(
                        "Network error sending notification %s: %s", item.id, exc
                    )
                    return "failed"
                await asyncio.sleep(self._retry_base_delay * (2 ** (attempt - 1)))
        return "failed"

    async def send_due_reminders(self, now_utc: datetime | None = None) -> int:
        """Найти наступившие напоминания, отправить сообщения и зафиксировать статус."""
        ref_utc = now_utc or datetime.now(UTC).replace(tzinfo=None)
        due_items = await self._repo.list_due_notifications(now_utc=ref_utc)
        sent_count = 0
        for item in due_items:
            text = format_reminder_text(item, now_utc=ref_utc)
            outcome = await self._send_with_retry(item, text)
            await self._repo.mark_notification_status(
                item.id, outcome, sent_at=ref_utc
            )
            if outcome == "sent":
                sent_count += 1
        return sent_count
