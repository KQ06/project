import html
from datetime import UTC, datetime, timedelta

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

from src.bot.db.repository import Deadline, DeadlineRepository
from src.bot.parsing import (
    ParseError,
    parse_due_datetime,
    parse_hours,
    parse_title,
    parse_weight,
)

router = Router()

FIELD_LABELS = {
    "title": "название",
    "due_date": "дату и время (ДД.ММ.ГГГГ [ЧЧ:ММ])",
    "hours": "объём в часах (0.5–100)",
    "weight": "вес в оценке (0–100%)",
}


class EditDeadlineStates(StatesGroup):
    waiting_value = State()


def _parse_deadline_id(args: str | None) -> int | None:
    if not args:
        return None
    token = args.strip().split()[0]
    if not token.isdigit():
        return None
    value = int(token)
    return value if value > 0 else None


def _edit_fields_keyboard(deadline_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📝 Название", callback_data=f"edit_field:{deadline_id}:title"
                ),
                InlineKeyboardButton(
                    text="📅 Дата/время",
                    callback_data=f"edit_field:{deadline_id}:due_date",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="⏱ Часы", callback_data=f"edit_field:{deadline_id}:hours"
                ),
                InlineKeyboardButton(
                    text="⚖️ Вес", callback_data=f"edit_field:{deadline_id}:weight"
                ),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="edit_cancel")],
        ]
    )


def _edit_value_keyboard(field: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if field in {"hours", "weight"}:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🧹 Очистить значение", callback_data="edit_clear"
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="edit_cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _delete_confirm_keyboard(deadline_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, удалить", callback_data=f"delete_yes:{deadline_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Нет, отмена", callback_data=f"delete_no:{deadline_id}"
                ),
            ]
        ]
    )


def _format_deadline_card(deadline: Deadline) -> str:
    hours = f"{deadline.hours:g} ч" if deadline.hours is not None else "—"
    weight = f"{deadline.weight:g}%" if deadline.weight is not None else "—"
    return (
        f"📌 <b>Дедлайн №{deadline.id}</b>\n"
        f"• <b>Название:</b> {html.escape(deadline.title)}\n"
        f"• <b>Срок:</b> {deadline.due_date:%d.%m.%Y %H:%M}\n"
        f"• <b>Часы:</b> {hours} | <b>Вес:</b> {weight}"
    )


@router.message(Command("done"))
async def cmd_done(
    message: Message,
    command: CommandObject,
    repo: DeadlineRepository | None = None,
) -> None:
    deadline_id = _parse_deadline_id(command.args)
    if deadline_id is None:
        await message.answer("Укажите ID дедлайна: <code>/done 1</code>", parse_mode="HTML")
        return

    if repo is None or message.from_user is None:
        await message.answer("Репозиторий недоступен.")
        return

    existing = await repo.get_by_id(deadline_id, user_id=message.from_user.id)
    if existing is None:
        await message.answer(f"⚠️ Дедлайн №{deadline_id} не найден.")
        return
    if existing.status != "active":
        await message.answer(f"ℹ️ Дедлайн №{deadline_id} уже отмечен выполненным.")
        return

    done_item = await repo.mark_done(deadline_id, message.from_user.id)
    assert done_item is not None
    await message.answer(
        f"✅ Дедлайн №{done_item.id} «<b>{html.escape(done_item.title)}</b>» "
        "отмечен выполненным! Запланированные напоминания отменены.",
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("done:"))
async def cb_done(
    callback: CallbackQuery,
    repo: DeadlineRepository | None = None,
) -> None:
    raw_id = (callback.data or "").split(":", maxsplit=1)[-1]
    if not raw_id.isdigit() or repo is None or callback.from_user is None:
        await callback.answer("Не удалось выполнить действие")
        return

    deadline_id = int(raw_id)
    done_item = await repo.mark_done(deadline_id, callback.from_user.id)
    if done_item is None:
        await callback.answer("Дедлайн уже закрыт или не найден", show_alert=True)
        return

    if callback.message is not None:
        await callback.message.edit_text(
            f"✅ Дедлайн №{done_item.id} «<b>{html.escape(done_item.title)}</b>» выполнен!",
            parse_mode="HTML",
        )
    await callback.answer("Отмечено выполненным")


@router.callback_query(F.data.startswith("snooze:"))
async def cb_snooze(
    callback: CallbackQuery,
    repo: DeadlineRepository | None = None,
    now_utc: datetime | None = None,
) -> None:
    raw_id = (callback.data or "").split(":", maxsplit=1)[-1]
    if not raw_id.isdigit() or repo is None:
        await callback.answer()
        return
    notification_id = int(raw_id)
    ref_utc = now_utc or datetime.now(UTC).replace(tzinfo=None)
    new_time = ref_utc + timedelta(hours=3)
    rescheduled = await repo.reschedule_notification(notification_id, new_time)
    if not rescheduled:
        await callback.answer("Не удалось перенести напоминание")
        return
    if callback.message is not None:
        await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("⏰ Напомню через 3 часа")


@router.message(Command("delete"))
async def cmd_delete(
    message: Message,
    command: CommandObject,
    repo: DeadlineRepository | None = None,
) -> None:
    deadline_id = _parse_deadline_id(command.args)
    if deadline_id is None:
        await message.answer(
            "Укажите ID дедлайна: <code>/delete 1</code>", parse_mode="HTML"
        )
        return

    if repo is None or message.from_user is None:
        await message.answer("Репозиторий недоступен.")
        return

    existing = await repo.get_by_id(deadline_id, user_id=message.from_user.id)
    if existing is None:
        await message.answer(f"⚠️ Дедлайн №{deadline_id} не найден.")
        return

    await message.answer(
        f"🗑 Удалить дедлайн №{existing.id} «<b>{html.escape(existing.title)}</b>»?\n"
        f"Срок: {existing.due_date:%d.%m.%Y %H:%M}",
        parse_mode="HTML",
        reply_markup=_delete_confirm_keyboard(existing.id),
    )


@router.callback_query(F.data.startswith("delete_yes:"))
async def cb_delete_confirm(
    callback: CallbackQuery,
    repo: DeadlineRepository | None = None,
) -> None:
    raw_id = (callback.data or "").split(":", maxsplit=1)[-1]
    if not raw_id.isdigit() or repo is None or callback.from_user is None:
        await callback.answer()
        return

    deadline_id = int(raw_id)
    deleted = await repo.delete(deadline_id, callback.from_user.id)
    if callback.message is not None:
        if deleted:
            await callback.message.edit_text(f"🗑 Дедлайн №{deadline_id} удалён.")
        else:
            await callback.message.edit_text(f"⚠️ Дедлайн №{deadline_id} не найден.")
    await callback.answer()


@router.callback_query(F.data.startswith("delete_no:"))
async def cb_delete_cancel(callback: CallbackQuery) -> None:
    raw_id = (callback.data or "").split(":", maxsplit=1)[-1]
    if callback.message is not None:
        await callback.message.edit_text(f"Удаление дедлайна №{raw_id} отменено.")
    await callback.answer()


@router.message(Command("edit"))
async def cmd_edit(
    message: Message,
    command: CommandObject,
    repo: DeadlineRepository | None = None,
    state: FSMContext | None = None,
) -> None:
    deadline_id = _parse_deadline_id(command.args)
    if deadline_id is None:
        await message.answer("Укажите ID дедлайна: <code>/edit 1</code>", parse_mode="HTML")
        return

    if repo is None or message.from_user is None:
        await message.answer("Репозиторий недоступен.")
        return

    existing = await repo.get_by_id(deadline_id, user_id=message.from_user.id)
    if existing is None:
        await message.answer(f"⚠️ Дедлайн №{deadline_id} не найден.")
        return
    if existing.status != "active":
        await message.answer(
            f"ℹ️ Дедлайн №{deadline_id} уже закрыт и недоступен для редактирования."
        )
        return

    if state is not None:
        await state.clear()
    await message.answer(
        f"{_format_deadline_card(existing)}\n\nВыберите поле для изменения:",
        parse_mode="HTML",
        reply_markup=_edit_fields_keyboard(existing.id),
    )


@router.callback_query(F.data == "edit_cancel")
async def cb_edit_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    if callback.message is not None:
        await callback.message.edit_text("✏️ Редактирование отменено.")
    await callback.answer()


@router.message(StateFilter(EditDeadlineStates), Command("cancel"))
async def cmd_edit_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("✏️ Редактирование отменено.")


@router.callback_query(F.data.startswith("edit_field:"))
async def cb_edit_field(
    callback: CallbackQuery,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
) -> None:
    parts = (callback.data or "").split(":")
    if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in FIELD_LABELS:
        await callback.answer()
        return

    deadline_id = int(parts[1])
    field = parts[2]
    if repo is not None and callback.from_user is not None:
        existing = await repo.get_by_id(deadline_id, user_id=callback.from_user.id)
        if existing is None:
            await callback.answer("Дедлайн не найден", show_alert=True)
            return

    await state.set_state(EditDeadlineStates.waiting_value)
    await state.update_data(deadline_id=deadline_id, field=field)
    if callback.message is not None:
        await callback.message.answer(
            f"Введите новое значение для поля <b>{FIELD_LABELS[field]}</b>:",
            parse_mode="HTML",
            reply_markup=_edit_value_keyboard(field),
        )
    await callback.answer()


@router.callback_query(EditDeadlineStates.waiting_value, F.data == "edit_clear")
async def cb_edit_clear(
    callback: CallbackQuery,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
) -> None:
    data = await state.get_data()
    deadline_id = data.get("deadline_id")
    field = data.get("field")
    if (
        repo is None
        or callback.from_user is None
        or deadline_id is None
        or field not in {"hours", "weight"}
    ):
        await callback.answer()
        return

    kwargs = {field: None}
    updated = await repo.update(deadline_id, callback.from_user.id, **kwargs)
    await state.clear()
    if callback.message is not None:
        if updated is None:
            await callback.message.edit_text("⚠️ Дедлайн не найден.")
        else:
            await callback.message.edit_text(
                f"✅ Обновлено!\n\n{_format_deadline_card(updated)}",
                parse_mode="HTML",
            )
    await callback.answer()


@router.message(EditDeadlineStates.waiting_value)
async def fsm_edit_value(
    message: Message,
    state: FSMContext,
    repo: DeadlineRepository | None = None,
    now: datetime | None = None,
) -> None:
    data = await state.get_data()
    deadline_id = data.get("deadline_id")
    field = data.get("field")
    if repo is None or message.from_user is None or deadline_id is None or not field:
        await state.clear()
        await message.answer("⚠️ Не удалось обновить дедлайн.")
        return

    raw = message.text or ""
    try:
        if field == "title":
            value = parse_title(raw)
        elif field == "due_date":
            value, _ = parse_due_datetime(raw, now=now)
        elif field == "hours":
            value = parse_hours(raw)
        elif field == "weight":
            value = parse_weight(raw)
        else:
            await state.clear()
            return
    except ParseError as exc:
        await message.answer(
            f"⚠️ {exc}. Попробуйте ещё раз:",
            reply_markup=_edit_value_keyboard(field),
        )
        return

    updated = await repo.update(deadline_id, message.from_user.id, **{field: value})
    if updated is None:
        await state.clear()
        await message.answer(f"⚠️ Дедлайн №{deadline_id} не найден.")
        return

    if field == "due_date":
        await repo.schedule_notifications_for_deadline(updated)

    await state.clear()
    await message.answer(
        f"✅ Дедлайн №{updated.id} обновлён!\n\n{_format_deadline_card(updated)}",
        parse_mode="HTML",
    )
