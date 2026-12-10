import html
from datetime import datetime, timedelta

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
from src.bot.parsing import (
    ParseError,
    parse_add_args,
    parse_due_datetime,
    parse_hours,
    parse_time_str,
    parse_title,
    parse_weight,
)

router = Router()

USAGE = (
    "Формат: /add название | дата | часы | вес\n"
    "Пример: /add Лабораторная 4 | 15.11.2026 23:59 | 6 | 10"
)


class AddDeadlineStates(StatesGroup):
    waiting_title = State()
    waiting_date = State()
    waiting_time = State()
    waiting_hours = State()
    waiting_weight = State()
    confirm = State()


def _cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data="add_cancel")]
        ]
    )


def _date_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Сегодня", callback_data="add_date:today"),
                InlineKeyboardButton(text="Завтра", callback_data="add_date:tomorrow"),
                InlineKeyboardButton(
                    text="Через неделю", callback_data="add_date:week"
                ),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="add_cancel")],
        ]
    )


def _time_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⏭ Пропустить (23:59)", callback_data="add_time:default"
                )
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="add_cancel")],
        ]
    )


def _skip_keyboard(prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Пропустить", callback_data=f"{prefix}:skip")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="add_cancel")],
        ]
    )


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Сохранить", callback_data="add_confirm:save"
                ),
                InlineKeyboardButton(text="❌ Отмена", callback_data="add_cancel"),
            ]
        ]
    )


def _format_summary(data: dict) -> str:
    due = datetime.fromisoformat(data["due_iso"])
    hours = f"{data['hours']:g} ч" if data.get("hours") is not None else "не указано"
    weight = f"{data['weight']:g}%" if data.get("weight") is not None else "не указано"
    return (
        "📝 <b>Проверьте новый дедлайн:</b>\n\n"
        f"• <b>Название:</b> {html.escape(data['title'])}\n"
        f"• <b>Срок:</b> {due:%d.%m.%Y %H:%M}\n"
        f"• <b>Объём:</b> {hours}\n"
        f"• <b>Вес в оценке:</b> {weight}"
    )


async def _start_add_dialog(target: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(AddDeadlineStates.waiting_title)
    await target.answer(
        "📝 Введите <b>название дедлайна</b> (до 100 символов)\n"
        "<i>Или используйте быструю команду:</i>\n"
        "<code>/add Лабораторная 4 | 15.11.2026 23:59 | 6 | 10</code>",
        parse_mode="HTML",
        reply_markup=_cancel_keyboard(),
    )


@router.message(Command("add"))
async def cmd_add(
    message: Message,
    command: CommandObject,
    repo: DeadlineRepository | None = None,
    state: FSMContext | None = None,
) -> None:
    if not command.args:
        if state is not None:
            await _start_add_dialog(message, state)
        else:
            await message.answer(USAGE)
        return

    try:
        data = parse_add_args(command.args)
    except ParseError as exc:
        await message.answer(f"⚠️ {exc}\n\n{USAGE}")
        return

    if repo is not None and message.from_user is not None:
        await repo.ensure_user(
            user_id=message.from_user.id,
            username=message.from_user.username,
            first_name=message.from_user.first_name,
        )
        deadline = await repo.create(
            user_id=message.from_user.id,
            title=data.title,
            due_date=data.due,
            hours=data.hours,
            weight=data.weight,
        )
        await repo.schedule_notifications_for_deadline(deadline)
        deadline_id = deadline.id
    else:
        deadline_id = 1

    await message.answer(
        f"✅ Дедлайн №{deadline_id} добавлен\n"
        f"{data.title}\nСрок: {data.due:%d.%m.%Y %H:%M}"
    )


@router.callback_query(F.data == "add_start")
async def cb_add_start(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.message is not None:
        await _start_add_dialog(callback.message, state)
    await callback.answer()


@router.callback_query(F.data == "add_cancel")
async def cb_add_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message is not None:
        await callback.message.answer("❌ Добавление дедлайна отменено.")
    await callback.answer()


@router.message(StateFilter(AddDeadlineStates), Command("cancel"))
async def cmd_add_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("❌ Добавление дедлайна отменено.")


@router.message(AddDeadlineStates.waiting_title)
async def fsm_add_title(message: Message, state: FSMContext) -> None:
    try:
        title = parse_title(message.text or "")
    except ParseError as exc:
        await message.answer(
            f"⚠️ {exc}. Введите название ещё раз:", reply_markup=_cancel_keyboard()
        )
        return

    await state.update_data(title=title)
    await state.set_state(AddDeadlineStates.waiting_date)
    await message.answer(
        "📅 Выберите <b>дату сдачи</b> кнопкой или введите вручную "
        "в формате <code>ДД.ММ.ГГГГ</code> или <code>ДД.ММ.ГГГГ ЧЧ:ММ</code>:",
        parse_mode="HTML",
        reply_markup=_date_keyboard(),
    )


@router.callback_query(AddDeadlineStates.waiting_date, F.data.startswith("add_date:"))
async def fsm_add_date_preset(
    callback: CallbackQuery,
    state: FSMContext,
    now: datetime | None = None,
) -> None:
    preset = (callback.data or "").split(":", maxsplit=1)[-1]
    ref = now or datetime.now()
    offsets = {"today": 0, "tomorrow": 1, "week": 7}
    days = offsets.get(preset, 0)
    target_date = (ref + timedelta(days=days)).date()
    await state.update_data(date_iso=target_date.isoformat())
    await state.set_state(AddDeadlineStates.waiting_time)
    if callback.message is not None:
        await callback.message.answer(
            f"📅 Дата: <b>{target_date:%d.%m.%Y}</b>.\n"
            "⏰ Введите время сдачи (<code>ЧЧ:ММ</code>) или нажмите «Пропустить»:",
            parse_mode="HTML",
            reply_markup=_time_keyboard(),
        )
    await callback.answer()


@router.message(AddDeadlineStates.waiting_date)
async def fsm_add_date_text(
    message: Message,
    state: FSMContext,
    now: datetime | None = None,
) -> None:
    try:
        due, has_time = parse_due_datetime(message.text or "", now=now)
    except ParseError as exc:
        await message.answer(
            f"⚠️ {exc}. Попробуйте ещё раз:", reply_markup=_date_keyboard()
        )
        return

    if has_time:
        await state.update_data(due_iso=due.isoformat())
        await state.set_state(AddDeadlineStates.waiting_hours)
        await message.answer(
            "⏱ Укажите <b>объём работы в часах</b> (0.5–100) или нажмите «Пропустить»:",
            parse_mode="HTML",
            reply_markup=_skip_keyboard("add_hours"),
        )
    else:
        await state.update_data(date_iso=due.date().isoformat())
        await state.set_state(AddDeadlineStates.waiting_time)
        await message.answer(
            f"📅 Дата: <b>{due:%d.%m.%Y}</b>.\n"
            "⏰ Введите время сдачи (<code>ЧЧ:ММ</code>) или нажмите «Пропустить»:",
            parse_mode="HTML",
            reply_markup=_time_keyboard(),
        )


async def _set_due_and_ask_hours(
    target: Message,
    state: FSMContext,
    hour: int,
    minute: int,
    now: datetime | None = None,
) -> None:
    data = await state.get_data()
    base_date = datetime.fromisoformat(data["date_iso"]).date()
    due = datetime(base_date.year, base_date.month, base_date.day, hour, minute)
    ref = now or datetime.now()
    if due <= ref:
        await target.answer(
            "⚠️ Указанное время уже прошло. Введите время позже текущего или измените дату:",
            reply_markup=_time_keyboard(),
        )
        return

    await state.update_data(due_iso=due.isoformat())
    await state.set_state(AddDeadlineStates.waiting_hours)
    await target.answer(
        "⏱ Укажите <b>объём работы в часах</b> (0.5–100) или нажмите «Пропустить»:",
        parse_mode="HTML",
        reply_markup=_skip_keyboard("add_hours"),
    )


@router.callback_query(AddDeadlineStates.waiting_time, F.data == "add_time:default")
async def fsm_add_time_default(
    callback: CallbackQuery,
    state: FSMContext,
    now: datetime | None = None,
) -> None:
    if callback.message is not None:
        await _set_due_and_ask_hours(callback.message, state, 23, 59, now=now)
    await callback.answer()


@router.message(AddDeadlineStates.waiting_time)
async def fsm_add_time_text(
    message: Message,
    state: FSMContext,
    now: datetime | None = None,
) -> None:
    try:
        hour, minute = parse_time_str(message.text or "")
    except ParseError as exc:
        await message.answer(f"⚠️ {exc}", reply_markup=_time_keyboard())
        return
    await _set_due_and_ask_hours(message, state, hour, minute, now=now)


@router.callback_query(AddDeadlineStates.waiting_hours, F.data == "add_hours:skip")
async def fsm_add_hours_skip(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(hours=None)
    await state.set_state(AddDeadlineStates.waiting_weight)
    if callback.message is not None:
        await callback.message.answer(
            "⚖️ Укажите <b>вес в оценке (%)</b> от 0 до 100 или нажмите «Пропустить»:",
            parse_mode="HTML",
            reply_markup=_skip_keyboard("add_weight"),
        )
    await callback.answer()


@router.message(AddDeadlineStates.waiting_hours)
async def fsm_add_hours_text(message: Message, state: FSMContext) -> None:
    try:
        hours = parse_hours(message.text or "")
    except ParseError as exc:
        await message.answer(
            f"⚠️ {exc}", reply_markup=_skip_keyboard("add_hours")
        )
        return
    await state.update_data(hours=hours)
    await state.set_state(AddDeadlineStates.waiting_weight)
    await message.answer(
        "⚖️ Укажите <b>вес в оценке (%)</b> от 0 до 100 или нажмите «Пропустить»:",
        parse_mode="HTML",
        reply_markup=_skip_keyboard("add_weight"),
    )


async def _show_confirm(target: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await state.set_state(AddDeadlineStates.confirm)
    await target.answer(
        _format_summary(data),
        parse_mode="HTML",
        reply_markup=_confirm_keyboard(),
    )


@router.callback_query(AddDeadlineStates.waiting_weight, F.data == "add_weight:skip")
async def fsm_add_weight_skip(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(weight=None)
    if callback.message is not None:
        await _show_confirm(callback.message, state)
    await callback.answer()


@router.message(AddDeadlineStates.waiting_weight)
async def fsm_add_weight_text(message: Message, state: FSMContext) -> None:
    try:
        weight = parse_weight(message.text or "")
    except ParseError as exc:
        await message.answer(
            f"⚠️ {exc}", reply_markup=_skip_keyboard("add_weight")
        )
        return
    await state.update_data(weight=weight)
    await _show_confirm(message, state)


@router.callback_query(AddDeadlineStates.confirm, F.data == "add_confirm:save")
async def fsm_add_confirm_save(
    callback: CallbackQuery,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
) -> None:
    data = await state.get_data()
    due = datetime.fromisoformat(data["due_iso"])
    title = data["title"]
    hours = data.get("hours")
    weight = data.get("weight")

    if repo is not None and callback.from_user is not None:
        await repo.ensure_user(
            user_id=callback.from_user.id,
            username=callback.from_user.username,
            first_name=callback.from_user.first_name,
        )
        deadline = await repo.create(
            user_id=callback.from_user.id,
            title=title,
            due_date=due,
            hours=hours,
            weight=weight,
        )
        await repo.schedule_notifications_for_deadline(deadline)
        deadline_id = deadline.id
    else:
        deadline_id = 1

    await state.clear()
    if callback.message is not None:
        await callback.message.edit_text(
            f"✅ Дедлайн №{deadline_id} добавлен\n"
            f"<b>{html.escape(title)}</b>\n"
            f"Срок: {due:%d.%m.%Y %H:%M}",
            parse_mode="HTML",
        )
    await callback.answer("Сохранено")
