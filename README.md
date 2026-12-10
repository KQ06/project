# DeadlineBot - Telegram-бот для контроля учебных дедлайнов и учебной нагрузки

## Функции
- Ввод дедлайнов командами и через диалоговые кнопки.
- Автоматические напоминания за 7, 3 и 1 день до срока.
- Расчёт приоритета задач по формуле: срок, объём, вес в оценке.
- Недельная статистика выполнения (процент закрытых задач).
- Групповой режим: общий календарь дедлайнов для студенческой группы.
- Экспорт расписания в формат .ics.

---

## Документация
Wiki проекта: [перейти в Wiki](https://github.com/KQ06/project/wiki)

Страницы:
- [Home](https://github.com/KQ06/project/wiki/Home) — титульная страница и навигация
- [Backlog](https://github.com/KQ06/project/wiki/Backlog) — бэклог и приоритизация MoSCoW
- [Estimation](https://github.com/KQ06/project/wiki/Estimation) — оценка задач (Planning Poker, PERT), расписание и критический путь
- [Development](https://github.com/KQ06/project/wiki/Development) — процессы разработки, роли и доска
- [Requirements](https://github.com/KQ06/project/wiki/Requirements) — функциональные требования и use cases

---

## Что умеет продукт сейчас

Статус: реализованы задачи **MVP (`B-01`–`B-15`)**, **Release 1.0 (`B-16`–`B-21`)** и модель групп в БД (**`B-22`**):
- **B-01 (WBS 1.1.1):** Каркас приложения на `aiogram 3`, точка входа `src/bot/main.py`, диспетчер и жизненный цикл.
- **B-02 (WBS 1.1.2):** Конфигурация через `.env` и валидация настроек (`src/bot/config.py`).
- **B-03 (WBS 1.1.3):** Команды `/start` (приветствие и регистрация пользователя) и `/help` (справочник команд) в `src/bot/handlers/base.py`.
- **B-04, B-22 (WBS 1.2.1, 3.1.1):** Схема базы данных SQLite и миграции (`src/bot/db/schema.sql`, `src/bot/db/database.py`): таблицы `users`, `deadlines`, `notifications`, `groups`, `group_members`, `group_deadlines`, внешние ключи и индексы.
- **B-05 (WBS 1.2.2):** Асинхронный репозиторий `DeadlineRepository` на `aiosqlite` (`src/bot/db/repository.py`) с CRUD-операциями, расписанием напоминаний и профилем пользователя.
- **B-06, B-07 (WBS 1.3.1, 1.3.2):** Команда `/add` одной строкой и пошаговый FSM-диалог с кнопками быстрого выбора срока (`Сегодня`, `Завтра`, `Через неделю`) в `src/bot/parsing.py`, `src/bot/handlers/add.py`.
- **B-08 (WBS 1.3.3):** Команда `/list` (`src/bot/handlers/list.py`) с выводом активных дедлайнов, расчётом оставшегося времени и inline-пагинацией при `> 10` задач.
- **B-09, B-10 (WBS 1.3.4, 1.3.5):** Команды `/done <id>` (и кнопка «✅ Выполнено»), `/edit <id>` и `/delete <id>` с подтверждением (`src/bot/handlers/manage.py`).
- **B-11, B-12, B-13 (WBS 1.4.1–1.4.3):** Планировщик `APScheduler` (`src/bot/services/scheduler.py`), сервис напоминаний за 7/3/1 день с журналом и защитой от дублей (`src/bot/services/reminders.py`), настройка часового пояса и времени напоминаний `/timezone` (`src/bot/handlers/timezone.py`).
- **B-16, B-17 (WBS 2.1.1, 2.1.2):** Расчёт приоритета `PriorityService` (`src/bot/services/priority.py`) и команда `/top` (`src/bot/handlers/analytics.py`).
- **B-18, B-19 (WBS 2.2.1, 2.2.2):** Недельная статистика `StatsService` (`src/bot/services/stats.py`), команда `/stats` и отключаемый воскресный дайджест.
- **B-20, B-21 (WBS 2.3.1, 2.3.2):** Генерация календаря RFC 5545 `IcsExportService` (`src/bot/services/ics_export.py`) и команда `/export` (`deadlines.ics`).
- **B-14, B-15 (WBS 1.5.1, 1.5.2):** 52 модульных теста в каталоге `tests/` (покрытие `> 85%`) и CI-проверка `ruff` + `pytest` в `.github/workflows/ci.yml`.

---

## Установка и запуск

1. Склонировать репозиторий и перейти в директорию:
```bash
git clone https://github.com/KQ06/project.git
cd project
```

2. Установить зависимости:
```bash
pip install -r requirements.txt
```

3. Настроить переменные окружения:
```bash
cp .env.example .env
# Укажите ваш BOT_TOKEN в файле .env
```

4. Запустить бота:
```bash
python -m src.bot.main
```

5. Запустить тесты:
```bash
python -m pytest
```

---

## Definition of Done

Задача считается готовой, когда:
1. Код слит в `main` через Pull Request и получил ревью минимум одного участника;
2. Автотесты проходят (`python -m pytest`);
3. Бот запускается локально без ошибок;
4. Секреты не попали в репозиторий;
5. README и Wiki обновлены;
6. Задача закрыта, статус на доске — Done.

Подробности процесса: [Development](https://github.com/KQ06/project/wiki/Development), команда: [Team](https://github.com/KQ06/project/wiki/Team), оценки: [Estimation](https://github.com/KQ06/project/wiki/Estimation).
