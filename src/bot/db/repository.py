from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiosqlite

from src.bot.db.database import init_db

_UNSET: Any = object()
REMINDER_OFFSETS = (7, 3, 1)


@dataclass(frozen=True)
class UserProfile:
    user_id: int
    username: str | None = None
    first_name: str | None = None
    timezone: str = "Europe/Moscow"
    remind_hour: int = 9
    is_active: bool = True
    digest_enabled: bool = True


@dataclass(frozen=True)
class Deadline:
    id: int
    user_id: int
    title: str
    due_date: datetime
    hours: float | None = None
    weight: float | None = None
    status: str = "active"
    completed_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class PendingNotification:
    id: int
    deadline_id: int
    user_id: int
    title: str
    due_date: datetime
    hours: float | None
    weight: float | None
    offset_days: int
    planned_at: datetime
    user_timezone: str


def resolve_timezone(tz_name: str) -> ZoneInfo:
    """Вернуть объект ZoneInfo, откатываясь на Europe/Moscow при ошибке."""
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("Europe/Moscow")


def local_to_utc_naive(local_dt: datetime, tz_name: str) -> datetime:
    """Перевести локальное время пользователя в наивный UTC datetime."""
    tz = resolve_timezone(tz_name)
    aware = local_dt.replace(tzinfo=tz) if local_dt.tzinfo is None else local_dt
    return aware.astimezone(UTC).replace(tzinfo=None)


def compute_planned_utc(
    due_date: datetime,
    offset_days: int,
    tz_name: str,
    remind_hour: int,
) -> datetime:
    """Рассчитать время отправки напоминания в UTC для локальной даты сдачи."""
    target_day = due_date.date() - timedelta(days=offset_days)
    local_dt = datetime(target_day.year, target_day.month, target_day.day, remind_hour, 0)
    return local_to_utc_naive(local_dt, tz_name)


def _row_to_user(row: aiosqlite.Row) -> UserProfile:
    keys = row.keys()
    return UserProfile(
        user_id=row["user_id"],
        username=row["username"],
        first_name=row["first_name"],
        timezone=row["timezone"],
        remind_hour=row["remind_hour"],
        is_active=bool(row["is_active"]),
        digest_enabled=bool(row["digest_enabled"]) if "digest_enabled" in keys else True,
    )


def _row_to_deadline(row: aiosqlite.Row) -> Deadline:
    return Deadline(
        id=row["id"],
        user_id=row["user_id"],
        title=row["title"],
        due_date=datetime.fromisoformat(row["due_date"]),
        hours=row["hours"],
        weight=row["weight"],
        status=row["status"],
        completed_at=(
            datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None
        ),
        created_at=(
            datetime.fromisoformat(row["created_at"]) if row["created_at"] else None
        ),
    )


class DeadlineRepository:
    """Асинхронный репозиторий CRUD-операций для пользователей, дедлайнов и напоминаний."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    @classmethod
    async def from_path(cls, db_path: str | Path) -> "DeadlineRepository":
        conn = await init_db(db_path)
        return cls(conn)

    async def close(self) -> None:
        await self._conn.close()

    async def ensure_user(
        self,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
    ) -> None:
        """Создать или обновить профиль пользователя Telegram."""
        await self._conn.execute(
            """
            INSERT INTO users (user_id, username, first_name)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, users.username),
                first_name = COALESCE(excluded.first_name, users.first_name),
                is_active = 1
            """,
            (user_id, username, first_name),
        )
        await self._conn.commit()

    async def get_user(self, user_id: int) -> UserProfile | None:
        """Получить профиль пользователя по идентификатору."""
        cursor = await self._conn.execute(
            "SELECT * FROM users WHERE user_id = ?",
            (user_id,),
        )
        row = await cursor.fetchone()
        return _row_to_user(row) if row else None

    async def update_user_timezone(
        self,
        user_id: int,
        tz_name: str,
        remind_hour: int | None = None,
    ) -> UserProfile | None:
        """Обновить часовой пояс (и опционально час напоминаний) пользователя."""
        await self.ensure_user(user_id)
        if remind_hour is None:
            await self._conn.execute(
                "UPDATE users SET timezone = ? WHERE user_id = ?",
                (tz_name, user_id),
            )
        else:
            await self._conn.execute(
                "UPDATE users SET timezone = ?, remind_hour = ? WHERE user_id = ?",
                (tz_name, remind_hour, user_id),
            )
        await self._conn.commit()
        return await self.get_user(user_id)

    async def update_user_remind_hour(
        self, user_id: int, remind_hour: int
    ) -> UserProfile | None:
        """Обновить час отправки напоминаний в профиле пользователя."""
        await self.ensure_user(user_id)
        await self._conn.execute(
            "UPDATE users SET remind_hour = ? WHERE user_id = ?",
            (remind_hour, user_id),
        )
        await self._conn.commit()
        return await self.get_user(user_id)

    async def set_user_active(self, user_id: int, is_active: bool) -> None:
        """Включить или отключить рассылку пользователю (например, при блокировке бота)."""
        await self._conn.execute(
            "UPDATE users SET is_active = ? WHERE user_id = ?",
            (1 if is_active else 0, user_id),
        )
        await self._conn.commit()

    async def set_user_digest(self, user_id: int, enabled: bool) -> UserProfile | None:
        """Включить или отключить еженедельный воскресный дайджест."""
        await self.ensure_user(user_id)
        await self._conn.execute(
            "UPDATE users SET digest_enabled = ? WHERE user_id = ?",
            (1 if enabled else 0, user_id),
        )
        await self._conn.commit()
        return await self.get_user(user_id)

    async def list_digest_users(self) -> list[UserProfile]:
        """Вернуть активных пользователей, подписанных на еженедельный дайджест."""
        cursor = await self._conn.execute(
            "SELECT * FROM users WHERE is_active = 1 AND digest_enabled = 1"
        )
        rows = await cursor.fetchall()
        return [_row_to_user(row) for row in rows]

    async def create(
        self,
        user_id: int,
        title: str,
        due_date: datetime,
        hours: float | None = None,
        weight: float | None = None,
    ) -> Deadline:
        """Создать новый дедлайн и вернуть сохранённую запись."""
        await self.ensure_user(user_id)
        cursor = await self._conn.execute(
            """
            INSERT INTO deadlines (user_id, title, due_date, hours, weight)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                title,
                due_date.isoformat(sep=" ", timespec="seconds"),
                hours,
                weight,
            ),
        )
        await self._conn.commit()
        created = await self.get_by_id(cursor.lastrowid)
        assert created is not None
        return created

    async def get_by_id(
        self, deadline_id: int, user_id: int | None = None
    ) -> Deadline | None:
        """Получить дедлайн по идентификатору (с опциональной проверкой владельца)."""
        if user_id is None:
            cursor = await self._conn.execute(
                "SELECT * FROM deadlines WHERE id = ?",
                (deadline_id,),
            )
        else:
            cursor = await self._conn.execute(
                "SELECT * FROM deadlines WHERE id = ? AND user_id = ?",
                (deadline_id, user_id),
            )
        row = await cursor.fetchone()
        return _row_to_deadline(row) if row else None

    async def list_by_user(
        self, user_id: int, status: str | None = "active"
    ) -> list[Deadline]:
        """Вернуть список дедлайнов пользователя, отсортированный по сроку."""
        if status is None:
            cursor = await self._conn.execute(
                "SELECT * FROM deadlines WHERE user_id = ? ORDER BY due_date ASC, id ASC",
                (user_id,),
            )
        else:
            cursor = await self._conn.execute(
                """
                SELECT * FROM deadlines
                WHERE user_id = ? AND status = ?
                ORDER BY due_date ASC, id ASC
                """,
                (user_id, status),
            )
        rows = await cursor.fetchall()
        return [_row_to_deadline(row) for row in rows]

    async def update(
        self,
        deadline_id: int,
        user_id: int,
        *,
        title: str | None = None,
        due_date: datetime | None = None,
        hours: float | None = _UNSET,
        weight: float | None = _UNSET,
    ) -> Deadline | None:
        """Обновить параметры существующего дедлайна пользователя."""
        fields: list[str] = []
        values: list[Any] = []

        if title is not None:
            fields.append("title = ?")
            values.append(title)
        if due_date is not None:
            fields.append("due_date = ?")
            values.append(due_date.isoformat(sep=" ", timespec="seconds"))
        if hours is not _UNSET:
            fields.append("hours = ?")
            values.append(hours)
        if weight is not _UNSET:
            fields.append("weight = ?")
            values.append(weight)

        if not fields:
            return await self.get_by_id(deadline_id, user_id=user_id)

        values.extend([deadline_id, user_id])
        cursor = await self._conn.execute(
            f"UPDATE deadlines SET {', '.join(fields)} WHERE id = ? AND user_id = ?",
            values,
        )
        await self._conn.commit()
        if cursor.rowcount == 0:
            return None
        return await self.get_by_id(deadline_id, user_id=user_id)

    async def delete(self, deadline_id: int, user_id: int) -> bool:
        """Удалить дедлайн пользователя. Возвращает True, если запись удалена."""
        cursor = await self._conn.execute(
            "DELETE FROM deadlines WHERE id = ? AND user_id = ?",
            (deadline_id, user_id),
        )
        await self._conn.commit()
        return cursor.rowcount > 0

    async def mark_done(
        self,
        deadline_id: int,
        user_id: int,
        completed_at: datetime | None = None,
    ) -> Deadline | None:
        """Отметить дедлайн выполненным и отменить ожидающие напоминания."""
        done_ts = (completed_at or datetime.now()).isoformat(
            sep=" ", timespec="seconds"
        )
        cursor = await self._conn.execute(
            """
            UPDATE deadlines
            SET status = 'completed', completed_at = ?
            WHERE id = ? AND user_id = ? AND status = 'active'
            """,
            (done_ts, deadline_id, user_id),
        )
        if cursor.rowcount == 0:
            await self._conn.rollback()
            return None

        await self._conn.execute(
            """
            UPDATE notifications
            SET status = 'cancelled'
            WHERE deadline_id = ? AND status = 'pending'
            """,
            (deadline_id,),
        )
        await self._conn.commit()
        return await self.get_by_id(deadline_id, user_id=user_id)

    async def schedule_notifications_for_deadline(
        self,
        deadline: Deadline,
        *,
        tz_name: str | None = None,
        remind_hour: int | None = None,
        now_utc: datetime | None = None,
    ) -> int:
        """Пересчитать и сохранить будущие напоминания (7/3/1 дн.) для дедлайна."""
        if deadline.status != "active":
            return 0

        if tz_name is None or remind_hour is None:
            profile = await self.get_user(deadline.user_id)
            tz_name = tz_name or (profile.timezone if profile else "Europe/Moscow")
            remind_hour = remind_hour if remind_hour is not None else (
                profile.remind_hour if profile else 9
            )

        await self._conn.execute(
            "DELETE FROM notifications WHERE deadline_id = ? AND status = 'pending'",
            (deadline.id,),
        )

        ref_utc = now_utc or datetime.now(UTC).replace(tzinfo=None)
        due_utc = local_to_utc_naive(deadline.due_date, tz_name)
        inserted = 0

        for offset in REMINDER_OFFSETS:
            planned_utc = compute_planned_utc(
                deadline.due_date, offset, tz_name, remind_hour
            )
            if planned_utc <= ref_utc or planned_utc >= due_utc:
                continue
            cursor = await self._conn.execute(
                """
                INSERT OR IGNORE INTO notifications
                    (deadline_id, offset_days, planned_at, status)
                VALUES (?, ?, ?, 'pending')
                """,
                (
                    deadline.id,
                    offset,
                    planned_utc.isoformat(sep=" ", timespec="seconds"),
                ),
            )
            inserted += cursor.rowcount

        await self._conn.commit()
        return inserted

    async def recalculate_user_notifications(
        self,
        user_id: int,
        *,
        now_utc: datetime | None = None,
    ) -> int:
        """Пересчитать ожидающие напоминания для всех активных дедлайнов пользователя."""
        profile = await self.get_user(user_id)
        if profile is None:
            return 0
        deadlines = await self.list_by_user(user_id, status="active")
        total = 0
        for dl in deadlines:
            total += await self.schedule_notifications_for_deadline(
                dl,
                tz_name=profile.timezone,
                remind_hour=profile.remind_hour,
                now_utc=now_utc,
            )
        return total

    async def list_due_notifications(
        self, now_utc: datetime | None = None
    ) -> list[PendingNotification]:
        """Получить все ожидающие напоминания, время которых уже наступило."""
        ref_utc = now_utc or datetime.now(UTC).replace(tzinfo=None)
        ref_str = ref_utc.isoformat(sep=" ", timespec="seconds")
        cursor = await self._conn.execute(
            """
            SELECT
                n.id AS notification_id,
                n.deadline_id,
                n.offset_days,
                n.planned_at,
                d.user_id,
                d.title,
                d.due_date,
                d.hours,
                d.weight,
                u.timezone
            FROM notifications n
            JOIN deadlines d ON d.id = n.deadline_id
            JOIN users u ON u.user_id = d.user_id
            WHERE n.status = 'pending'
              AND n.planned_at <= ?
              AND d.status = 'active'
              AND u.is_active = 1
            ORDER BY n.planned_at ASC, n.id ASC
            """,
            (ref_str,),
        )
        rows = await cursor.fetchall()
        result: list[PendingNotification] = []
        for row in rows:
            due_dt = datetime.fromisoformat(row["due_date"])
            due_utc = local_to_utc_naive(due_dt, row["timezone"])
            if ref_utc >= due_utc:
                await self.mark_notification_status(row["notification_id"], "cancelled")
                continue
            result.append(
                PendingNotification(
                    id=row["notification_id"],
                    deadline_id=row["deadline_id"],
                    user_id=row["user_id"],
                    title=row["title"],
                    due_date=due_dt,
                    hours=row["hours"],
                    weight=row["weight"],
                    offset_days=row["offset_days"],
                    planned_at=datetime.fromisoformat(row["planned_at"]),
                    user_timezone=row["timezone"],
                )
            )
        return result

    async def mark_notification_status(
        self,
        notification_id: int,
        status: str,
        *,
        sent_at: datetime | None = None,
    ) -> bool:
        """Зафиксировать статус напоминания (sent/cancelled/failed) для защиты от дублей."""
        if status == "sent":
            ts = (sent_at or datetime.now(UTC).replace(tzinfo=None)).isoformat(
                sep=" ", timespec="seconds"
            )
            cursor = await self._conn.execute(
                """
                UPDATE notifications
                SET status = 'sent', sent_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (ts, notification_id),
            )
        else:
            cursor = await self._conn.execute(
                "UPDATE notifications SET status = ? WHERE id = ? AND status = 'pending'",
                (status, notification_id),
            )
        await self._conn.commit()
        return cursor.rowcount > 0

    async def reschedule_notification(
        self, notification_id: int, new_planned_at_utc: datetime
    ) -> bool:
        """Перенести время напоминания (для функции «Напомнить позже»)."""
        cursor = await self._conn.execute(
            """
            UPDATE notifications
            SET status = 'pending', planned_at = ?, sent_at = NULL
            WHERE id = ?
            """,
            (new_planned_at_utc.isoformat(sep=" ", timespec="seconds"), notification_id),
        )
        await self._conn.commit()
        return cursor.rowcount > 0
