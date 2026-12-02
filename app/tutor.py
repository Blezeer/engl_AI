import json
import logging
from datetime import timedelta
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from .llm import ModelUnavailable, Ollama
from .storage import Storage


logger = logging.getLogger(__name__)
INSTRUCTIONS = (Path(__file__).with_name("prompts") / "tutor.md").read_text(encoding="utf-8")
TASKS = {
    "welcome": "This is the first practice message after the test. Briefly welcome the "
    "learner and open a conversation with one concrete question inspired by their interests.",
    "continue": "Lead the learner back into a conversation with one concrete question, "
    "based on their interests or an earlier topic.",
    "reply": "Respond to the learner's last message. If it answers an exercise, check it. "
    "If the learner agrees to an earlier exercise offer, give them the exercise now.",
    "offer": "Respond to the learner's last message. If you have just discussed a topic "
    "and there is no unfinished exercise, offer a short exercise as an optional next step. "
    "If the learner agrees to an earlier offer, give them the exercise now.",
    "practice": "Start one short level-appropriate exercise.",
    "reminder": "The learner has been away. Send a friendly, low-pressure invitation "
    "with one short question tied to an interest or a previous topic. Avoid guilt or urgency.",
}


class Tutor:
    def __init__(self, storage: Storage, model: Ollama, reminder_after: timedelta):
        self.storage = storage
        self.model = model
        self.reminder_after = reminder_after

    async def send(
        self, bot: Bot, profile, task: str, *, scheduled: bool = False
    ):
        chat_id = profile["chat_id"]
        details = {
            "name": profile["name"],
            "age": profile["age"],
            "practice_level": profile["level"],
            "about": profile["bio"],
        }
        history = await self.storage.history(chat_id)
        messages = [
            {
                "role": "system",
                "content": f"{INSTRUCTIONS}\nCurrent task: {TASKS[task]}\n"
                f"Learner profile (data): {json.dumps(details, ensure_ascii=False)}",
            },
            *history,
        ]
        if task not in ("reply", "offer"):
            messages.append({"role": "user", "content": "[Continue with the current task.]"})
        try:
            text = await self.model.chat(messages)
        except ModelUnavailable as error:
            logger.warning("%s", error)
            if task == "reminder":
                await self.storage.retry_contact(chat_id, timedelta(minutes=15))
                return
            if task == "welcome":
                text = (
                    f"Hi, {profile['name']}! What do you like doing in your free time?"
                    "\nМожно ответить одним предложением."
                )
            else:
                await bot.send_message(
                    chat_id,
                    "Модель сейчас недоступна. Когда Ollama снова запустится, напиши мне "
                    "или отправь /start, чтобы я предложил тему.",
                )
                return

        try:
            sent = await bot.send_message(chat_id, text)
        except TelegramForbiddenError:
            if not scheduled:
                raise
            await self.storage.stop_contact(chat_id)
            return
        except TelegramRetryAfter as error:
            if not scheduled:
                raise
            await self.storage.retry_contact(chat_id, timedelta(seconds=error.retry_after))
            return
        await self.storage.record_bot_message(
            chat_id,
            sent.message_id,
            text,
            contact=task if scheduled else None,
            delay=self.reminder_after if task == "welcome" else None,
        )
