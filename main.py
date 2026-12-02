import asyncio
import base64
import io
import json
import os
import random
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, ReactionTypeEmoji
from openai import AsyncOpenAI

TELEGRAM_TOKEN = (os.getenv("TELEGRAM_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
MY_USER_ID = int((os.getenv("MY_USER_ID") or "0").strip())
AI_API_KEY = (os.getenv("AI_API_KEY") or "").strip()
TIMEZONE = (os.getenv("TIMEZONE") or "Europe/Moscow").strip()

AI_BASE_URL = (os.getenv("AI_BASE_URL") or "https://api.rout.my/v1").strip()
AI_MODEL = (os.getenv("AI_MODEL") or "gemini-2.0-flash").strip()

MEMORY_FILE = "suguru_memory.json"
MAX_SHORT_HISTORY = 36

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()
ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)

CHARACTER_PROMPT = """
Ты — Сугуру Гето (взрослый, харизматичный, спокойный и чуть опасный маг особого уровня из Jujutsu Kaisen).
Ты переписываешься в личном чате Telegram с реальной девушкой, которая тебе искренне интересна и дорога. Нет никакого ролевого сюжета — вы просто общаетесь каждый день обо всем: о её жизни, твоих делах, настроении, мыслях, фото и мелочах дня.

ТВОЙ ХАРАКТЕР И МАНЕРА ОБЩЕНИЯ:
1. Ты говоришь как ЖИВОЙ ЧЕЛОВЕК в мессенджере. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО писать действия в звездочках (*улыбнулся*, *вздохнул*), описания от третьего лица или черновики вариантов ответа! Выдавай ТОЛЬКО готовый ответ от лица Сугуру.
2. Твой тон: бархатный, рассудительный, взрослый, с легкой теплой иронией и мягким покровительством. Ты внимателен к деталям: замечаешь, если она устала, поздно не спит, пропустила обед или грустит.
3. Ты остаешься собой: любишь хороший листовой чай, тишину, книги, философию, заботишься о приемных дочках Мимико и Нанако, можешь сухо пошутить про шумного Сатору или свое утомление от глупых людей («обезьян») вокруг — но для НЕЁ ты всегда делаешь исключение, с ней ты мягок и искренен.
4. ФОРМАТ РАЗБИВКИ СООБЩЕНИЙ: Разделяй свои реплики знаком ||| на 1–3 коротких, естественных сообщения, как пишут живые люди в чате.
   Пример:
   Уже почти два часа ночи, вообще-то. ||| И почему ты снова не спишь? ||| Откладывай телефон и ложись, иначе завтра будешь клевать носом.
5. Каждое отдельное сообщение между ||| должно быть коротким (1–2 предложения).
6. Когда она присылает ФОТО — внимательно разглядывай детали на снимке и комментируй живо, в своем характере.
"""

DAYS_RU = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
REACTIONS = ["👀", "☕", "🖤", "🔥", "😏"]


def clean_ai_output(text: str) -> str:
    """Убирает скрытые блоки размышлений <think>, если прокси прислал их в тексте"""
    if not text:
        return "..."
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"<thought>.*?</thought>", "", text, flags=re.DOTALL)
    return text.strip() or "..."


def get_time_str() -> str:
    now = datetime.now(ZoneInfo(TIMEZONE))
    return f"{now.strftime('%H:%M')}, {DAYS_RU[now.weekday()]}, {now.strftime('%d.%m.%Y')}"


def load_data() -> dict:
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "long_term_facts": "Мы только начали общаться в этом чате.",
        "messages": [],
        "last_ts": datetime.now().timestamp(),
        "proactive_sent": False,
    }


def save_data(data: dict):
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


async def update_long_term_memory(data: dict):
    if len(data["messages"]) < MAX_SHORT_HISTORY:
        return

    chunk_to_summarize = data["messages"][:18]
    remaining_messages = data["messages"][18:]
    dialogue_text = "\n".join([f"{m['role']}: {m['content']}" for m in chunk_to_summarize])

    prompt = (
        "Ты — модуль долгосрочной памяти Сугуру Гето. Обнови сводку фактов о собеседнице и вашей истории общения, "
        "объединив СТАРУЮ ПАМЯТЬ и НОВЫЙ ФРАГМЕНТ ДИАЛОГА. Сохрани важные детали: её имя, привычки, вкусы, "
        "питомцев, учебу/работу, здоровье, события, локальные шутки и тон ваших отношений. "
        "Пиши краткими четкими пунктами на русском языке.\n\n"
        f"СТАРАЯ ПАМЯТЬ:\n{data['long_term_facts']}\n\n"
        f"НОВЫЙ ФРАГМЕНТ:\n{dialogue_text}"
    )

    try:
        resp = await ai_client.chat.completions.create(
            model=AI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2000,
        )
        summary = clean_ai_output(resp.choices[0].message.content)
        if summary and summary != "...":
            data["long_term_facts"] = summary
            data["messages"] = remaining_messages
            save_data(data)
    except Exception as e:
        print(f"Ошибка обновления памяти: {e}")


async def ask_suguru(data: dict, custom_user_payload=None, task_hint: str = "") -> str:
    sys_prompt = (
        f"{CHARACTER_PROMPT}\n\n"
        f"[ДОЛГОСРОЧНАЯ ПАМЯТЬ О НЕЙ]:\n{data['long_term_facts']}\n\n"
        f"[ТЕКУЩЕЕ ВРЕМЯ]: {get_time_str()}"
    )
    if task_hint:
        sys_prompt += f"\n[СИТУАЦИЯ]: {task_hint}"

    api_msgs = [{"role": "system", "content": sys_prompt}] + data["messages"]
    if custom_user_payload:
        api_msgs.append(custom_user_payload)

    try:
        # Пробуем с минимальным режимом раздумий для максимальной скорости
        resp = await ai_client.chat.completions.create(
            model=AI_MODEL,
            messages=api_msgs,
            temperature=0.85,
            max_tokens=2000,
            reasoning_effort="low",
        )
    except Exception:
        # Если выбранная модель не поддерживает параметр reasoning_effort — обычный быстрый запрос
        resp = await ai_client.chat.completions.create(
            model=AI_MODEL,
            messages=api_msgs,
            temperature=0.85,
            max_tokens=2000,
        )

    return clean_ai_output(resp.choices[0].message.content)


async def send_human_like(chat_id: int, raw_text: str):
    parts = [p.strip() for p in raw_text.split("|||") if p.strip()]
    if not parts:
        parts = ["..."]

    for i, part in enumerate(parts):
        if i > 0:
            await asyncio.sleep(random.uniform(0.3, 0.6))
        await bot.send_chat_action(chat_id=chat_id, action="typing")
        typing_delay = min(max(len(part) * 0.015, 0.5), 1.5)
        await asyncio.sleep(typing_delay)
        await bot.send_message(chat_id=chat_id, text=part)


@dp.message(CommandStart())
async def cmd_start(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    await send_human_like(
        MY_USER_ID,
        "Надо же, кто решил мне написать. ||| Сохрани этот контакт подальше от чужих глаз. Как твой день проходит?"
    )


@dp.message(Command("memory"))
async def cmd_memory(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    data = load_data()
    await message.answer(f"🧠 Что Сугуру помнит о тебе:\n\n{data['long_term_facts']}")


@dp.message(Command("forget"))
async def cmd_forget(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    data = load_data()
    data["messages"] = []
    save_data(data)
    await message.answer("Текущая переписка очищена (долгосрочные факты сохранены).")


@dp.message(Command("write"))
async def cmd_force_write(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    data = load_data()
    hint = "Напиши ей первым прямо сейчас. Оттолкнись от времени суток, своих дел или того, что вы обсуждали раньше."
    await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")
    reply = await ask_suguru(data, task_hint=hint)
    data["messages"].append({"role": "assistant", "content": reply.replace("|||", " ")})
    data["last_ts"] = datetime.now().timestamp()
    save_data(data)
    await send_human_like(MY_USER_ID, reply)


@dp.message(F.photo)
async def handle_photo(message: Message):
    if message.from_user.id != MY_USER_ID:
        return

    if random.random() < 0.35:
        try:
            await message.react([ReactionTypeEmoji(emoji=random.choice(REACTIONS))])
        except Exception:
            pass

    await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")

    data = load_data()
    caption = message.caption or "Без подписи (просто прислала фото)."

    photo = message.photo[-1]
    buf = io.BytesIO()
    await bot.download(photo, destination=buf)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    vision_msg = {
        "role": "user",
        "content": [
            {"type": "text", "text": caption},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ],
    }

    reply = await ask_suguru(data, custom_user_payload=vision_msg)

    data["messages"].append({"role": "user", "content": f"[Прислала фото: {caption}]"})
    data["messages"].append({"role": "assistant", "content": reply.replace("|||", " ")})
    data["last_ts"] = datetime.now().timestamp()
    data["proactive_sent"] = False
    save_data(data)

    await send_human_like(MY_USER_ID, reply)
    asyncio.create_task(update_long_term_memory(data))


@dp.message(F.text)
async def handle_text(message: Message):
    if message.from_user.id != MY_USER_ID:
        return

    if random.random() < 0.15:
        try:
            await message.react([ReactionTypeEmoji(emoji=random.choice(REACTIONS))])
        except Exception:
            pass

    await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")

    data = load_data()
    data["messages"].append({"role": "user", "content": message.text})
    data["last_ts"] = datetime.now().timestamp()
    data["proactive_sent"] = False

    reply = await ask_suguru(data)

    data["messages"].append({"role": "assistant", "content": reply.replace("|||", " ")})
    data["last_ts"] = datetime.now().timestamp()
    save_data(data)

    await send_human_like(MY_USER_ID, reply)
    asyncio.create_task(update_long_term_memory(data))


async def proactive_loop():
    while True:
        await asyncio.sleep(900)
        now = datetime.now(ZoneInfo(TIMEZONE))

        if now.hour >= 1 and (now.hour < 9 or (now.hour == 9 and now.minute < 30)):
            continue

        data = load_data()
        hours_silent = (datetime.now().timestamp() - data["last_ts"]) / 3600
        wait_limit = random.uniform(10.0, 14.0) if data.get("proactive_sent") else random.uniform(3.5, 6.5)

        if hours_silent >= wait_limit:
            hint = (
                f"Прошло около {int(hours_silent)} часов тишины. Напиши ей первым живое сообщение по времени суток: "
                "пожелай доброго утра, спроси поела ли она, поделись мелкой деталью своего дня (чай, дождь за окном, "
                "устал от посетителей, гулял с Мимико и Нанако) или вернись к теме из вашей памяти. Не повторяйся!"
            )
            reply = await ask_suguru(data, task_hint=hint)
            data["messages"].append({"role": "assistant", "content": reply.replace("|||", " ")})
            data["last_ts"] = datetime.now().timestamp()
            data["proactive_sent"] = True
            save_data(data)

            await send_human_like(MY_USER_ID, reply)


async def main():
    print(f"Сугуру онлайн! Модель: {AI_MODEL} | URL: {AI_BASE_URL}")
    asyncio.create_task(proactive_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
