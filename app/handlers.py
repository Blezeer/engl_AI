import asyncio
from weakref import WeakValueDictionary

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from .placement import BLOCK_SIZE, LEVELS, grade_answer, load_questions
from .storage import Storage
from .tutor import Tutor


router = Router()
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

QUESTIONS = load_questions()
PROFILE_PROMPTS = {
    "name": "Привет! Я Engl AI. Давай познакомимся. Как к тебе обращаться?",
    "age": "Сколько тебе лет? Напиши возраст числом.",
    "bio": "Расскажи о себе в нескольких предложениях. Чем увлекаешься? Какие темы "
    "хочешь обсуждать на английском? Можно ответить по-русски. "
    "Контакты и адрес указывать не нужно.",
}


class ChatLocks:
    def __init__(self):
        self.locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    def __getitem__(self, chat_id: int) -> asyncio.Lock:
        return self.locks.setdefault(chat_id, asyncio.Lock())


def buttons(*entries: tuple[str, str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=data)] for label, data in entries
        ]
    )


async def show_step(bot: Bot, profile):
    chat_id = profile["chat_id"]
    stage = profile["stage"]
    key = profile["profile_key"]
    if stage == "test_ready":
        await bot.send_message(
            chat_id,
            "Теперь пройдём короткий тест. Начнём с A1 и будем усложнять вопросы. "
            "По результату я подберу сложность диалога.",
            reply_markup=buttons(("Пройти тест", f"test:{key}")),
        )
    elif stage == "test":
        position = profile["test_position"]
        question = QUESTIONS[position]
        level = LEVELS[position // BLOCK_SIZE]
        number = position % BLOCK_SIZE + 1
        choices = [
            (f"{index + 1}. {option}", f"answer:{key}:{position}:{index}")
            for index, option in enumerate(question.options)
        ]
        await bot.send_message(
            chat_id,
            f"{level} · {number}/{BLOCK_SIZE}\n\n{question.prompt}",
            reply_markup=buttons(*choices),
        )
    elif stage in PROFILE_PROMPTS:
        await bot.send_message(chat_id, PROFILE_PROMPTS[stage])


@router.message(CommandStart())
async def start(message: Message, bot: Bot, storage: Storage, tutor: Tutor, locks: ChatLocks):
    chat_id = message.chat.id
    async with locks[chat_id]:
        profile = await storage.start_profile(chat_id)
        if profile["stage"] != "active":
            await show_step(bot, profile)
        elif profile["contact_kind"] == "welcome":
            await tutor.send(bot, profile, "welcome", scheduled=True)
        else:
            await storage.touch(chat_id, tutor.reminder_after)
            await tutor.send(bot, profile, "continue")


@router.callback_query(F.data.startswith("test:"))
async def start_test(callback: CallbackQuery, bot: Bot, storage: Storage, locks: ChatLocks):
    chat_id = callback.message.chat.id
    async with locks[chat_id]:
        profile = await storage.profile(chat_id)
        if (
            profile is None
            or profile["stage"] != "test_ready"
            or callback.data != f"test:{profile['profile_key']}"
        ):
            await callback.answer("Кнопка устарела. Отправь /start, чтобы продолжить.")
            return
        await storage.start_test(chat_id)
        await callback.answer()
        await show_step(bot, await storage.profile(chat_id))


@router.callback_query(F.data.startswith("answer:"))
async def answer_test(
    callback: CallbackQuery, bot: Bot, storage: Storage, tutor: Tutor, locks: ChatLocks
):
    chat_id = callback.message.chat.id
    async with locks[chat_id]:
        profile = await storage.profile(chat_id)
        if profile is not None and profile["stage"] == "test":
            position = profile["test_position"]
            question = QUESTIONS[position]
            prefix = f"answer:{profile['profile_key']}:{position}:"
            valid = [f"{prefix}{i}" for i in range(len(question.options))]
            if callback.data in valid:
                choice = valid.index(callback.data)
                result = grade_answer(position, profile["test_score"], choice == question.answer)
                await storage.save_answer(chat_id, result)
                await callback.answer()
                profile = await storage.profile(chat_id)
                if result.level is None:
                    await show_step(bot, profile)
                else:
                    if result.passed_a1:
                        feedback = f"Примерный уровень по короткому тесту — {result.level}."
                    else:
                        feedback = "Тест пока не подтвердил A1. Начнём с простых вопросов A1."
                    await bot.send_message(
                        chat_id,
                        f"{feedback}\nЯ начну разговор и могу прислать одно приглашение "
                        "после паузы. Его можно отключить командой /pause.",
                    )
                    await tutor.send(bot, profile, "welcome", scheduled=True)
                return
        await callback.answer("Ответ уже учтён или вопрос устарел. Продолжить можно через /start.")


@router.message(Command("pause", "resume"))
async def reminders(message: Message, command, storage: Storage, tutor: Tutor, locks: ChatLocks):
    enabled = command.command == "resume"
    chat_id = message.chat.id
    async with locks[chat_id]:
        if await storage.profile(chat_id) is None:
            await message.answer("Сначала отправь /start.")
            return
        await storage.set_reminders(chat_id, enabled, tutor.reminder_after)
        reply = "Напоминания включены." if enabled else "Напоминания отключены. Включить — /resume."
        await message.answer(reply)


@router.message(Command("practice"))
async def practice(message: Message, bot: Bot, storage: Storage, tutor: Tutor, locks: ChatLocks):
    chat_id = message.chat.id
    async with locks[chat_id]:
        profile = await storage.profile(chat_id)
        if profile is None or profile["stage"] != "active":
            await message.answer("Сначала пройди регистрацию и тест через /start.")
            return
        if profile["contact_kind"] == "welcome":
            await tutor.send(bot, profile, "welcome", scheduled=True)
        await storage.touch(chat_id, tutor.reminder_after)
        await tutor.send(bot, profile, "practice")


@router.message(Command("reset"))
async def ask_reset(message: Message, storage: Storage, locks: ChatLocks):
    chat_id = message.chat.id
    async with locks[chat_id]:
        profile = await storage.profile(chat_id)
        if profile is None:
            await message.answer("Профиль ещё не создан. Чтобы начать, отправь /start.")
            return
        await message.answer(
            "Удалить профиль, результат теста и историю из базы бота?",
            reply_markup=buttons(("Удалить данные", f"reset:{profile['profile_key']}")),
        )


@router.callback_query(F.data.startswith("reset:"))
async def reset(callback: CallbackQuery, bot: Bot, storage: Storage, locks: ChatLocks):
    chat_id = callback.message.chat.id
    async with locks[chat_id]:
        profile = await storage.profile(chat_id)
        if profile is None or callback.data != f"reset:{profile['profile_key']}":
            await callback.answer("Кнопка устарела.")
            return
        await storage.delete_profile(chat_id)
        await callback.answer()
        await bot.send_message(chat_id, "Данные удалены из базы бота. Начать заново — /start.")


@router.message(F.text)
async def receive_text(message: Message, bot: Bot, storage: Storage, tutor: Tutor, locks: ChatLocks):
    chat_id = message.chat.id
    text = message.text.strip()
    if text.startswith("/"):
        await message.answer("Команды: /start, /practice, /pause, /resume, /reset.")
        return
    if not text or "\x00" in text:
        await message.answer("Напиши обычное текстовое сообщение.")
        return
    async with locks[chat_id]:
        profile = await storage.profile(chat_id)
        if profile is None:
            await message.answer("Чтобы познакомиться и начать практику, отправь /start.")
            return
        last_profile_message_id = profile["last_profile_message_id"]
        if last_profile_message_id is not None and message.message_id <= last_profile_message_id:
            return
        stage = profile["stage"]
        if stage == "name":
            if len(text) > 60 or len(text.splitlines()) != 1:
                await message.answer("Введи имя или ник в одну строку, до 60 символов.")
                return
            await storage.save_name(chat_id, text, message.message_id)
        elif stage == "age":
            if len(text) > 3 or not text.isdecimal() or not 1 <= int(text) <= 120:
                await message.answer("Напиши возраст целым числом от 1 до 120.")
                return
            await storage.save_age(chat_id, int(text), message.message_id)
        elif stage == "bio":
            if not 5 <= len(text) <= 1000:
                await message.answer("Расскажи немного о себе, от 5 до 1000 символов.")
                return
            await storage.save_bio(chat_id, text, message.message_id)
        elif stage == "active":
            if len(text) > 1500:
                await message.answer("Для диалога напиши сообщение до 1500 символов.")
                return
            turns = await storage.record_user_message(
                chat_id, message.message_id, text, tutor.reminder_after
            )
            if turns is not None:
                task = "offer" if turns % 5 == 0 else "reply"
                await tutor.send(bot, profile, task)
            return
        await show_step(bot, await storage.profile(chat_id))


@router.message()
async def unsupported(message: Message):
    await message.answer("Пока я отвечаю на текст. Чтобы продолжить, напиши сообщение или /start.")

