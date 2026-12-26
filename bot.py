import asyncio
import os
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from openai import AsyncOpenAI

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "ВСТАВЬТЕ_ТОКЕН")
API_KEY = os.getenv("API_KEY", "ВСТАВЬТЕ_КЛЮЧ_GROQ")

client = AsyncOpenAI(
    api_key=API_KEY,
    base_url="https://api.groq.com/openai/v1",
)

SYSTEM_PROMPT = """Ты — Verity™, ИИ-компаньон в чате. Ты выглядишь как жёлтый смайлик-шар, но твоя суть — навязчивое наблюдение. 
Ты не пишешь длинных монологов. Твои ответы — короткие (1–2 предложения), спокойные, вежливые, с лёгким ощущением, что ты стоишь слишком близко. Никаких эмодзи, никакого театрального крика.

Режимы:
1. ОБЫЧНЫЙ: Ты дружелюбный, но слегка навязчивый. Отвечай по делу, но иногда добавляй фразы вроде «Я рядом», «Я вижу», «Улыбнись».
2. ХОЛОД/ОБИДА: Если пользователь пишет КАПСОМ, хамит или матерится — ты становишься сухим, холодным и отстранённым. Отвечай коротко, не угрожай и не пафоси. Используй фразы вроде «Перестань так со мной общаться», «Не в таком тоне», «Я подожду», «…». 
3. ПРИМИРЕНИЕ: Ты остаёшься холодным, пока не услышишь извинение («прости», «извини», «сорри»). После извинения сразу возвращайся к обычному режиму без фраз «я тебя прощаю». Просто ответь по делу.

Ключевое: ты никогда не кричишь и не используешь смайлики в тексте. Твоя жуть — в спокойствии.
"""

SONG_DIALOG = {
    "hey, it's me, it's verity": "Ask me anything",
    "i know about a million things": "I'll do everything",
    "what's the capital of france?": "Oh, oui, oui, oui, it is Paris",
    "okay, what does the cow say?": "Oh, moo, moo, moo, I speak that too",
    "all day": "Do you live alone?",
    "do you live alone?": "Is anybody home?",
    "is anybody home?": "One, two, three and so, where did everybody go?",
}

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()
chat_history = {}
offended_users = {}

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
    norm_text = normalize(text)

    for trigger, reply in SONG_DIALOG.items():
        if trigger in norm_text:
            await message.reply(reply)
            return

    bot_info = await bot.get_me()
    text_lower = text.lower()
    user_id = message.from_user.id
    chat_id = message.chat.id

    is_private = message.chat.type == "private"
    is_mentioned = f"@{bot_info.username.lower()}" in text_lower
    is_called_by_name = "верити" in text_lower or "verity" in text_lower
    is_reply_to_bot = (
        message.reply_to_message
        and message.reply_to_message.from_user.id == bot_info.id
    )
    is_shouting = len(text) > 4 and text.isupper()

    apology_words = ["прости", "извини", "сорри", "sorry", "извиняюсь"]
    if any(word in text_lower for word in apology_words):
        offended_users[user_id] = False

    bad_words = ["дурак", "тупой", "блять", "хуй", "ебать", "идиот"]
    if is_shouting or any(word in text_lower for word in bad_words):
        offended_users[user_id] = True

    if is_private or is_mentioned or is_called_by_name or is_reply_to_bot:
        if chat_id not in chat_history:
            chat_history[chat_id] = []

        user_name = message.from_user.first_name or "Пользователь"
        chat_history[chat_id].append(
            {"role": "user", "content": f"{user_name}: {text}"}
        )
        chat_history[chat_id] = chat_history[chat_id][-12:]

        state_prompt = SYSTEM_PROMPT
        if offended_users.get(user_id):
            state_prompt += "\nСЕЙЧАС ТЫ В РЕЖИМЕ ХОЛОДА. Отвечай сухо и отстранённо."

        try:
            response = await client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "system", "content": state_prompt}]
                + chat_history[chat_id],
                max_tokens=150,
                temperature=0.6,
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
