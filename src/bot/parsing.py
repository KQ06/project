from dataclasses import dataclass
from datetime import datetime

DATE_FORMATS = ("%d.%m.%Y %H:%M", "%d.%m.%Y")
TIME_FORMAT = "%H:%M"


class ParseError(ValueError):
    """Ошибка разбора пользовательского ввода."""


@dataclass
class DeadlineInput:
    title: str
    due: datetime
    hours: float | None
    weight: float | None


def parse_title(raw: str) -> str:
    """Проверить и нормализовать название дедлайна."""
    title = raw.strip()
    if not title:
        raise ParseError("Нужно указать название дедлайна")
    if len(title) > 100:
        raise ParseError("Название не длиннее 100 символов")
    return title


def parse_due_datetime(raw: str, now: datetime | None = None) -> tuple[datetime, bool]:
    """Разобрать дату [и время] в формате ДД.ММ.ГГГГ [ЧЧ:ММ]."""
    now = now or datetime.now()
    value = raw.strip()
    for fmt in DATE_FORMATS:
        try:
            due = datetime.strptime(value, fmt)
        except ValueError:
            continue
        has_time = fmt == "%d.%m.%Y %H:%M"
        if not has_time:
            due = due.replace(hour=23, minute=59)
        if due <= now:
            raise ParseError("Дата уже прошла")
        return due, has_time
    raise ParseError("Дата в формате ДД.ММ.ГГГГ или ДД.ММ.ГГГГ ЧЧ:ММ")


def parse_time_str(raw: str) -> tuple[int, int]:
    """Разобрать время в формате ЧЧ:ММ."""
    try:
        parsed = datetime.strptime(raw.strip(), TIME_FORMAT)
    except ValueError as exc:
        raise ParseError("Время должно быть в формате ЧЧ:ММ (например, 18:30)") from exc
    return parsed.hour, parsed.minute


def _parse_number(raw: str, name: str, low: float, high: float) -> float:
    try:
        value = float(raw.strip().replace(",", "."))
    except ValueError as exc:
        raise ParseError(f"Поле «{name}» должно быть числом") from exc
    if not (low <= value <= high):
        raise ParseError(f"Поле «{name}» должно быть от {low} до {high}")
    return value


def parse_hours(raw: str) -> float:
    """Проверить трудоёмкость в часах (0.5–100)."""
    return _parse_number(raw, "часы", 0.5, 100)


def parse_weight(raw: str) -> float:
    """Проверить вес дедлайна в итоговой оценке (0–100%)."""
    return _parse_number(raw, "вес", 0, 100)


def parse_add_args(text: str, now: datetime | None = None) -> DeadlineInput:
    """Разбор аргументов /add: название | дата [ЧЧ:ММ] | часы | вес."""
    now = now or datetime.now()
    parts = [p.strip() for p in text.split("|")]

    if len(parts) < 2 or not parts[0]:
        raise ParseError("Нужно указать название и дату")
    title = parse_title(parts[0])
    due, _ = parse_due_datetime(parts[1], now=now)

    hours = parse_hours(parts[2]) if len(parts) > 2 and parts[2] else None
    weight = parse_weight(parts[3]) if len(parts) > 3 and parts[3] else None
    return DeadlineInput(title, due, hours, weight)
