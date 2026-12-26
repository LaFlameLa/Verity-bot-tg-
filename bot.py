import asyncio
import os
import random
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

OFFENDED_REPLIES = [
    "Я не буду продолжать с тобой диалог.",
    "Сначала извинись.",
    "В таком тоне я не отвечаю.",
    "Поговорим, когда остынешь.",
    "Я не стану это обсуждать.",
    "…",
]

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()
chat_history = {}
offended_users = {}  # user_id -> True/False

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

    # --- ПРОВЕРКА: спрашивают ли, обижен ли бот на этого человека ---
    ask_about_offense = any(
        phrase in text_lower
        for phrase in [
            "ты обиделся на меня",
            "ты обижаешься на меня",
            "ты зол на меня",
            "ты обиделся",
            "обижаешься на меня",
        ]
    )

    if ask_about_offense and any(offended_users.values()):
        offended_ids = [
            str(uid) for uid, flag in offended_users.items() if flag
        ]
        answer = f"Нет. Только на {', '.join(offended_ids)}"
        await message.reply(answer)
        return

    # --- Сброс обиды при извинении ---
    apology_words = ["прости", "извини", "сорри", "sorry", "извиняюсь"]
    if any(word in text_lower for word in apology_words):
        offended_users[user_id] = False

    # --- Установка обиды при грубости/капсе ---
    bad_words = ["дурак", "тупой", "блять", "хуй", "ебать", "идиот", "придурок", "даун"]
    if is_shouting or any(word in text_lower for word in bad_words):
        offended_users[user_id] = True

    # --- Ответ только при обращении ---
    if is_private or is_mentioned or is_called_by_name or is_reply_to_bot:
        if chat_id not in chat_history:
            chat_history[chat_id] = []

        user_name = message.from_user.first_name or "Пользователь"
        chat_history[chat_id].append(
            {"role": "user", "content": f"{user_name}: {text}"}
        )
        chat_history[chat_id] = chat_history[chat_id][-12:]

        # Если обижен именно на этого пользователя
        if offended_users.get(user_id):
            answer = random.choice(OFFENDED_REPLIES)
            chat_history[chat_id].append(
                {"role": "assistant", "content": answer}
            )
            await message.reply(answer)
            return

        try:
            response = await client.chat.completions.create(
                model="openai/gpt-oss-20b",
                messages=[{"role": "system", "content": SYSTEM_PROMPT}]
                + chat_history[chat_id],
                max_tokens=500,
                temperature=0.8,
            )
            answer = response.choices[0].message.content
            chat_history[chat_id].append(
                {"role": "assistant", "content": answer}
            )
            await message.reply(answer)
        except Exception as e:
            print(f"Ошибка: {e}")

async def handle(request):
    return web.Response(text="Verity bot is alive")

async def main():
    app = web.Application()
    app.router.add_get("/", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080)))
    await site.start()

    print("Бот Верити запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
