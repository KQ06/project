import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from src.bot.db.repository import DeadlineRepository

router = Router()

POPULAR_TIMEZONES: tuple[tuple[str, str], ...] = (
    ("Калининград (UTC+2)", "Europe/Kaliningrad"),
    ("Москва (UTC+3)", "Europe/Moscow"),
    ("Самара (UTC+4)", "Europe/Samara"),
    ("Екатеринбург (UTC+5)", "Asia/Yekaterinburg"),
    ("Новосибирск (UTC+7)", "Asia/Novosibirsk"),
    ("Владивосток (UTC+10)", "Asia/Vladivostok"),
    ("Минск (UTC+3)", "Europe/Minsk"),
    ("UTC", "UTC"),
)

REMIND_HOURS: tuple[int, ...] = (8, 9, 10, 12, 18, 20)

OFFSET_TO_ZONE: dict[int, str] = {
    0: "UTC",
    2: "Europe/Kaliningrad",
    3: "Europe/Moscow",
    4: "Europe/Samara",
    5: "Asia/Yekaterinburg",
    6: "Asia/Omsk",
    7: "Asia/Novosibirsk",
    8: "Asia/Irkutsk",
    9: "Asia/Yakutsk",
    10: "Asia/Vladivostok",
}

_OFFSET_RE = re.compile(r"^(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::00)?$", re.IGNORECASE)


class TimezoneStates(StatesGroup):
    waiting_timezone = State()


def parse_timezone_input(raw: str) -> str:
    """Преобразовать строку IANA-зоны или смещения UTC в валидное имя ZoneInfo."""
    value = raw.strip()
    if not value:
        raise ValueError("Укажите часовой пояс (например, Europe/Moscow или +5)")

    match = _OFFSET_RE.match(value)
    if match:
        sign, hours_str = match.groups()
        offset = int(hours_str) * (1 if sign == "+" else -1)
        if not (-12 <= offset <= 14):
            raise ValueError("Смещение UTC должно быть от -12 до +14")
        if offset in OFFSET_TO_ZONE:
            return OFFSET_TO_ZONE[offset]
        etc_sign = "-" if offset > 0 else "+"
        return f"Etc/GMT{etc_sign}{abs(offset)}"

    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(
            "Неизвестный часовой пояс. Пример: Europe/Moscow, Asia/Yekaterinburg или +5"
        ) from exc
    return value


def timezone_from_coordinates(longitude: float) -> str:
    """Определить примерный часовой пояс по долготе из Telegram-геолокации."""
    offset = max(-12, min(14, round(longitude / 15.0)))
    if offset in OFFSET_TO_ZONE:
        return OFFSET_TO_ZONE[offset]
    etc_sign = "-" if offset > 0 else "+"
    return f"Etc/GMT{etc_sign}{abs(offset)}"


def _timezone_keyboard() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for idx in range(0, len(POPULAR_TIMEZONES), 2):
        pair = POPULAR_TIMEZONES[idx : idx + 2]
        rows.append(
            [
                InlineKeyboardButton(text=label, callback_data=f"tz_set:{zone}")
                for label, zone in pair
            ]
        )
    hour_row = [
        InlineKeyboardButton(
            text=f"⏰ {h:02d}:00", callback_data=f"tz_hour:{h}"
        )
        for h in REMIND_HOURS
    ]
    rows.append(hour_row[:3])
    rows.append(hour_row[3:])
    rows.append([InlineKeyboardButton(text="❌ Закрыть", callback_data="tz_cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _apply_timezone(
    repo: DeadlineRepository,
    user_id: int,
    tz_name: str,
    *,
    username: str | None = None,
    first_name: str | None = None,
) -> tuple[str, int]:
    await repo.ensure_user(user_id, username=username, first_name=first_name)
    await repo.update_user_timezone(user_id, tz_name)
    recalculated = await repo.recalculate_user_notifications(user_id)
    return tz_name, recalculated


@router.message(Command("timezone"))
async def cmd_timezone(
    message: Message,
    command: CommandObject,
    repo: DeadlineRepository | None = None,
    state: FSMContext | None = None,
) -> None:
    if repo is None or message.from_user is None:
        await message.answer("Репозиторий недоступен.")
        return

    if command.args:
        try:
            tz_name = parse_timezone_input(command.args)
        except ValueError as exc:
            await message.answer(f"⚠️ {exc}")
            return
        _, recalculated = await _apply_timezone(
            repo,
            message.from_user.id,
            tz_name,
            username=message.from_user.username,
            first_name=message.from_user.first_name,
        )
        if state is not None:
            await state.clear()
        await message.answer(
            f"🌍 Часовой пояс обновлён: <b>{tz_name}</b>.\n"
            f"Пересчитано ожидающих напоминаний: {recalculated}.",
            parse_mode="HTML",
        )
        return

    await repo.ensure_user(
        message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
    )
    profile = await repo.get_user(message.from_user.id)
    current_tz = profile.timezone if profile else "Europe/Moscow"
    current_hour = profile.remind_hour if profile else 9

    if state is not None:
        await state.set_state(TimezoneStates.waiting_timezone)

    await message.answer(
        f"🌍 <b>Настройка часового пояса и времени напоминаний</b>\n\n"
        f"• Текущий пояс: <code>{current_tz}</code>\n"
        f"• Время напоминаний: <code>{current_hour:02d}:00</code>\n\n"
        "Выберите пояс или время ниже, либо отправьте название "
        "(например, <code>Europe/Minsk</code>, <code>+5</code>) или геолокацию:",
        parse_mode="HTML",
        reply_markup=_timezone_keyboard(),
    )


@router.callback_query(F.data == "tz_cancel")
async def cb_tz_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message is not None:
        await callback.message.edit_text("⚙️ Настройка часового пояса закрыта.")
    await callback.answer()


@router.message(StateFilter(TimezoneStates), Command("cancel"))
async def cmd_tz_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("⚙️ Настройка часового пояса закрыта.")


@router.callback_query(F.data.startswith("tz_set:"))
async def cb_tz_set(
    callback: CallbackQuery,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
) -> None:
    zone = (callback.data or "").split(":", maxsplit=1)[-1]
    if repo is None or callback.from_user is None:
        await callback.answer()
        return

    try:
        tz_name = parse_timezone_input(zone)
    except ValueError:
        await callback.answer("Некорректный часовой пояс", show_alert=True)
        return

    _, recalculated = await _apply_timezone(
        repo,
        callback.from_user.id,
        tz_name,
        username=callback.from_user.username,
        first_name=callback.from_user.first_name,
    )
    await state.clear()
    if callback.message is not None:
        await callback.message.edit_text(
            f"🌍 Часовой пояс установлен: <b>{tz_name}</b>.\n"
            f"Пересчитано ожидающих напоминаний: {recalculated}.",
            parse_mode="HTML",
        )
    await callback.answer("Часовой пояс сохранён")


@router.callback_query(F.data.startswith("tz_hour:"))
async def cb_tz_hour(
    callback: CallbackQuery,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
) -> None:
    raw_hour = (callback.data or "").split(":", maxsplit=1)[-1]
    if repo is None or callback.from_user is None or not raw_hour.isdigit():
        await callback.answer()
        return
    hour = int(raw_hour)
    if not (0 <= hour <= 23):
        await callback.answer()
        return

    await repo.update_user_remind_hour(callback.from_user.id, hour)
    recalculated = await repo.recalculate_user_notifications(callback.from_user.id)
    await state.clear()
    if callback.message is not None:
        await callback.message.edit_text(
            f"⏰ Время напоминаний установлено: <b>{hour:02d}:00</b>.\n"
            f"Пересчитано ожидающих напоминаний: {recalculated}.",
            parse_mode="HTML",
        )
    await callback.answer("Время сохранено")


@router.message(TimezoneStates.waiting_timezone, F.location)
async def fsm_tz_location(
    message: Message,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
) -> None:
    if repo is None or message.from_user is None or message.location is None:
        return
    tz_name = timezone_from_coordinates(message.location.longitude)
    _, recalculated = await _apply_timezone(
        repo,
        message.from_user.id,
        tz_name,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
    )
    await state.clear()
    await message.answer(
        f"📍 По геолокации выбран часовой пояс: <b>{tz_name}</b>.\n"
        f"Пересчитано ожидающих напоминаний: {recalculated}.",
        parse_mode="HTML",
    )


@router.message(TimezoneStates.waiting_timezone)
async def fsm_tz_text(
    message: Message,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
) -> None:
    if repo is None or message.from_user is None:
        return
    try:
        tz_name = parse_timezone_input(message.text or "")
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}", reply_markup=_timezone_keyboard())
        return

    _, recalculated = await _apply_timezone(
        repo,
        message.from_user.id,
        tz_name,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
    )
    await state.clear()
    await message.answer(
        f"🌍 Часовой пояс установлен: <b>{tz_name}</b>.\n"
        f"Пересчитано ожидающих напоминаний: {recalculated}.",
        parse_mode="HTML",
    )
