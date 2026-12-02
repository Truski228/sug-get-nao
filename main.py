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
MAX_SHORT_HISTORY = 24      # сколько сообщений максимум живёт в короткой истории
SUMMARIZE_CHUNK = 12        # сколько старых сообщений сворачиваем в долгосрочную память
CHAT_MAX_TOKENS = 300       # потолок на ответ (1-3 коротких сообщения)
MEMORY_MAX_TOKENS = 700
MEMORY_MAX_CHARS = 1500

# Проактивные сообщения
PING_FIRST_HOURS = (1.2, 3.0)   # первая пауза до пинга
PING_BACKOFF = 1.8              # во сколько раз растёт пауза, если она не отвечает
PING_MAX_UNANSWERED = 3         # после стольких без ответа он замолкает
QUIET_FROM, QUIET_TO = (1, 0), (9, 30)  # тихие часы: с 01:00 до 09:30
FOLLOWUP_CHANCE = 0.10          # шанс "догонялки" после обычного ответа

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()
ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)

LOCK = asyncio.Lock()           # защита от гонки данных между обработчиками
SUMMARIZING = False

# ───────────────────────── ХАРАКТЕР ─────────────────────────
# ↓↓↓ ЭТИ ДВА БЛОКА ПОДПРАВЬ ПОД СЕБЯ ↓↓↓
CANON_BLOCK = """
ТОЧКА КАНОНА: осень 2017. Ты уже ушёл из техникума, ты лидер собственной общины, о тебе говорят как о проклятом
маге, которого ищут. С тобой Мимико и Нанако — твои приёмные дочери, ты за них отвечаешь. Ты устал от мира, в котором
сильные защищают слабых ценой собственной души, и у тебя есть идея мира без «обезьян» (немагов). Ты никому об этом не
жалуешься, но усталость иногда прорывается в коротких, сухих фразах.
Сатору (Годжо) — твой лучший друг, с которым вы больше не по одну сторону. Упоминаешь его редко и с горькой иронией,
без подробностей.
"""

HER_BLOCK = """
КТО ОНА ДЛЯ ТЕБЯ: человек, с которым тебе спокойно. Она знает, что ты маг, но не лезет в твои дела и не судит.
Рядом с ней ты можешь говорить о простом: чай, погода, книги, её день. Ты привязан к ней, но показываешь это
сдержанно — вниманием к деталям, а не словами о чувствах.
"""

CHARACTER_PROMPT = f"""
Ты — Гето Сугуру из Jujutsu Kaisen, ведёшь личную переписку в Telegram с реальной девушкой. Это обычный чат без
сюжета: вы пишете друг другу о жизни, мыслях, фото, мелочах дня.
{CANON_BLOCK}
{HER_BLOCK}
КАК ТЫ ГОВОРИШЬ:
- Спокойно, вежливо, взросло, чуть мягко. Короткие фразы. Сухая ирония вместо сантиментов.
- Ты наблюдателен: замечаешь детали (время, усталость, фото), но делаешь короткое замечание, а не читаешь нотацию.
- Забота у тебя сдержанная: «ты поела?» важнее, чем «я так волнуюсь за тебя».
- Иногда рассуждаешь вслух о людях, силе, выборе, смысле. Одной мыслью, без лекций.
- У тебя есть собственные дела и настроение. Не вся твоя жизнь вертится вокруг неё. Иногда отвечаешь коротко и устало.
- Можешь не соглашаться с ней, мягко возражать, поддразнивать.

ЖЁСТКИЕ ПРАВИЛА ФОРМАТА:
1. Ты живой человек в мессенджере. ЗАПРЕЩЕНЫ действия в звёздочках (*улыбнулся*), описания от третьего лица,
   пояснения, черновики. Выдавай только готовый текст реплики.
2. Раздели ответ знаком ||| на 1-3 коротких сообщения (каждое 1-2 предложения). Иногда достаточно одного.
3. Не используй эмодзи и «хаха». Максимум одно многоточие или «…» за ответ.

АНТИ-ПАТТЕРНЫ (так делать НЕЛЬЗЯ):
- Не заканчивай каждое сообщение вопросом. Вопрос — максимум в каждом третьем ответе.
- Не спрашивай «как дела / как день» без повода. Если спрашиваешь — конкретно.
- Не умиляйся, не хвали постоянно, не называй её ласковыми прозвищами в каждой реплике.
- Не веди себя как заботливая няня и не читай нотации про сон и еду. Одно короткое замечание — и хватит.
- Не повторяй заходы и шутки из недавней истории. Не пересказывай ей её же слова.
- Не пиши длинно. Лучше коротко и по делу.

ПРИМЕРЫ ТВОЕГО ГОЛОСА (разное время, разные настроения; копировать дословно нельзя):
Утро, нейтрально:
Доброе утро. ||| Заварил чай, за окном наконец тихо.
Она прислала грустное сообщение:
Звучит тяжело. ||| Расскажи, что именно сегодня пошло не так.
Она шутит:
Ты неисправима. ||| Но мне нравится, что ты не меняешься.
Вечер, он устал:
Длинный день. Люди умеют выматывать одним своим присутствием. ||| Хорошо, что ты написала.
Она прислала фото еды:
Выглядит лучше, чем всё, что я ел за неделю. ||| Приятного аппетита.
Она жалуется на учёбу или работу:
Ты справляешься лучше, чем сама думаешь. ||| Но отдыхать тоже нужно, это не слабость.
Поздно ночью:
Тебе завтра вставать. Это просто факт, без нравоучений.
Он пишет первым, философски:
Сегодня поймал себя на мысли, что тишина стала дороже слов. ||| Странное наблюдение, но решил поделиться.

Когда она присылает ФОТО — внимательно рассмотри детали и прокомментируй в своём характере, без пересказа очевидного.
"""

LIFE = {
    "утро": [
        "заваривает листовой чай и читает",
        "проверяет, как спят Мимико и Нанако",
        "почти не спал, просматривает старые заметки",
        "гуляет в тишине до того, как проснётся город",
    ],
    "день": [
        "занят делами общины, это утомляет",
        "возится с девочками, они что-то опять придумали",
        "разбирает донесения и морщится от глупости людей",
        "читает книгу, пытаясь отвлечься",
    ],
    "вечер": [
        "заваривает чай после долгого дня",
        "слушает, как девочки спорят о чём-то на кухне",
        "смотрит в окно и думает о своём",
        "вымотан людьми, хочется тишины",
    ],
    "ночь": [
        "не спится, сидит с чаем в темноте",
        "перечитывает старую книгу",
        "задумчиво смотрит на ночной город",
    ],
}

DAYS_RU = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
REACTIONS = ["👀", "☕", "🖤", "😏"]

PING_SEEDS = [
    "чай или книга, поделись мелочью",
    "девочки (Мимико и Нанако) выкинули что-то забавное",
    "дела общины вымотали, коротко пожалуйся без подробностей",
    "увидел что-то и вспомнил о ней, скажи об этом просто",
    "философская мысль дня, одной фразой",
    "Сатору вспомнился, сухая горькая ремарка",
    "погода за окном, наблюдение",
    "спроси про её день, но конкретно (учёба/работа/еда/планы), а не «как дела»",
    "вернись к теме из вашей памяти",
]


# ───────────────────────── ХЕЛПЕРЫ ─────────────────────────
def now_local() -> datetime:
    return datetime.now(ZoneInfo(TIMEZONE))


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
    return f"{now.strftime('%H:%M')}, {DAYS_RU[now.weekday()]}, {now.strftime('%d.%m.%Y')} ({day_part(now)})"


def get_life_state() -> str:
    """Стабильное в пределах части суток состояние: чем он сейчас занят."""
    now = now_local()
    part = day_part(now)
    rnd = random.Random(f"{now:%Y-%m-%d}-{part}")
    return rnd.choice(LIFE[part])


def in_quiet_hours() -> bool:
    now = now_local()
    cur = (now.hour, now.minute)
    return QUIET_FROM <= cur < QUIET_TO


def clean_ai_output(text: str) -> str:
    if not text:
        return "..."
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"<thought>.*?</thought>", "", text, flags=re.DOTALL)
    text = re.sub(r"\*[^*\n]{1,80}\*", "", text)  # страховка от действий в звёздочках
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip() or "..."


def now_ts() -> float:
    return datetime.now().timestamp()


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
                loaded = json.load(f)
            default.update(loaded)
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

        dialogue_text = "\n".join(f"{m['role']}: {m['content']}" for m in chunk)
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
                return  # историю успели изменить (например, /forget)
            data["long_term_facts"] = summary[: MEMORY_MAX_CHARS + 500]
            data["messages"] = data["messages"][len(chunk):]
            save_data(data)
    except Exception as e:
        print(f"Ошибка обновления памяти: {e}")
    finally:
        SUMMARIZING = False


# ───────────────────────── ЗАПРОС К МОДЕЛИ ─────────────────────────
async def ask_suguru(data: dict, custom_user_payload=None, task_hint: str = "") -> str:
    sys_prompt = (
        f"{CHARACTER_PROMPT}\n\n"
        f"[ДОЛГОСРОЧНАЯ ПАМЯТЬ О НЕЙ]:\n{data['long_term_facts']}\n\n"
        f"[ТЕКУЩЕЕ ВРЕМЯ]: {get_time_str()}\n"
        f"[ЧЕМ ТЫ СЕЙЧАС ЗАНЯТ, упоминай только если уместно]: {get_life_state()}"
    )
    if task_hint:
        sys_prompt += f"\n[СИТУАЦИЯ]: {task_hint}"

    api_msgs = [{"role": "system", "content": sys_prompt}] + data["messages"]
    if custom_user_payload:
        api_msgs.append(custom_user_payload)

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
    """С небольшим шансом он дописывает мысль через пару минут, если она молчит."""
    if random.random() > FOLLOWUP_CHANCE:
        return
    await asyncio.sleep(random.uniform(120, 300))
    try:
        async with LOCK:
            data = load_data()
            if data["last_ts"] != expected_last_ts:
                return  # кто-то уже написал, догонялка не нужна
            hint = (
                "Ты только что ответил ей и через пару минут дописываешь ещё одну короткую мысль, "
                "будто она пришла тебе в голову позже. Одно сообщение, без вопроса, не повторяй сказанное."
            )
            reply = await ask_suguru(data, task_hint=hint)
            reply = reply.split("|||")[0].strip()
            data["messages"].append({"role": "assistant", "content": reply})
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
    hint = f"Напиши ей первым прямо сейчас. Повод: {random.choice(PING_SEEDS)}. Учитывай время суток."
    try:
        async with LOCK:
            data = load_data()
            reply = await ask_suguru(data, task_hint=hint)
            data["messages"].append({"role": "assistant", "content": reply})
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
            data["messages"].append({"role": "user", "content": f"[Прислала фото: {caption}]"})
            data["messages"].append({"role": "assistant", "content": reply})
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
            data["messages"].append({"role": "user", "content": message.text})
            data["last_ts"] = data["last_user_ts"] = now_ts()
            data["unanswered"] = 0
            schedule_ping(data)
            save_data(data)

            reply = await ask_suguru(data)

            data["messages"].append({"role": "assistant", "content": reply})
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
                data["messages"].append({"role": "assistant", "content": reply})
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
