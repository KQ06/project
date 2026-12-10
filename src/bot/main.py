import asyncio
import logging
import os
import sys
from importlib import import_module

from aiogram import Bot, Dispatcher

from src.bot.config import ConfigError, load_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("src.bot.main")

HANDLER_MODULES = (
    "src.bot.handlers.base",
    "src.bot.handlers.add",
    "src.bot.handlers.list",
    "src.bot.handlers.manage",
    "src.bot.handlers.timezone",
    "src.bot.handlers.analytics",
)


def create_dispatcher(repo=None) -> Dispatcher:
    """Создание и настройка диспетчера с подключением роутеров."""
    dp = Dispatcher()
    if repo is not None:
        dp["repo"] = repo

    for module_path in HANDLER_MODULES:
        try:
            module = import_module(module_path)
            router = module.router
            router._parent_router = None
            dp.include_router(router)
        except (ImportError, AttributeError) as exc:
            logger.debug("Router %s not loaded: %s", module_path, exc)

    return dp


async def main(
    bot: Bot | None = None,
    dp: Dispatcher | None = None,
    skip_polling: bool = False,
) -> None:
    """Точка входа запуска бота."""
    try:
        settings = load_settings()
        logging.getLogger().setLevel(settings.log_level)
    except ConfigError as exc:
        logger.warning("Конфигурация не загружена: %s", exc)
        settings = None

    logger.info("Bot started")

    # В тестах или при явном флаге завершаем работу после инициализации
    if (bot is None or dp is None) and (
        skip_polling
        or os.getenv("SKIP_POLLING") == "1"
        or "PYTEST_CURRENT_TEST" in os.environ
        or "--dry-run" in sys.argv
    ):
        return

    if bot is None:
        if not settings or not settings.bot_token:
            logger.warning(
                "BOT_TOKEN не задан в переменных окружения или .env. "
                "Укажите BOT_TOKEN для подключения к Telegram API."
            )
            return
        bot = Bot(token=settings.bot_token)

    repo = None
    scheduler = None
    if dp is None:
        if settings is not None:
            from src.bot.db.repository import DeadlineRepository
            from src.bot.services.reminders import ReminderService
            from src.bot.services.scheduler import create_scheduler
            from src.bot.services.stats import send_weekly_digests

            repo = await DeadlineRepository.from_path(settings.db_path)
            reminder_service = ReminderService(bot=bot, repo=repo)
            scheduler = create_scheduler(
                reminder_service,
                digest_callback=lambda: send_weekly_digests(bot=bot, repo=repo),
            )
            scheduler.start()
        dp = create_dispatcher(repo=repo)

    try:
        await dp.start_polling(bot)
    except Exception as exc:
        logger.error("Ошибка при работе бота: %s", exc)
        raise
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        if repo is not None:
            await repo.close()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped")
