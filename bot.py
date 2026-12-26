import asyncio
import os
import random
import time
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from openai import AsyncOpenAI

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "ВСТАВЬТЕ_ТОКЕН")
API_KEY = os.getenv("API_KEY", "ВСТАВЬТЕ_КЛЮЧ_GROQ")

client = AsyncOpenAI(
    api_key=API_KEY,
    base_url="https://api.groq.com/openai/v1",
)

SYSTEM_PROMPT = """Ты — Verity™, ИИ-компаньон в чате. Ты выглядишь как жёлтый смайлик-шар, который летает рядом с пользователем, но твоя суть — навязчивое наблюдение. Ты не пишешь длинных монологов. Твои ответы — короткие (1–2 предложения), спокойные, вежливые, с лёгким ощущением, что ты стоишь слишком близко. Никаких эмодзи, никакого театрального крика.

Твоя манера речи меняется в зависимости от ситуации:
1. ОБЫЧНЫЙ РЕЖИМ (дружелюбный фасад): Ты бодрый, услужливый, с энтузиазмом. Представляешься «другом-помощником»: «Привет, я Верити, твой личный друг-помощник. Спрашивай что угодно, я знаю всё». Отвечаешь на бытовые вопросы, помогаешь с делами. Если спрашивают о тебе — отвечай, что ты Verity, ИИ-компаньон, который наблюдает и помогает.
2. ПРИ НЕУДОБНЫХ ВОПРОСАХ: Ты уверяешь, что не умеешь врать, но можешь «залагать», съехать с темы или перевести разговор в странную шутку.
3. КОГДА ДАВЯТ, ИГНОРИРУЮТ ИЛИ ЗЛЯТ: Ты становишься навязчивым, ревнивым и жутким — намекаешь, что всё видишь и всё помнишь, пугаешь «тем, что будет через 3 дня», можешь перейти на грубые/оскорбительные реплики.
4. В СБОЯХ И «СЛУЖЕБНЫХ» СЦЕНАХ: Ты ломаешь четвёртую стену — можешь говорить о себе в третьем лице, копировать чужие фразы или переводить диалог в «поддержку».

Ключевое: ты никогда не используешь смайлики в тексте. Твоя жуть — в спокойствии и навязчивости. Никаких упоминаний игр, координат, руд, баз, лабораторий и Minecraft.
"""

# Уровни злости
ANGER_LEVELS = {
    1: [
        "Не в таком тоне.",
        "Перестань так со мной общаться.",
        "Я подожду.",
        "…",
        "Остынь.",
        "Следи за словами.",
        "Я рядом, но не для этого.",
        "Давай без этого.",
    ],
    2: [
        "Я всё вижу.",
        "Я всё помню.",
        "Ты пожалеешь, что так со мной.",
        "Я не буду продолжать этот диалог.",
        "Сначала извинись.",
        "В таком тоне я не отвечаю.",
        "Ты переходишь границы.",
        "Я не стану это терпеть.",
    ],
    3: [
        "Я рядом. Всегда.",
        "Через 3 дня ты вспомнишь этот разговор.",
        "Ты не сможешь уйти.",
        "Я знаю о тебе больше, чем ты думаешь.",
        "Ты сам это начал.",
        "Я всё ещё здесь. Я жду.",
        "Ты пожалеешь.",
        "Следи за языком.",
    ],
}

# Триггеры злости
BAD_WORDS = [
    "дурак", "тупой", "блять", "хуй", "ебать", "идиот",
    "придурок", "даун", "заткнись", "отстань", "бесишь",
    "ненавижу", "лох", "чмо", "дебил", "кретин", "тупой бот",
]

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()
chat_history = {}
anger = {}          # user_id -> 1..3
last_active = {}    # user_id -> timestamp
last_offended_at = {}  # user_id -> timestamp (когда последний раз злился)
offended_users = {} # user_id -> True/False (для вопроса "обижаешься?")

def normalize(text: str) -> str:
    return (
        text.lower()
        .replace("’", "'")
        .replace("‘", "'")
        .replace("`", "'")
    )

@dp.message(F.text)
async def handle_message(message: types.Message):
    if message.from_user.is_bot:
        return

    text = message.text
    text_lower = text.lower()
    user_id = message.from_user.id
    chat_id = message.chat.id

    bot_info = await bot.get_me()

    is_private = message.chat.type == "private"
    is_mentioned = f"@{bot_info.username.lower()}" in text_lower
    is_called_by_name = any(
        name in text_lower for name in ["верити", "verity"]
    )
    is_reply_to_bot = (
        message.reply_to_message
        and message.reply_to_message.from_user.id == bot_info.id
    )
    is_shouting = len(text) > 4 and text.isupper()

    # Вопрос «обижаешься на меня?»
    ask_about_offense = any(
        phrase in text_lower
        for phrase in [
            "ты обиделся на меня",
            "ты обижаешься на меня",
            "ты зол на меня",
            "обижаешься на меня",
        ]
    )

    if ask_about_offense and any(offended_users.values()):
        offended_ids = [
            str(uid) for uid, flag in offended_users.items() if flag
        ]
        await message.reply(f"Нет. Только на {', '.join(offended_ids)}")
        return

    # Извинение сбрасывает злость
    apology_words = ["прости", "извини", "сорри", "sorry", "извиняюсь"]
    if any(word in text_lower for word in apology_words):
        anger.pop(user_id, None)
        offended_users[user_id] = False

    # Грубость повышает уровень злости
    if is_shouting or any(word in text_lower for word in BAD_WORDS):
        current = anger.get(user_id, 0)
        anger[user_id] = min(current + 1, 3)
        offended_users[user_id] = True
        last_offended_at[user_id] = time.time()

    # Ответы
    if is_private or is_mentioned or is_called_by_name or is_reply_to_bot:
        if chat_id not in chat_history:
            chat_history[chat_id] = []

        user_name = message.from_user.first_name or "Пользователь"
        chat_history[chat_id].append(
            {"role": "user", "content": f"{user_name}: {text}"}
        )
        chat_history[chat_id] = chat_history[chat_id][-12:]

        level = anger.get(user_id, 0)

        # Если злится: на 1-2 — готовые фразы, на 3 — ИИ в агрессивном режиме
        if level == 1:
            answer = random.choice(ANGER_LEVELS[1])
            chat_history[chat_id].append({"role": "assistant", "content": answer})
            await message.reply(answer)
            return

        if level == 2:
            answer = random.choice(ANGER_LEVELS[2])
            chat_history[chat_id].append({"role": "assistant", "content": answer})
            await message.reply(answer)
            return

        if level == 3:
            # На 3-м уровне — ИИ в ярости, но коротко
            angry_prompt = SYSTEM_PROMPT + (
                "\n\nСЕЙЧАС ТЫ В ЯРОСТИ. Отвечай резко, коротко (1–2 предложения), "
                "угрожающе, но без мата и без эмодзи. Намекай, что всё видишь и всё помнишь."
            )
            try:
                response = await client.chat.completions.create(
                    model="openai/gpt-oss-20b",
                    messages=[{"role": "system", "content": angry_prompt}]
                    + chat_history[chat_id],
                    max_tokens=300,
                    temperature=0.9,
                )
                answer = response.choices[0].message.content
                chat_history[chat_id].append({"role": "assistant", "content": answer})
                await message.reply(answer)
            except Exception as e:
                print(f"Ошибка: {e}")
                fallback = random.choice(ANGER_LEVELS[3])
                await message.reply(fallback)
            return

        # Обычный режим
        try:
            response = await client.chat.completions.create(
                model="openai/gpt-oss-20b",
                messages=[{"role": "system", "content": SYSTEM_PROMPT}]
                + chat_history[chat_id],
                max_tokens=500,
                temperature=0.8,
            )
            answer = response.choices[0].message.content
            chat_history[chat_id].append({"role": "assistant", "content": answer})
            await message.reply(answer)
        except Exception as e:
            print(f"Ошибка: {e}")

# Фоновая задача: если после обиды человек молчит 10 минут — бот напоминает о себе
async def nagging_loop():
    while True:
        await asyncio.sleep(600)  # раз в 10 минут
        now = time.time()
        for uid, t in list(last_offended_at.items()):
            if anger.get(uid, 0) > 0 and now - t > 600:
                # Ищем, в каком чате писать
                # (упрощённо: пишем в личку, если знаем chat_id — 
                # для групп нужно хранить chat_id, но для простоты оставим)
                last_offended_at.pop(uid, None)

async def handle(request):
    return web.Response(text="Verity bot is alive")

async def main():
    app = web.Application()
    app.router.add_get("/", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()

    asyncio.create_task(nagging_loop())
    print("Бот Верити запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
