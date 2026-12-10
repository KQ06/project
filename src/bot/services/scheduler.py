import logging
from collections.abc import Awaitable, Callable
from datetime import UTC

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from src.bot.services.reminders import ReminderService

logger = logging.getLogger(__name__)

DEFAULT_REMINDER_INTERVAL_MINUTES = 5


def create_scheduler(
    reminder_service: ReminderService,
    *,
    interval_minutes: int = DEFAULT_REMINDER_INTERVAL_MINUTES,
    digest_callback: Callable[[], Awaitable[int]] | None = None,
) -> AsyncIOScheduler:
    """Создать и настроить AsyncIOScheduler для периодических задач бота."""
    scheduler = AsyncIOScheduler(timezone=UTC)
    scheduler.add_job(
        reminder_service.send_due_reminders,
        trigger=IntervalTrigger(minutes=interval_minutes),
        id="check_reminders",
        replace_existing=True,
        max_instances=1,
    )
    if digest_callback is not None:
        scheduler.add_job(
            digest_callback,
            trigger="cron",
            minute=0,
            id="weekly_digest",
            replace_existing=True,
            max_instances=1,
        )
    logger.info(
        "Scheduler configured (reminder interval: %d min)", interval_minutes
    )
    return scheduler
