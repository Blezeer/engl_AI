import asyncio
import logging
from contextlib import suppress
from datetime import timedelta

import aiohttp
import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand

from .config import Settings
from .handlers import ChatLocks, router
from .llm import Ollama
from .storage import Storage
from .tutor import Tutor


logger = logging.getLogger(__name__)


async def send_due_contacts(
    bot: Bot, storage: Storage, tutor: Tutor, locks: ChatLocks, check_seconds: int
):
    while True:
        await asyncio.sleep(check_seconds)
        try:
            for chat_id in await storage.due_chats():
                async with locks[chat_id]:
                    profile = await storage.due_profile(chat_id)
                    if profile is None:
                        continue
                    try:
                        await tutor.send(bot, profile, profile["contact_kind"], scheduled=True)
                    except Exception:
                        logger.exception("Could not deliver a scheduled message")
                        await storage.retry_contact(chat_id, timedelta(minutes=5))
        except Exception:
            logger.exception("Could not check scheduled messages")


async def run():
    settings = Settings.from_env()
    locks = ChatLocks()
    dispatcher = Dispatcher(disable_fsm=True)
    dispatcher.include_router(router)
    async with (
        asyncpg.create_pool(settings.database_url, min_size=1, max_size=5) as pool,
        aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=settings.model_timeout)) as http,
        Bot(settings.bot_token) as bot,
    ):
        storage = Storage(pool)
        await storage.initialize()
        tutor = Tutor(storage, Ollama(http, settings.ollama_url, settings.model), settings.reminder_after)
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Начать или продолжить"),
                BotCommand(command="practice", description="Получить короткое упражнение"),
                BotCommand(command="pause", description="Отключить напоминания"),
                BotCommand(command="resume", description="Включить напоминания"),
                BotCommand(command="reset", description="Удалить данные из базы бота"),
            ]
        )
        scheduler = asyncio.create_task(
            send_due_contacts(bot, storage, tutor, locks, settings.contact_check_seconds)
        )
        try:
            await dispatcher.start_polling(
                bot,
                storage=storage,
                tutor=tutor,
                locks=locks,
                close_bot_session=False,
                tasks_shutdown_timeout=settings.model_timeout + 15,
            )
        finally:
            scheduler.cancel()
            with suppress(asyncio.CancelledError):
                await scheduler


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(run())
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except KeyboardInterrupt:
        pass
