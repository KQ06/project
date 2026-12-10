import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError

from src.bot.db.repository import Deadline, DeadlineRepository, resolve_timezone

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WeeklyStats:
    week_start: datetime
    week_end: datetime
    total: int
    completed_on_time: int
    completed_late: int
    overdue: int
    active_upcoming: int
    cancelled: int
    completion_rate: float


def week_bounds(now_local: datetime) -> tuple[datetime, datetime]:
    """Вернуть границы текущей календарной недели (пн 00:00 — пн след. 00:00)."""
    monday = (now_local - timedelta(days=now_local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    next_monday = monday + timedelta(days=7)
    return monday, next_monday


def render_progress_bar(percent: float, width: int = 10) -> str:
    """Сформировать текстовую полосу прогресса."""
    clamped = max(0.0, min(100.0, percent))
    filled = round(clamped / 100.0 * width)
    return "█" * filled + "░" * (width - filled) + f" {clamped:.0f}%"


class StatsService:
    """Сервис расчёта недельной статистики выполнения дедлайнов."""

    @staticmethod
    def calculate_weekly(
        deadlines: list[Deadline],
        *,
        now_local: datetime | None = None,
        tz_name: str = "Europe/Moscow",
    ) -> WeeklyStats:
        """Посчитать статистику по дедлайнам, выпадающим на текущую неделю."""
        if now_local is None:
            tz = resolve_timezone(tz_name)
            now_local = datetime.now(tz).replace(tzinfo=None)

        week_start, week_end_excl = week_bounds(now_local)
        week_end = week_end_excl - timedelta(seconds=1)
        weekly = [d for d in deadlines if week_start <= d.due_date < week_end_excl]

        completed_on_time = 0
        completed_late = 0
        overdue = 0
        active_upcoming = 0
        cancelled = 0

        for d in weekly:
            if d.status == "completed":
                if d.completed_at is not None and d.completed_at <= d.due_date:
                    completed_on_time += 1
                else:
                    completed_late += 1
            elif d.status == "cancelled":
                cancelled += 1
            elif d.due_date < now_local:
                overdue += 1
            else:
                active_upcoming += 1

        total = len(weekly)
        rate = round((completed_on_time / total) * 100.0, 1) if total > 0 else 0.0
        return WeeklyStats(
            week_start=week_start,
            week_end=week_end,
            total=total,
            completed_on_time=completed_on_time,
            completed_late=completed_late,
            overdue=overdue,
            active_upcoming=active_upcoming,
            cancelled=cancelled,
            completion_rate=rate,
        )

    @staticmethod
    def format_report(stats: WeeklyStats) -> str:
        """Сформировать текстовый отчёт со статистикой и прогресс-баром."""
        period = f"{stats.week_start:%d.%m}–{stats.week_end:%d.%m}"
        if stats.total == 0:
            return (
                f"📊 <b>Статистика за неделю ({period})</b>\n\n"
                "На этой неделе дедлайнов не было."
            )

        bar = render_progress_bar(stats.completion_rate)
        return (
            f"📊 <b>Статистика за неделю ({period})</b>\n\n"
            f"<code>{bar}</code>\n\n"
            f"• <b>Всего задач:</b> {stats.total}\n"
            f"• <b>Закрыто в срок:</b> {stats.completed_on_time}\n"
            f"• <b>Закрыто с опозданием:</b> {stats.completed_late}\n"
            f"• <b>Просрочено:</b> {stats.overdue}\n"
            f"• <b>В работе на неделе:</b> {stats.active_upcoming}\n"
            f"• <b>Отменено:</b> {stats.cancelled}\n"
            f"• <b>Успешность (в срок):</b> {stats.completion_rate:.1f}%"
        )


async def send_weekly_digests(
    bot: Bot,
    repo: DeadlineRepository,
    *,
    now_utc: datetime | None = None,
    force: bool = False,
) -> int:
    """Отправить воскресный дайджест в 18:00 по локальному времени каждого пользователя."""
    ref_utc = now_utc or datetime.now(UTC).replace(tzinfo=None)
    users = await repo.list_digest_users()
    sent_count = 0

    for user in users:
        tz = resolve_timezone(user.timezone)
        local_now = ref_utc.replace(tzinfo=UTC).astimezone(tz).replace(tzinfo=None)
        if not force and not (local_now.weekday() == 6 and local_now.hour == 18):
            continue

        deadlines = await repo.list_by_user(user.user_id, status=None)
        stats = StatsService.calculate_weekly(
            deadlines, now_local=local_now, tz_name=user.timezone
        )
        text = "🗓 <b>Воскресный дайджест</b>\n\n" + StatsService.format_report(stats)
        try:
            await bot.send_message(chat_id=user.user_id, text=text, parse_mode="HTML")
            sent_count += 1
        except TelegramForbiddenError:
            logger.warning("User %s blocked bot during digest", user.user_id)
            await repo.set_user_active(user.user_id, False)
        except (TelegramAPIError, OSError) as exc:
            logger.error("Failed to send digest to %s: %s", user.user_id, exc)

    return sent_count
