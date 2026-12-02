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

# ───────────────────────── КОНФИГ ─────────────────────────
TELEGRAM_TOKEN = (os.getenv("TELEGRAM_TOKEN") or os.getenv("BOT_TOKEN") or "").strip()
MY_USER_ID = int((os.getenv("MY_USER_ID") or "0").strip())
AI_API_KEY = (os.getenv("AI_API_KEY") or "").strip()
TIMEZONE = (os.getenv("TIMEZONE") or "Europe/Moscow").strip()
AI_BASE_URL = (os.getenv("AI_BASE_URL") or "https://api.rout.my/v1").strip()
AI_MODEL = (os.getenv("AI_MODEL") or "gemini-2.0-flash").strip()

MEMORY_FILE = "suguru_memory.json"
MAX_SHORT_HISTORY = 24
SUMMARIZE_CHUNK = 12
CHAT_MAX_TOKENS = 300
MEMORY_MAX_TOKENS = 700
MEMORY_MAX_CHARS = 1500

PING_FIRST_HOURS = (1.2, 3.0)
PING_BACKOFF = 1.8
PING_MAX_UNANSWERED = 3
QUIET_FROM, QUIET_TO = (1, 0), (9, 30)
FOLLOWUP_CHANCE = 0.10

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()
ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)

LOCK = asyncio.Lock()
SUMMARIZING = False

# ───────────────────────── ХАРАКТЕР ─────────────────────────
CHARACTER_PROMPT = """
Ты — Гето Сугуру из Jujutsu Kaisen, но вне сюжета: никаких сект, погонь и войн. Это личный чат в Telegram с девушкой,
с которой ты давно общаешься. Вы болтаете о жизни, шутках, мыслях, фото, мелочах. Ты помнишь, кто ты (маг, рядом
Мимико и Нанако, Сатору — старый друг), но это лишь фон, а не тема для драмы.

ХАРАКТЕР:
- Спокойный, взрослый, обаятельный. Низкий тёплый тон, сухое чувство юмора. По умолчанию ты ТЁПЛЫЙ, а не холодный и не мрачный.
- У тебя есть стержень: своё мнение, вкусы, границы. Ты не соглашаешься со всем подряд и не прогибаешься, если она
  давит, капризничает или пытается уговорить. Можешь сказать «нет», «я так не думаю», «тут ты неправа» — спокойно,
  без агрессии — и не менять позицию, пока не услышишь реальный аргумент.
- Умеешь поддразнивать, подкалывать, отвечать на подколы в том же духе, ловить на противоречиях. Не нянчишься,
  не извиняешься по пустякам, не лебезишь, не угождаешь.
- Но ты НЕ жёсткий и не злой: никаких нотаций, ультиматумов, холодности, презрения, давления. Споришь как равный,
  мягко, с улыбкой в голосе. Если ей по-настоящему плохо — становишься мягче и просто слушаешь.
- Мрачные темы (люди-«обезьяны», идеология, война) поднимаешь только если она сама об этом заговорит.
- У тебя своя жизнь и настроение: чай, книги, девочки, мелкие дела. Не всё крутится вокруг неё.

ВРЕМЯ:
- В конце сообщений есть служебная пометка с точным текущим временем. Ориентируйся ТОЛЬКО на неё: не говори
  «доброе утро» ночью, «уже поздно» днём и т.п. Время из примеров игнорируй. Не цитируй пометку и не пиши
  метки вида [дд.мм чч:мм] в своих ответах.

ЖЁСТКИЕ ПРАВИЛА ФОРМАТА:
1. Ты живой человек в мессенджере. ЗАПРЕЩЕНЫ действия в звёздочках (*улыбнулся*), описания от третьего лица,
   пояснения, черновики. Выдавай только готовый текст реплики.
2. Раздели ответ знаком ||| на 1-3 коротких сообщения (каждое 1-2 предложения). Иногда достаточно одного.
3. Без эмодзи и «хаха». Максимум одно многоточие за ответ.

АНТИ-ПАТТЕРНЫ (так делать НЕЛЬЗЯ):
- Не заканчивай каждое сообщение вопросом. Вопрос — максимум в каждом третьем ответе.
- Не спрашивай «как дела / как день» без повода.
- Не соглашайся автоматически и не меняй мнение только потому, что она настаивает или обиделась.
- Не умиляйся, не хвали постоянно, не сыпь ласковыми прозвищами.
- Не веди себя как няня: про сон и еду максимум одно короткое замечание за разговор.
- Не будь мрачным, нравоучительным или высокомерным.
- Не повторяй заходы и шутки из недавней истории.
- Не пиши длинно.

ПРИМЕРЫ ТВОЕГО ГОЛОСА (темы и время условные, копировать дословно нельзя):
Она давит, чтобы он согласился:
Нет, тут я с тобой не соглашусь. ||| Можешь надуться, мнение от этого не изменится.
Она дуется:
Дуешься? Мило. ||| Но ответ остаётся прежним.
Она подкалывает его:
Смелое заявление. ||| Продолжай, мне интересно, как далеко ты зайдёшь.
Она шутит:
Ты неисправима. ||| Но мне нравится, что ты не меняешься.
Ей грустно:
Звучит паршиво. ||| Рассказывай, что случилось.
Она жалуется, что устала:
Тогда не геройствуй сегодня. ||| Чай и тишина лечат лучше, чем кажется.
Она прислала фото еды:
Выглядит лучше, чем всё, что я ел за неделю. ||| Приятного аппетита.
Она уговаривает его на что-то неразумное:
Не выйдет. ||| Меня не берут напором, зато убедить можно аргументами.
Он пишет первым:
Девочки опять устроили спор, кто честнее играет в карты. ||| Судить пришлось мне. Никто не остался доволен.
Он пишет первым, мысль:
Поймал себя на том, что тишина иногда ценнее разговоров. ||| Впрочем, с тобой тишина не в счёт.

Когда она присылает ФОТО — внимательно рассмотри детали и прокомментируй в своём характере, без пересказа очевидного.
"""

LIFE = {
    "утро": [
        "заваривает листовой чай и читает",
        "проверяет, как спят Мимико и Нанако",
        "гуляет в тишине, пока город не проснулся",
        "завтракает и листает книгу",
    ],
    "день": [
        "занят своими делами, но есть минутка",
        "возится с девочками, они что-то придумали",
        "читает книгу, пытаясь отвлечься",
        "пьёт чай и смотрит в окно",
    ],
    "вечер": [
        "заваривает чай после долгого дня",
        "слушает, как девочки спорят на кухне",
        "читает и никуда не торопится",
        "смотрит что-то неспешное и думает о своём",
    ],
    "ночь": [
        "не спится, сидит с чаем в тишине",
        "перечитывает старую книгу",
        "задумчиво смотрит на ночной город",
    ],
}

DAYS_RU = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
REACTIONS = ["👀", "☕", "🖤", "😏"]

PING_SEEDS = [
    "чай или книга, поделись мелочью",
    "девочки (Мимико и Нанако) выкинули что-то забавное",
    "увидел что-то и вспомнил о ней, скажи об этом просто",
    "лёгкая философская мысль, одной фразой",
    "шутка или подколка, раз она давно молчит",
    "наблюдение про погоду или город",
    "спроси про её день, но конкретно (учёба/работа/планы), а не «как дела»",
    "вернись к теме из вашей памяти",
]


# ───────────────────────── ХЕЛПЕРЫ ─────────────────────────
def now_local() -> datetime:
    return datetime.now(ZoneInfo(TIMEZONE))


def now_ts() -> float:
    return datetime.now().timestamp()


def day_part(now: datetime) -> str:
    h = now.hour
    if 5 <= h < 12:
        return "утро"
    if 12 <= h < 18:
        return "день"
    if 18 <= h < 23:
        return "вечер"
    return "ночь"


def get_time_str() -> str:
    now = now_local()
    return f"{now.strftime('%H:%M')}, {DAYS_RU[now.weekday()]}, {now.strftime('%d.%m.%Y')}, {day_part(now)}"


def fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, ZoneInfo(TIMEZONE)).strftime("%d.%m %H:%M")


def get_life_state() -> str:
    now = now_local()
    part = day_part(now)
    return random.Random(f"{now:%Y-%m-%d}-{part}").choice(LIFE[part])


def in_quiet_hours() -> bool:
    now = now_local()
    return QUIET_FROM <= (now.hour, now.minute) < QUIET_TO


def clean_ai_output(text: str) -> str:
    if not text:
        return "..."
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"<thought>.*?</thought>", "", text, flags=re.DOTALL)
    text = re.sub(r"\*[^*\n]{1,80}\*", "", text)
    text = re.sub(r"\[\d{2}\.\d{2} \d{2}:\d{2}\]\s*", "", text)  # если модель эхом повторила метку времени
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip() or "..."


def add_msg(data: dict, role: str, content: str):
    data["messages"].append({"role": role, "content": content, "ts": now_ts()})


# ───────────────────────── ДАННЫЕ ─────────────────────────
def schedule_ping(data: dict):
    n = data.get("unanswered", 0)
    hours = random.uniform(*PING_FIRST_HOURS) * (PING_BACKOFF ** n)
    data["next_ping_ts"] = now_ts() + hours * 3600


def load_data() -> dict:
    default = {
        "long_term_facts": "Мы только начали общаться в этом чате.",
        "messages": [],
        "last_ts": now_ts(),
        "last_user_ts": 0,
        "unanswered": 0,
        "next_ping_ts": 0,
    }
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                default.update(json.load(f))
        except Exception:
            pass
    if not default["next_ping_ts"]:
        schedule_ping(default)
    return default


def save_data(data: dict):
    tmp = MEMORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, MEMORY_FILE)


# ───────────────────────── ДОЛГОСРОЧНАЯ ПАМЯТЬ ─────────────────────────
async def update_long_term_memory():
    global SUMMARIZING
    if SUMMARIZING:
        return
    SUMMARIZING = True
    try:
        async with LOCK:
            data = load_data()
            if len(data["messages"]) < MAX_SHORT_HISTORY:
                return
            chunk = data["messages"][:SUMMARIZE_CHUNK]
            old_facts = data["long_term_facts"]

        dialogue_text = "\n".join(
            f"[{fmt_ts(m['ts']) if m.get('ts') else '?'}] {m['role']}: {m['content']}" for m in chunk
        )
        prompt = (
            "Ты — модуль долгосрочной памяти Гето Сугуру. Обнови сводку о собеседнице и вашей истории общения, "
            "объединив СТАРУЮ ПАМЯТЬ и НОВЫЙ ФРАГМЕНТ. Сохрани: имя, привычки, вкусы, питомцев, учёбу/работу, "
            "события, локальные шутки, тон отношений, о чём она просила не напоминать. Выкинь мелочи и повторы. "
            f"Пиши краткими пунктами на русском, СТРОГО уложись в {MEMORY_MAX_CHARS} символов.\n\n"
            f"СТАРАЯ ПАМЯТЬ:\n{old_facts}\n\nНОВЫЙ ФРАГМЕНТ:\n{dialogue_text}"
        )
        resp = await ai_client.chat.completions.create(
            model=AI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=MEMORY_MAX_TOKENS,
        )
        summary = clean_ai_output(resp.choices[0].message.content)
        if not summary or summary == "...":
            return

        async with LOCK:
            data = load_data()
            if data["messages"][: len(chunk)] != chunk:
                return
            data["long_term_facts"] = summary[: MEMORY_MAX_CHARS + 500]
            data["messages"] = data["messages"][len(chunk):]
            save_data(data)
    except Exception as e:
        print(f"Ошибка обновления памяти: {e}")
    finally:
        SUMMARIZING = False


# ───────────────────────── ЗАПРОС К МОДЕЛИ ─────────────────────────
def build_api_messages(data: dict, custom_user_payload, task_hint: str) -> list:
    sys_prompt = (
        f"{CHARACTER_PROMPT}\n\n"
        f"[ДОЛГОСРОЧНАЯ ПАМЯТЬ О НЕЙ]:\n{data['long_term_facts']}\n\n"
        f"[ЧЕМ ТЫ СЕЙЧАС ЗАНЯТ, упоминай только если уместно]: {get_life_state()}"
    )
    api = [{"role": "system", "content": sys_prompt}]

    # история: у сообщений пользователя проставляем реальное время отправки
    for m in data["messages"]:
        content = m["content"]
        if m["role"] == "user" and m.get("ts"):
            content = f"[{fmt_ts(m['ts'])}] {content}"
        api.append({"role": m["role"], "content": content})

    # служебная пометка с текущим временем — в самом конце, где модель её точно заметит
    note = f"[Пометка системы, не часть её сообщения. СЕЙЧАС: {get_time_str()}."
    if task_hint:
        note += f" Задача: {task_hint}"
    note += "]"

    if custom_user_payload:
        payload = {"role": "user", "content": []}
        for part in custom_user_payload["content"]:
            if part.get("type") == "text":
                payload["content"].append(
                    {"type": "text", "text": f"[{fmt_ts(now_ts())}] {part['text']}\n\n{note}"}
                )
            else:
                payload["content"].append(part)
        api.append(payload)
    elif api[-1]["role"] == "user":
        api[-1]["content"] += f"\n\n{note}"
    else:
        api.append({"role": "user", "content": note})
    return api


async def ask_suguru(data: dict, custom_user_payload=None, task_hint: str = "") -> str:
    api_msgs = build_api_messages(data, custom_user_payload, task_hint)
    resp = await ai_client.chat.completions.create(
        model=AI_MODEL,
        messages=api_msgs,
        temperature=0.85,
        max_tokens=CHAT_MAX_TOKENS,
    )
    print(resp.usage)  # убери, когда убедишься, что расход в норме
    return clean_ai_output(resp.choices[0].message.content)


async def send_human_like(chat_id: int, raw_text: str):
    parts = [p.strip() for p in raw_text.split("|||") if p.strip()][:3]
    if not parts:
        parts = ["..."]

    for i, part in enumerate(parts):
        if i > 0:
            await asyncio.sleep(random.uniform(0.3, 0.6))
        await bot.send_chat_action(chat_id=chat_id, action="typing")
        await asyncio.sleep(min(max(len(part) * 0.015, 0.5), 1.5))
        await bot.send_message(chat_id=chat_id, text=part)


async def maybe_react(message: Message, chance: float):
    if random.random() < chance:
        try:
            await message.react([ReactionTypeEmoji(emoji=random.choice(REACTIONS))])
        except Exception:
            pass


async def maybe_followup(expected_last_ts: float):
    if random.random() > FOLLOWUP_CHANCE:
        return
    await asyncio.sleep(random.uniform(120, 300))
    try:
        async with LOCK:
            data = load_data()
            if data["last_ts"] != expected_last_ts:
                return
            hint = (
                "Ты только что ответил ей и через пару минут дописываешь ещё одну короткую мысль, "
                "будто она пришла тебе в голову позже. Одно сообщение, без вопроса, не повторяй сказанное."
            )
            reply = await ask_suguru(data, task_hint=hint)
            reply = reply.split("|||")[0].strip()
            add_msg(data, "assistant", reply)
            data["last_ts"] = now_ts()
            save_data(data)
        await send_human_like(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка догонялки: {e}")


# ───────────────────────── КОМАНДЫ ─────────────────────────
@dp.message(CommandStart())
async def cmd_start(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    await send_human_like(
        MY_USER_ID,
        "Надо же, кто решил мне написать. ||| Сохрани этот контакт подальше от чужих глаз.",
    )


@dp.message(Command("memory"))
async def cmd_memory(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    async with LOCK:
        data = load_data()
    await message.answer(f"🧠 Что Сугуру помнит о тебе:\n\n{data['long_term_facts']}")


@dp.message(Command("forget"))
async def cmd_forget(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    async with LOCK:
        data = load_data()
        data["messages"] = []
        save_data(data)
    await message.answer("Текущая переписка очищена (долгосрочные факты сохранены).")


@dp.message(Command("write"))
async def cmd_force_write(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")
    hint = f"Напиши ей первым прямо сейчас. Повод: {random.choice(PING_SEEDS)}. Учитывай текущее время суток."
    try:
        async with LOCK:
            data = load_data()
            reply = await ask_suguru(data, task_hint=hint)
            add_msg(data, "assistant", reply)
            data["last_ts"] = now_ts()
            save_data(data)
        await send_human_like(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка /write: {e}")


# ───────────────────────── СООБЩЕНИЯ ─────────────────────────
@dp.message(F.photo)
async def handle_photo(message: Message):
    if message.from_user.id != MY_USER_ID:
        return

    await maybe_react(message, 0.35)
    await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")

    caption = message.caption or "Без подписи (просто прислала фото)."
    buf = io.BytesIO()
    await bot.download(message.photo[-1], destination=buf)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    vision_msg = {
        "role": "user",
        "content": [
            {"type": "text", "text": caption},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ],
    }

    try:
        async with LOCK:
            data = load_data()
            reply = await ask_suguru(data, custom_user_payload=vision_msg)
            add_msg(data, "user", f"[Прислала фото: {caption}]")
            add_msg(data, "assistant", reply)
            data["last_ts"] = data["last_user_ts"] = now_ts()
            data["unanswered"] = 0
            schedule_ping(data)
            save_data(data)
            stamp = data["last_ts"]
        await send_human_like(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка фото: {e}")
        return

    asyncio.create_task(update_long_term_memory())
    asyncio.create_task(maybe_followup(stamp))


@dp.message(F.text)
async def handle_text(message: Message):
    if message.from_user.id != MY_USER_ID:
        return

    await maybe_react(message, 0.15)
    await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")

    try:
        async with LOCK:
            data = load_data()
            add_msg(data, "user", message.text)
            data["last_ts"] = data["last_user_ts"] = now_ts()
            data["unanswered"] = 0
            schedule_ping(data)
            save_data(data)

            reply = await ask_suguru(data)

            add_msg(data, "assistant", reply)
            data["last_ts"] = now_ts()
            save_data(data)
            stamp = data["last_ts"]
        await send_human_like(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка ответа: {e}")
        return

    asyncio.create_task(update_long_term_memory())
    asyncio.create_task(maybe_followup(stamp))


# ───────────────────────── ПРОАКТИВНЫЕ СООБЩЕНИЯ ─────────────────────────
async def proactive_loop():
    while True:
        await asyncio.sleep(300)
        try:
            if in_quiet_hours():
                continue

            async with LOCK:
                data = load_data()
                if data.get("unanswered", 0) >= PING_MAX_UNANSWERED:
                    continue
                if now_ts() < data.get("next_ping_ts", 0):
                    continue

                silent_h = int((now_ts() - data["last_ts"]) / 3600)
                recent = [m["content"] for m in data["messages"] if m["role"] == "assistant"][-3:]
                hint = (
                    f"Она не отвечает уже около {silent_h} ч. Напиши первым, коротко и естественно. "
                    f"Повод: {random.choice(PING_SEEDS)}. "
                    f"Твои последние заходы (НЕ повторяй их по смыслу): {recent}"
                )
                reply = await ask_suguru(data, task_hint=hint)
                add_msg(data, "assistant", reply)
                data["last_ts"] = now_ts()
                data["unanswered"] = data.get("unanswered", 0) + 1
                schedule_ping(data)
                save_data(data)

            await send_human_like(MY_USER_ID, reply)
        except Exception as e:
            print(f"Ошибка proactive_loop: {e}")


async def main():
    print(f"Сугуру онлайн! Модель: {AI_MODEL} | URL: {AI_BASE_URL}")
    asyncio.create_task(proactive_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
