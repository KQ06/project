from datetime import UTC, datetime, timedelta

from src.bot.db.repository import Deadline, local_to_utc_naive


def _escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


class IcsExportService:
    """Генератор файлов календаря формата iCalendar (RFC 5545, .ics)."""

    @staticmethod
    def generate(
        deadlines: list[Deadline],
        *,
        tz_name: str = "Europe/Moscow",
        generated_at_utc: datetime | None = None,
    ) -> bytes:
        """Сформировать .ics содержимое со всеми активными дедлайнами."""
        dtstamp = (generated_at_utc or datetime.now(UTC).replace(tzinfo=None)).strftime(
            "%Y%m%dT%H%M%SZ"
        )
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//DeadlineBot//Academic Deadlines//RU",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            f"X-WR-CALNAME:DeadlineBot ({_escape_ics_text(tz_name)})",
            f"X-WR-TIMEZONE:{_escape_ics_text(tz_name)}",
        ]

        for dl in deadlines:
            if dl.status != "active":
                continue
            start_utc = local_to_utc_naive(dl.due_date, tz_name)
            end_utc = start_utc + timedelta(hours=1)
            desc_parts = [f"Дедлайн №{dl.id}"]
            if dl.hours is not None:
                desc_parts.append(f"Объём: {dl.hours:g} ч")
            if dl.weight is not None:
                desc_parts.append(f"Вес в оценке: {dl.weight:g}%")
            description = _escape_ics_text(" | ".join(desc_parts))
            summary = _escape_ics_text(dl.title)

            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:deadline-{dl.id}@deadlinebot",
                    f"DTSTAMP:{dtstamp}",
                    f"DTSTART:{start_utc:%Y%m%dT%H%M%SZ}",
                    f"DTEND:{end_utc:%Y%m%dT%H%M%SZ}",
                    f"SUMMARY:{summary}",
                    f"DESCRIPTION:{description}",
                    "BEGIN:VALARM",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:Напоминание о дедлайне: {summary}",
                    "TRIGGER:-P1D",
                    "END:VALARM",
                    "END:VEVENT",
                ]
            )

        lines.append("END:VCALENDAR")
        return ("\r\n".join(lines) + "\r\n").encode("utf-8")
