from dataclasses import dataclass
from datetime import datetime

from src.bot.db.repository import Deadline

URGENCY_HORIZON_DAYS = 14.0
MAX_VOLUME_HOURS = 20.0
DEFAULT_COMPONENT = 0.5
W_URGENCY = 0.5
W_VOLUME = 0.25
W_WEIGHT = 0.25


@dataclass(frozen=True)
class PriorityResult:
    deadline: Deadline
    score: int
    level: str
    emoji: str
    label: str


class PriorityService:
    """Сервис динамического расчёта приоритета дедлайнов в шкале 0–100."""

    @staticmethod
    def calculate(
        deadline: Deadline, now: datetime | None = None
    ) -> PriorityResult:
        """Вычислить приоритет по срочности, объёму и весу в оценке."""
        ref = now or datetime.now()
        days_left = (deadline.due_date - ref).total_seconds() / 86400.0
        if days_left <= 0:
            urgency = 1.0
        else:
            urgency = 1.0 - min(days_left, URGENCY_HORIZON_DAYS) / URGENCY_HORIZON_DAYS

        volume = (
            min(max(deadline.hours, 0.0), MAX_VOLUME_HOURS) / MAX_VOLUME_HOURS
            if deadline.hours is not None
            else DEFAULT_COMPONENT
        )
        weight = (
            min(max(deadline.weight, 0.0), 100.0) / 100.0
            if deadline.weight is not None
            else DEFAULT_COMPONENT
        )

        raw_score = 100.0 * (
            W_URGENCY * urgency + W_VOLUME * volume + W_WEIGHT * weight
        )
        score = max(0, min(100, round(raw_score)))

        if score >= 70:
            level, emoji, label = "high", "🔴", "высокий"
        elif score >= 40:
            level, emoji, label = "medium", "🟡", "средний"
        else:
            level, emoji, label = "low", "🟢", "низкий"

        return PriorityResult(
            deadline=deadline,
            score=score,
            level=level,
            emoji=emoji,
            label=label,
        )

    @classmethod
    def rank(
        cls,
        deadlines: list[Deadline],
        *,
        now: datetime | None = None,
        limit: int | None = 5,
    ) -> list[PriorityResult]:
        """Отсортировать активные дедлайны по убыванию приоритета и срочности."""
        ref = now or datetime.now()
        results = [
            cls.calculate(d, now=ref) for d in deadlines if d.status == "active"
        ]
        results.sort(
            key=lambda item: (-item.score, item.deadline.due_date, item.deadline.id)
        )
        return results[:limit] if limit is not None else results
