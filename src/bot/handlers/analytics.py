import html
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from src.bot.db.repository import DeadlineRepository, resolve_timezone
from src.bot.handlers.list import format_remaining
from src.bot.services.ics_export import IcsExportService
from src.bot.services.priority import PriorityService
from src.bot.services.stats import StatsService

router = Router()


def _digest_keyboard(enabled: bool) -> InlineKeyboardMarkup:
    label = "🔕 Отключить дайджест" if enabled else "🔔 Включить дайджест"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data="digest_toggle")]
        ]
    )


@router.message(Command("top"))
async def cmd_top(
    message: Message,
    repo: DeadlineRepository | None = None,
    now: datetime | None = None,
) -> None:
    if repo is None or message.from_user is None:
        await message.answer("Активных дедлайнов нет.")
        return

    deadlines = await repo.list_by_user(message.from_user.id, status="active")
    if not deadlines:
        await message.answer(
            "Активных дедлайнов нет 🎉\n\n"
            "Добавь задачу через /add, чтобы увидеть приоритеты."
        )
        return

    profile = await repo.get_user(message.from_user.id)
    tz_name = profile.timezone if profile else "Europe/Moscow"
    ref_now = now or datetime.now(resolve_timezone(tz_name)).replace(tzinfo=None)
    top_items = PriorityService.rank(deadlines, now=ref_now, limit=5)

    lines = ["🔥 <b>Топ приоритетных дедлайнов:</b>\n"]
    for idx, item in enumerate(top_items, start=1):
        dl = item.deadline
        remaining = format_remaining(dl.due_date, ref_now)
        lines.append(
            f"{idx}. {item.emoji} <b>[{item.score}/100, {item.label}]</b> "
            f"№{dl.id} {html.escape(dl.title)}\n"
            f"   📅 {dl.due_date:%d.%m.%Y %H:%M} — <i>{remaining}</i>"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("stats"))
async def cmd_stats(
    message: Message,
    repo: DeadlineRepository | None = None,
    now_local: datetime | None = None,
) -> None:
    if repo is None or message.from_user is None:
        await message.answer("Статистика недоступна.")
        return

    await repo.ensure_user(
        message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
    )
    profile = await repo.get_user(message.from_user.id)
    tz_name = profile.timezone if profile else "Europe/Moscow"
    digest_enabled = profile.digest_enabled if profile else True
    deadlines = await repo.list_by_user(message.from_user.id, status=None)
    stats = StatsService.calculate_weekly(
        deadlines, now_local=now_local, tz_name=tz_name
    )
    report = StatsService.format_report(stats)
    status_line = "🔔 Включён (вс, 18:00)" if digest_enabled else "🔕 Отключён"
    await message.answer(
        f"{report}\n\n<b>Еженедельный дайджест:</b> {status_line}",
        parse_mode="HTML",
        reply_markup=_digest_keyboard(digest_enabled),
    )


@router.callback_query(F.data == "digest_toggle")
async def cb_digest_toggle(
    callback: CallbackQuery,
    repo: DeadlineRepository | None = None,
    now_local: datetime | None = None,
) -> None:
    if repo is None or callback.from_user is None:
        await callback.answer()
        return

    profile = await repo.get_user(callback.from_user.id)
    new_state = not (profile.digest_enabled if profile else True)
    updated = await repo.set_user_digest(callback.from_user.id, new_state)
    tz_name = updated.timezone if updated else "Europe/Moscow"
    deadlines = await repo.list_by_user(callback.from_user.id, status=None)
    stats = StatsService.calculate_weekly(
        deadlines, now_local=now_local, tz_name=tz_name
    )
    report = StatsService.format_report(stats)
    status_line = "🔔 Включён (вс, 18:00)" if new_state else "🔕 Отключён"
    if callback.message is not None:
        await callback.message.edit_text(
            f"{report}\n\n<b>Еженедельный дайджест:</b> {status_line}",
            parse_mode="HTML",
            reply_markup=_digest_keyboard(new_state),
        )
    await callback.answer(
        "Дайджест включён" if new_state else "Дайджест отключён"
    )


@router.message(Command("export"))
async def cmd_export(
    message: Message,
    repo: DeadlineRepository | None = None,
) -> None:
    if repo is None or message.from_user is None:
        await message.answer("Экспорт недоступен.")
        return

    deadlines = await repo.list_by_user(message.from_user.id, status="active")
    if not deadlines:
        await message.answer(
            "Нет активных дедлайнов для экспорта.\n"
            "Добавь задачу через /add, затем повтори /export."
        )
        return

    profile = await repo.get_user(message.from_user.id)
    tz_name = profile.timezone if profile else "Europe/Moscow"
    ics_bytes = IcsExportService.generate(deadlines, tz_name=tz_name)
    doc = BufferedInputFile(ics_bytes, filename="deadlines.ics")
    await message.answer_document(
        document=doc,
        caption=(
            f"📅 Экспорт активных дедлайнов ({len(deadlines)} шт., пояс {tz_name}).\n"
            "Открой файл в Google Calendar, Apple Calendar или Outlook."
        ),
    )
