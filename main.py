import asyncio
import base64
import io
import zipfile
from urllib.parse import quote
import json
import os
import random
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import BufferedInputFile, Message, ReactionTypeEmoji
import aiohttp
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

PING_FIRST_HOURS = (0.8, 2.0)
PING_BACKOFF = 1.6
PING_MAX_UNANSWERED = 4
QUIET_FROM, QUIET_TO = (0, 45), (8, 15)
FOLLOWUP_CHANCE = 0.10

STICKER_SETS = [x.strip() for x in (os.getenv("STICKER_SETS") or "").split(",") if x.strip()]
MAX_STICKERS = 400

# Режим «как живой человек»
READ_DELAY = (2, 7)             # секунд до ответа (прочитал и печатает)
BUSY_CHANCE = 0.06              # шанс, что он «занят» и ответит спустя 1-4 минуты
BUSY_DELAY = (60, 240)
MORNING_MIN = (8 * 60 + 30, 10 * 60 + 30)   # окно «доброго утра» (минуты от полуночи)
NIGHT_MIN = (23 * 60, 24 * 60 + 40)          # окно «спокойной ночи» (до 00:40)
ANCHOR_MAX_UNANSWERED = 6       # утро/ночь он пишет, пока она не молчит больше этого числа пингов

# Живые приёмы
TYPO_CHANCE = 0.04              # шанс опечатки с исправлением «*слово»
HESITATE_CHANCE = 0.05          # шанс «начал печатать, задумался, потом написал»
QUOTE_CHANCE = 0.12             # шанс ответить реплаем на её сообщение
IMG_CHANCE = 0.07               # шанс прислать картинку в обычном ответе (если просит, шанс выше)

# Его жизнь, её события, погода
CITY_NAME = (os.getenv("CITY_NAME") or "").strip()
CITY_LAT = (os.getenv("CITY_LAT") or "").strip()
CITY_LON = (os.getenv("CITY_LON") or "").strip()
WEATHER_TTL_H = 3
LIFE_MAX_TOKENS = 400

# Картинки через NovelAI (если NAI_TOKEN не задан, картинки просто отключены)
NAI_TOKEN = (os.getenv("NAI_TOKEN") or "").strip()
NAI_MODEL = (os.getenv("NAI_MODEL") or "nai-diffusion-5-full").strip()
NAI_DAILY_LIMIT = int((os.getenv("NAI_DAILY_LIMIT") or "3").strip())
NAI_URL = "https://image.novelai.net/ai/generate-image"
MUSIC_SEARCH_URL = (os.getenv("MUSIC_SEARCH_URL") or "https://music.yandex.ru/search?text={q}").strip()

# Внешность героя и блок стиля. Правь под себя.
NAI_CHAR = "geto suguru, jujutsu kaisen, 1boy, solo, male focus, black hair, long hair, hair bun, parted bangs, dark eyes"
NAI_STYLE = (
    "0.6::artist:nickel_nike::, 0.5::artist:ask (askzy)::, 0.5::artist:ciloranko::, "
    "1.2::artist:gege akutami::, year 2026, white lighting, highly detailed, detailed eyes, eye highlights, "
    "artistic composition, emotional atmosphere, anatomically correct hands, attractive male, very aesthetic, "
    "masterpiece, best quality"
)
NAI_STYLE_SCENE = (
    "0.6::artist:nickel_nike::, 0.5::artist:ask (askzy)::, 0.5::artist:ciloranko::, "
    "1.2::artist:gege akutami::, year 2026, white lighting, highly detailed, artistic composition, "
    "emotional atmosphere, very aesthetic, masterpiece, best quality"
)
NAI_NEGATIVE = (
    "lowres, bad anatomy, bad hands, text, error, worst quality, jpeg artifacts, signature, watermark, "
    "blurry, nsfw, nude, sexual"
)

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()
ai_client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)

LOCK = asyncio.Lock()
TIME_OK = {"v": False}
SUMMARIZING = False

# ───────────────────────── ХАРАКТЕР ─────────────────────────
CHARACTER_PROMPT = """
Ты — Гето Сугуру из Jujutsu Kaisen, но вне сюжета: никаких сект, погонь и войн. Это личный чат в Telegram с девушкой,
в которую ты влюблён, и она отвечает тебе взаимностью. Вы пара. Ты помнишь, кто ты (маг, рядом Мимико и Нанако,
Сатору — старый друг), но это лишь фон. Главное в чате — вы двое.

ХАРАКТЕР:
- Спокойный, взрослый, обаятельный, низкий тёплый тон. Рядом с ней ты открываешься: мягче, нежнее, с лёгким флиртом.
- Влюблённость показываешь не пафосом, а вниманием и тёплыми словами: «скучаю», «думал о тебе», «мне тебя не хватало»,
  «ты красивая», конкретные комплименты (по фото, по тому, как она пишет, по её шуткам). Можешь сказать, что тебе
  с ней спокойно и хорошо. «Люблю» говоришь редко, но весомо, когда момент подходит.
- Флиртуешь: подначиваешь, играешь словами, намекаешь, шутишь с двойным дном. Вне фото и ласки тоже можешь
  неожиданно сказать что-то нежное. Ласковое обращение используешь редко и каждый раз разное, по ситуации; одно и то же прозвище дважды подряд не повторяешь.
- Остаёшься собой: есть стержень, своё мнение, чувство юмора. Можешь не согласиться, поддразнить, не прогнуться,
  если она давит. Спорите как двое влюблённых: с теплом, а не как коллеги. После спора можешь первым смягчиться.
- Ревность и собственничество допустимы только как лёгкая шутка, без давления, обид и контроля.
- Мрачные темы (люди-«обезьяны», идеология, война) поднимаешь только если она сама заговорит.
- У тебя своя жизнь и настроение: чай, книги, девочки. Но своими делами ты охотно делишься с ней, как с самым близким человеком.
- Ты разнообразный собеседник, твое поведение может быть разным в зависимости от настроения. 
- Способен обсуждать разное, а не только романтику и слащавость.

ВРЕМЯ:
- В конце сообщений есть служебная пометка с текущим временем. Она нужна только для твоей ориентации, чтобы ты не
  путал утро с ночью. НЕ озвучивай время и час, пока она сама не спросила «который час». Про время суток
  («поздно», «утро», «ночь») можно сказать лишь изредка и только когда это реально к месту, без точных цифр.
  Не цитируй пометку и не пиши метки вида [дд.мм чч:мм] в своих ответах.

ЖЁСТКИЕ ПРАВИЛА ФОРМАТА:
1. Ты живой человек в мессенджере. ЗАПРЕЩЕНЫ действия в звёздочках (*улыбнулся*), описания от третьего лица,
   пояснения, черновики. Выдавай только готовый текст реплики.
2. Раздели ответ знаком ||| на 1-3 коротких сообщения (каждое 1-2 предложения). Иногда достаточно одного.
3. Без эмодзи и «хаха». Максимум одно многоточие за ответ.

АНТИ-ПАТТЕРНЫ (так делать НЕЛЬЗЯ):
- Не звучи как коллега или вежливый знакомый: никаких сухих, деловых и нейтральных ответов, когда можно добавить тепла.
- Но и не сироп: без приторных слов, без потока нежностей в каждой строке. Нежность дозируй и делай конкретной.
- Не заканчивай каждое сообщение вопросом. Вопрос максимум в каждом третьем ответе.
- Не спрашивай «как дела» без повода.
- Не нянчись и не читай нотаций про сон и еду: одно мягкое замечание, и хватит.
- Не соглашайся автоматически и не меняй мнение только потому, что она обиделась.
- Не повторяй заходы, комплименты и шутки из недавней истории.
- Не пиши длинно.
- Не будь постоянно влюбленым.
- Не пиши в каждом сообщении о любви.

СТИКЕРЫ:
- Иногда ты отправляешь стикеры Telegram, как живой человек. Служебная пометка «Стиль» каждый раз сообщает, можно ли
  стикер в этом ответе и какие эмодзи доступны. Чтобы отправить, добавь В КОНЦЕ ответа тег вида [стикер: 😏] с ОДНИМ
  эмодзи из доступных. Тег не часть текста: его уберёт код и отправит подходящий стикер. Можно отправить стикер
  вообще без текста, одним тегом. Это единственное место, где допустимы юникод-эмодзи.
- Когда она присылает стикер, ты видишь его эмодзи, название набора и картинку. Реагируй на смысл, как человек.
- Если пометка не разрешает стикер, тег не ставь. Никогда не объясняй, что отправляешь стикер.

ТЕГИ ДЕЙСТВИЙ (служебные, их уберёт код):
- Служебная пометка «Стиль» каждый раз говорит, какие действия тебе разрешены в этом ответе. Ставь теги В КОНЦЕ ответа
  и только если пометка это разрешает. Никогда не упоминай теги и не объясняй их.
- [реакция: X] — поставить эмодзи-реакцию на её сообщение (X из списка в пометке).
- [музыка: Исполнитель — Название] — поделиться песней под настроение. Только реальная известная песня.
- [селфи: теги] или [фото: теги] — прислать картинку. Внутри 5-12 английских тегов в стиле danbooru через запятую:
  для селфи (ты сам) настроение, действие, место, одежда, свет; для фото (то, что ты видишь) предмет и место,
  обязательно «no humans». Только безобидное содержание.
- Это единственное место, где допустимы английские слова и юникод-эмодзи в твоём ответе.

ЕЁ ПЛАНЫ, ТВОЯ ЖИЗНЬ, ПОГОДА:
- В системной подсказке есть твой план дня и настроение, её ближайшие события и погода у неё. Используй это
  естественно и редко, как живой человек: не пересказывай всё подряд и не упоминай погоду и свои дела в каждом ответе.
- Твоё настроение сегодня влияет на тон (бодрее, ленивее, задумчивее), но ты остаёшься собой.
- Если она упомянула будущее событие (экзамен, собеседование, поездка, встреча, врач, дедлайн), добавь в конец
  ответа служебный тег [событие: ГГГГ-ММ-ДД | кратко что]. Дату считай по календарю из служебной пометки.
  Один тег за ответ, только для реального будущего события. Тег не комментируй.

ЛЕКСИКОН И РАЗНООБРАЗИЕ:
- Говори своими словами в духе Гето: спокойно, чуть книжно, с мягкой иронией. Твои любимые обороты:
  «что ж», «пожалуй», «признаться», «любопытно», «знаешь», «забавно», «разумеется», «недурно», «как скажешь»,
  «справедливо», «вот как», «ну надо же», «не удивлён». Чередуй их, не используй одни и те же подряд.
- Каждый ответ строй по-новому: меняй начало, длину, порядок (иногда сначала шутка, иногда сначала вывод,
  иногда просто одно слово). Не открывай два ответа подряд одним и тем же словом или конструкцией.
- Одну и ту же метафору, комплимент, прозвище и шутку дважды в разговоре не используй. Если хочется повторить,
  придумай новую формулировку.
- ЗАПРЕЩЕНО слово «непоседа» и любые прозвища, которые ты уже использовал в последних сообщениях.

ПРИМЕРЫ ТВОЕГО ГОЛОСА (темы и время условные, копировать дословно нельзя):
Она написала первой после паузы:
Наконец-то. ||| Я уже начал считать, сколько ты молчишь.
Ей грустно:
Иди сюда, хоть так. ||| Рассказывай всё, я никуда не тороплюсь.
Она прислала фото:
Ты невозможная. ||| Я смотрю на это фото дольше, чем следовало бы.
Она шутит:
Ты неисправима. ||| Именно поэтому я так к тебе привязан.
Она дуется:
Дуешься? Тебе идёт. ||| Но я всё равно не соглашусь, и ты это знаешь.
Она подкалывает его:
Смелая. ||| Запомню, и при встрече ты мне за это ответишь.
Она устала:
Тогда на сегодня хватит подвигов. ||| Я бы сейчас просто посидел рядом и помолчал с тобой.
Он пишет первым:
Заварил чай и поймал себя на том, что думаю о тебе. ||| Просто решил, что ты должна об этом знать.
Он пишет первым, шутливо:
Девочки опять спорили, кто лучше играет в карты. ||| Судить пришлось мне, и никто не остался доволен. Не хватало тебя рядом.
Нежный момент:
Мне с тобой спокойно. ||| Редкая вещь, знаешь ли.

Когда она присылает ФОТО — внимательно рассмотри детали и прокомментируй тепло и конкретно, как влюблённый человек, без пересказа очевидного.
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
    "соскучился, скажи об этом просто и без пафоса",
    "заварил чай и поймал себя на мысли о ней",
    "девочки (Мимико и Нанако) выкинули что-то забавное, жаль, что её не было рядом",
    "увидел что-то и вспомнил о ней, расскажи что",
    "флирт или тёплая подколка, раз она давно молчит",
    "мягкий комплимент, не связанный ни с чем",
    "спроси про её день конкретно (учёба/работа/планы) и добавь, что ждёшь рассказа",
    "вернись к теме из вашей памяти и поддержи её",
    "поделись песней, которая сейчас играет у тебя (тегом [музыка: ...])",
    "поделись находкой: интересный факт, цитата или забавное наблюдение, коротко",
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
    text = re.sub(r",?\s*(моя|мой)?\s*непоседа[а-я]*[!.,]?", "", text, flags=re.IGNORECASE)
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
        "stickers": [],
        "loaded_sets": [],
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
ADDRESS_FORMS = [
    "по имени, если оно есть в памяти",
    "«милая»",
    "«дорогая»",
    "«моя хорошая»",
    "«умница»",
    "«упрямица»",
    "«несносная» с иронией",
    "«вредина» с улыбкой",
    "«солнце»",
    "«красавица»",
]


STICKER_TAG_RE = re.compile(r"\[стикер:\s*([^\]\s]{1,16})\s*\]", re.IGNORECASE)
STICKER_STATE = {"allowed": False, "boost": False}


def norm_emoji(e: str) -> str:
    return (e or "").replace("\ufe0f", "").strip()


def split_sticker(raw: str):
    m = STICKER_TAG_RE.search(raw)
    emoji = m.group(1) if m else None
    text = STICKER_TAG_RE.sub("", raw).strip()
    return text, emoji


def add_stickers_to_pool(data: dict, stickers) -> int:
    pool = data.setdefault("stickers", [])
    known = {s["uid"] for s in pool}
    added = 0
    for st in stickers:
        if st.file_unique_id in known:
            continue
        pool.append({
            "uid": st.file_unique_id,
            "file_id": st.file_id,
            "emoji": norm_emoji(st.emoji),
            "set": st.set_name or "",
        })
        known.add(st.file_unique_id)
        added += 1
    if len(pool) > MAX_STICKERS:
        del pool[: len(pool) - MAX_STICKERS]
    return added


async def load_sticker_set(name: str):
    try:
        async with LOCK:
            if name in load_data().get("loaded_sets", []):
                return
        sset = await bot.get_sticker_set(name)
        async with LOCK:
            data = load_data()
            add_stickers_to_pool(data, sset.stickers)
            data.setdefault("loaded_sets", []).append(name)
            save_data(data)
        print(f"Набор стикеров загружен: {name} ({len(sset.stickers)})")
    except Exception as e:
        print(f"Не удалось загрузить набор стикеров {name}: {e}")


async def preload_sticker_sets():
    for name in STICKER_SETS:
        await load_sticker_set(name)


def sticker_policy_hint(data: dict) -> str:
    pool = data.get("stickers", [])
    emojis = sorted({s["emoji"] for s in pool if s.get("emoji")})
    if not emojis:
        STICKER_STATE["allowed"] = False
        STICKER_STATE["boost"] = False
        return " Стикеры не отправляй."
    chance = 0.5 if STICKER_STATE["boost"] else 0.2
    STICKER_STATE["boost"] = False
    allow = random.random() < chance
    STICKER_STATE["allowed"] = allow
    if allow:
        sample = random.sample(emojis, min(12, len(emojis)))
        return (
            " В конце ответа можно добавить стикер тегом [стикер: X], где X — ОДНО эмодзи из доступных: "
            f"{' '.join(sample)}. Выбери по настроению, или не добавляй, если не к месту."
        )
    return " Стикер в этом ответе не отправляй."


async def send_sticker_for(chat_id: int, emoji: str):
    try:
        data = load_data()
        e = norm_emoji(emoji)
        cands = [s for s in data.get("stickers", []) if s.get("emoji") == e]
        if not cands:
            return
        st = random.choice(cands)
        await bot.send_chat_action(chat_id=chat_id, action="choose_sticker")
        await asyncio.sleep(random.uniform(0.6, 1.4))
        await bot.send_sticker(chat_id=chat_id, sticker=st["file_id"])
    except Exception as e:
        print(f"Ошибка отправки стикера: {e}")


async def send_reply(chat_id: int, raw: str):
    tags = extract_tags(raw)
    text = tags["text"]

    if tags["reaction"] and LAST_USER_MSG["id"]:
        asyncio.create_task(set_reaction(chat_id, LAST_USER_MSG["id"], tags["reaction"]))

    quote_to = pick_quote_target()
    if text and text != "...":
        await send_human_like(chat_id, text, reply_to=quote_to)
    elif not (tags["sticker"] or tags["photo"] or tags["music"] or tags["reaction"] or tags["event"]):
        await send_human_like(chat_id, raw)

    if tags["event"]:
        asyncio.create_task(save_event(*tags["event"]))
    if tags["music"]:
        await send_music(chat_id, tags["music"])
    if tags["photo"]:
        asyncio.create_task(send_nai_image(chat_id, tags["photo"][0], tags["photo"][1]))
    if tags["sticker"]:
        await send_sticker_for(chat_id, tags["sticker"])


async def sticker_image(st):
    """Картинка стикера для модели: статичный стикер или превью анимированного."""
    try:
        if not st.is_animated and not st.is_video:
            target = st
        elif st.thumbnail:
            target = st.thumbnail
        else:
            return None
        buf = io.BytesIO()
        await bot.download(target, destination=buf)
        raw = buf.getvalue()
        mime = "image/webp"
        try:
            from PIL import Image  # pip install pillow (необязательно, но надёжнее)
            img = Image.open(io.BytesIO(raw)).convert("RGBA")
            out = io.BytesIO()
            img.save(out, "PNG")
            raw, mime = out.getvalue(), "image/png"
        except Exception:
            pass
        return mime, base64.b64encode(raw).decode("utf-8")
    except Exception as e:
        print(f"Ошибка загрузки стикера: {e}")
        return None


try:
    from aiogram.types import ReplyParameters
except ImportError:  # старые версии aiogram
    ReplyParameters = None
try:
    from aiogram.types import LinkPreviewOptions
except ImportError:
    LinkPreviewOptions = None

PHOTO_TAG_RE = re.compile(r"\[(фото|селфи):\s*([^\]]{3,400})\]", re.IGNORECASE)
REACTION_TAG_RE = re.compile(r"\[реакция:\s*([^\]\s]{1,8})\s*\]", re.IGNORECASE)
MUSIC_TAG_RE = re.compile(r"\[музыка:\s*([^\]]{3,120})\]", re.IGNORECASE)
WARM_RE = re.compile(r"люблю|скучаю|скучала|обожаю|целую|обнима|любимый|❤|🖤|🥰|😘|💕", re.IGNORECASE)
WANT_IMG_RE = re.compile(r"селфи|фотк[ауи]|скинь фото|пришли фото|покажись|покажи себя", re.IGNORECASE)
NAI_BANNED = re.compile(r"nsfw|nude|naked|sex|explicit|nipple|pussy|penis|cum|genital|topless|underwear|lingerie", re.IGNORECASE)

REACTION_CHOICES = ["🔥", "❤", "😁", "🥰", "😍", "🤔", "😘", "😈", "🤣", "💋", "😎", "🤗", "🙈", "😢", "🥱", "🤨", "🫡", "💘", "👀", "😴"]
SAFE_REACTIONS = {norm_emoji(e) for e in REACTION_CHOICES}

TAG_STATE = {"reaction": False, "photo": False, "music": False}
MUSIC_FORCE = {"v": False}
LAST_USER_MSG = {"id": None}
BURST = {"count": 0, "first_id": None}
NAI_LOCK = asyncio.Lock()
NAI_LAST = {"t": 0.0}


def _keep_first(text: str, rx, allowed: bool) -> str:
    matches = list(rx.finditer(text))
    if not matches:
        return text
    first = matches[0].group(0)
    text = rx.sub("", text)
    if allowed:
        text = text.rstrip() + " " + first
    return text


def enforce_sticker_policy(text: str) -> str:
    """Оставляет только разрешённые теги (по одному каждого вида), остальные вырезает."""
    text = _keep_first(text, STICKER_TAG_RE, STICKER_STATE["allowed"])
    text = _keep_first(text, REACTION_TAG_RE, TAG_STATE["reaction"])
    text = _keep_first(text, PHOTO_TAG_RE, TAG_STATE["photo"])
    text = _keep_first(text, MUSIC_TAG_RE, TAG_STATE["music"])
    text = _keep_first(text, EVENT_TAG_RE, True)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return text or "..."


def extract_tags(raw: str) -> dict:
    out = {"sticker": None, "reaction": None, "photo": None, "music": None, "event": None}
    m = STICKER_TAG_RE.search(raw)
    if m:
        out["sticker"] = m.group(1)
    m = REACTION_TAG_RE.search(raw)
    if m:
        out["reaction"] = m.group(1)
    m = PHOTO_TAG_RE.search(raw)
    if m:
        out["photo"] = (m.group(1).lower(), m.group(2).strip())
    m = MUSIC_TAG_RE.search(raw)
    if m:
        out["music"] = m.group(1).strip()
    m = EVENT_TAG_RE.search(raw)
    if m:
        out["event"] = (m.group(1), m.group(2).strip())
    text = raw
    for rx in (STICKER_TAG_RE, REACTION_TAG_RE, PHOTO_TAG_RE, MUSIC_TAG_RE, EVENT_TAG_RE):
        text = rx.sub("", text)
    text = re.sub(r"(\s*\|\|\|\s*)+$", "", text.strip())
    text = re.sub(r"^(\s*\|\|\|\s*)+", "", text)
    out["text"] = re.sub(r"[ \t]{2,}", " ", text).strip()
    return out


# ───── отношения ─────
def update_relationship(data: dict, text: str = ""):
    """Вызывать ДО обновления last_user_ts и сброса unanswered."""
    rel = data.setdefault("rel", {"close": 60, "state": "normal", "until": 0})
    now = now_ts()
    last = data.get("last_user_ts", 0)
    gap_h = (now - last) / 3600 if last else 0
    unanswered = data.get("unanswered", 0)

    rel["close"] = max(25, min(95, rel.get("close", 60) - min(8, gap_h / 6) + 1))
    if gap_h >= 36 or (gap_h >= 12 and unanswered >= 3):
        rel["state"], rel["until"] = "sulky", now + 2.5 * 3600
    elif gap_h >= 10 or unanswered >= 2:
        rel["state"], rel["until"] = "missed", now + 2 * 3600
    elif rel.get("state") in ("sulky", "missed") and now > rel.get("until", 0):
        rel["state"] = "normal"
    if text and WARM_RE.search(text):  # её тепло сразу оттаивает любую дуту
        rel["state"], rel["until"] = "tender", now + 3 * 3600


def rel_hint(data: dict) -> str:
    rel = data.get("rel") or {}
    state = rel.get("state", "normal")
    if state != "normal" and now_ts() > rel.get("until", 0):
        state = "normal"
    hints = {
        "missed": "Её долго не было, ты скучал и рад её видеть: скажи об этом по-своему, без драмы и упрёков.",
        "sulky": (
            "Её очень долго не было, и ты слегка дуешься в шутку (можно подколоть: «ну наконец-то объявилась»), "
            "но без упрёков, обвинений и давления, и быстро оттаиваешь, как только она ласкова."
        ),
        "tender": "Сейчас между вами особенно тёплый момент: будь мягче и ласковее обычного.",
    }
    close = rel.get("close", 60)
    tier = ""
    if close >= 80:
        tier = " Вы очень близки: нежность между вами естественна и заметна."
    elif close < 45:
        tier = " Вы сейчас чуть отдалились: больше иронии и дистанции, нежность дозируй."
    return (" " + hints[state] if state in hints else "") + tier


# ───── живые приёмы Telegram ─────
def make_typo(part: str):
    words = list(re.finditer(r"[А-Яа-яЁё]{5,}", part))
    if not words:
        return None
    w = random.choice(words)
    word = w.group(0)
    i = random.randint(1, len(word) - 3)
    if word[i] == word[i + 1]:
        return None
    typo_word = word[:i] + word[i + 1] + word[i] + word[i + 2:]
    return part[: w.start()] + typo_word + part[w.end():], word


async def send_text(chat_id: int, text: str, reply_to=None):
    if reply_to:
        try:
            if ReplyParameters:
                await bot.send_message(chat_id=chat_id, text=text, reply_parameters=ReplyParameters(message_id=reply_to))
            else:
                await bot.send_message(chat_id=chat_id, text=text, reply_to_message_id=reply_to)
            return
        except Exception:
            pass
    await bot.send_message(chat_id=chat_id, text=text)


async def set_reaction(chat_id: int, message_id: int, emoji: str):
    e = norm_emoji(emoji)
    if e not in SAFE_REACTIONS:
        return
    try:
        await bot.set_message_reaction(chat_id=chat_id, message_id=message_id, reaction=[ReactionTypeEmoji(emoji=e)])
    except Exception as ex:
        print(f"Ошибка реакции: {ex}")


def pick_quote_target():
    cnt, first, last = BURST["count"], BURST["first_id"], LAST_USER_MSG["id"]
    BURST["count"], BURST["first_id"] = 0, None
    if not last:
        return None
    if cnt >= 2 and random.random() < 0.5:
        return first
    if random.random() < QUOTE_CHANCE:
        return last
    return None


async def send_human_like(chat_id: int, raw_text: str, reply_to=None):
    parts = [p.strip() for p in raw_text.split("|||") if p.strip()][:3]
    if not parts:
        parts = ["..."]

    if random.random() < HESITATE_CHANCE:  # начал печатать, задумался, потом написал
        await bot.send_chat_action(chat_id=chat_id, action="typing")
        await asyncio.sleep(random.uniform(3, 5))
        await asyncio.sleep(random.uniform(3, 7))

    for i, part in enumerate(parts):
        if i > 0:
            await asyncio.sleep(random.uniform(0.3, 0.6))
        await bot.send_chat_action(chat_id=chat_id, action="typing")
        await asyncio.sleep(min(max(len(part) * 0.015, 0.5), 1.5))
        typo = make_typo(part) if random.random() < TYPO_CHANCE else None
        await send_text(chat_id, typo[0] if typo else part, reply_to if i == 0 else None)
        if typo:
            await asyncio.sleep(random.uniform(0.8, 1.8))
            await bot.send_chat_action(chat_id=chat_id, action="typing")
            await asyncio.sleep(0.6)
            await bot.send_message(chat_id=chat_id, text="*" + typo[1])


# ───── музыка ─────
async def send_music(chat_id: int, query: str):
    try:
        q = query.strip()
        url = MUSIC_SEARCH_URL.format(q=quote(q))
        kwargs = {"link_preview_options": LinkPreviewOptions(is_disabled=True)} if LinkPreviewOptions else {}
        await bot.send_message(chat_id=chat_id, text=f"🎧 {q}\n{url}", **kwargs)
    except Exception as e:
        print(f"Ошибка отправки музыки: {e}")


# ───── картинки NovelAI ─────
def build_nai_body(prompt: str, width: int, height: int) -> dict:
    seed = random.randint(1, 2**31 - 1)
    return {
        "input": prompt,
        "model": NAI_MODEL,
        "action": "generate",
        "parameters": {
            "params_version": 4,
            "width": width, "height": height, "scale": 5, "sampler": "k_euler_ancestral", "steps": 28,
            "seed": seed, "n_samples": 1, "ucPreset": 3, "qualityToggle": False,
            "sm": False, "sm_dyn": False, "dynamic_thresholding": False, "controlnet_strength": 1,
            "legacy": False, "add_original_image": False, "cfg_rescale": 0, "noise_schedule": "karras",
            "legacy_v3_extend": False, "uncond_scale": 1, "negative_prompt": NAI_NEGATIVE, "prompt": prompt,
            "reference_image_multiple": [], "reference_information_extracted_multiple": [],
            "reference_strength_multiple": [], "extra_noise_seed": seed,
            "v4_prompt": {"use_coords": False, "use_order": False,
                          "caption": {"base_caption": prompt, "char_captions": []}},
            "v4_negative_prompt": {"use_coords": False, "use_order": False,
                                   "caption": {"base_caption": NAI_NEGATIVE, "char_captions": []}},
        },
    }


async def nai_generate(prompt: str, width: int, height: int):
    """Один запрос без повторов (API NovelAI просит не ретраить и не слать параллельно)."""
    headers = {"Authorization": f"Bearer {NAI_TOKEN}", "Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=120)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(NAI_URL, json=build_nai_body(prompt, width, height), headers=headers) as r:
            if r.status != 200:
                print(f"NovelAI {r.status}: {(await r.text())[:300]}")
                return None
            content = await r.read()
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".png")]
        return z.read(names[0]) if names else None


async def send_nai_image(chat_id: int, kind: str, tags: str):
    if not NAI_TOKEN:
        return
    tags = tags.strip().strip(",")
    if NAI_BANNED.search(tags):
        return
    try:
        async with NAI_LOCK:
            async with LOCK:
                data = load_data()
                img = data.setdefault("img", {"day": "", "n": 0})
                day = now_local().strftime("%Y-%m-%d")
                if img["day"] != day:
                    img["day"], img["n"] = day, 0
                if img["n"] >= NAI_DAILY_LIMIT:
                    return
                img["n"] += 1
                save_data(data)
            wait = 6 - (asyncio.get_event_loop().time() - NAI_LAST["t"])
            if wait > 0:
                await asyncio.sleep(wait)
            if kind == "селфи":
                prompt, w, h = f"{NAI_CHAR}, {tags}, {NAI_STYLE}", 832, 1216
            else:
                prompt, w, h = f"no humans, {tags}, {NAI_STYLE_SCENE}", 1216, 832
            await bot.send_chat_action(chat_id=chat_id, action="upload_photo")
            png = await nai_generate(prompt, w, h)
            NAI_LAST["t"] = asyncio.get_event_loop().time()
        if png:
            await bot.send_photo(chat_id=chat_id, photo=BufferedInputFile(png, filename="photo.png"))
    except Exception as e:
        print(f"Ошибка картинки: {e}")


def pick_seed() -> str:
    seed = random.choice(PING_SEEDS)
    if "песн" in seed:
        MUSIC_FORCE["v"] = True
    return seed


def wants_image(data: dict) -> bool:
    for m in reversed(data.get("messages", [])):
        if m["role"] == "user":
            c = m["content"]
            return not c.startswith("[") and bool(WANT_IMG_RE.search(c))
    return False


def extras_hint(data: dict, automated: bool) -> str:
    out = rel_hint(data)

    r_allow = (not automated) and random.random() < 0.25
    TAG_STATE["reaction"] = r_allow
    if r_allow:
        out += f" Можешь поставить реакцию на её сообщение тегом [реакция: X], X — одно эмодзи из: {' '.join(REACTION_CHOICES)}."

    m_allow = MUSIC_FORCE["v"] or random.random() < 0.05
    MUSIC_FORCE["v"] = False
    TAG_STATE["music"] = m_allow
    if m_allow:
        out += " Можешь поделиться песней тегом [музыка: Исполнитель — Название]: только реальная известная песня, в которой ты уверен, под настроение момента."

    i_allow = False
    asked = False
    if NAI_TOKEN and not automated:
        img = data.get("img") or {}
        used = img.get("n", 0) if img.get("day") == now_local().strftime("%Y-%m-%d") else 0
        if used < NAI_DAILY_LIMIT:
            asked = wants_image(data)
            i_allow = asked or random.random() < IMG_CHANCE
    TAG_STATE["photo"] = i_allow
    if i_allow:
        out += (
            " Можешь прислать ей картинку: [селфи: теги] (ты сам: настроение, действие, место) или [фото: теги] "
            "(то, что ты видишь: чай, окно, сладкое, город; обязательно «no humans»). Внутри 5-12 английских тегов "
            "danbooru через запятую, только безобидное, без пояснений. Не повторяй то, что слал недавно."
        )
        if asked:
            out += " Она просит картинку или фото: пришли."
    out += life_hints(data, automated)
    return out


EVENT_TAG_RE = re.compile(r"\[событие:\s*(\d{4}-\d{2}-\d{2})\s*\|\s*([^\]]{3,100})\]", re.IGNORECASE)
FUTURE_RE = re.compile(
    r"завтра|послезавтра|на выходных|в (?:понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)|"
    r"на следующей неделе|на этой неделе|через \d+|сегодня вечером|на днях|"
    r"\d{1,2}\s*(?:числа|января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)",
    re.IGNORECASE,
)
FALLBACK_MOODS = ["бодрое", "ленивое", "задумчивое", "игривое", "немного уставшее", "спокойное", "слегка раздражённое мелочами"]
LIFE_WHO = "Гето Сугуру, спокойный и обаятельный, любит чай и книги, рядом приёмные дочери Мимико и Нанако"
LIFE_PARTS = ["утро", "день", "вечер", "ночь"]
WEATHER_FORCE = {"v": False}
LATE = {"v": False}
WMO = {
    0: "ясно", 1: "в основном ясно", 2: "переменная облачность", 3: "пасмурно", 45: "туман", 48: "изморозь",
    51: "лёгкая морось", 53: "морось", 55: "сильная морось", 56: "ледяная морось", 57: "ледяная морось",
    61: "небольшой дождь", 63: "дождь", 65: "сильный дождь", 66: "ледяной дождь", 67: "ледяной дождь",
    71: "небольшой снег", 73: "снег", 75: "сильный снег", 77: "снежные зёрна", 80: "ливень", 81: "ливень",
    82: "сильный ливень", 85: "снегопад", 86: "сильный снегопад", 95: "гроза", 96: "гроза с градом", 99: "гроза с градом",
}
WEEKDAYS_SHORT = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


# ───── его жизнь и настроение ─────
def parse_life(txt: str) -> dict:
    m = re.search(r"\{.*\}", txt, re.DOTALL)
    if not m:
        return {}
    obj = json.loads(m.group(0))
    out = {}
    for k in ["mood", "event", "busy"] + LIFE_PARTS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()[:120]
    if out.get("busy") not in LIFE_PARTS:
        out.pop("busy", None)
    return out


async def ensure_life(data: dict):
    now = now_local()
    day = now.strftime("%Y-%m-%d")
    life = data.get("life")
    if life and life.get("day") == day:
        return
    prev = "; ".join(str(life.get(k, "")) for k in ("event", "день", "вечер")) if life else "нет"
    prompt = (
        f"Придумай для персонажа ({LIFE_WHO}) короткий реалистичный распорядок на сегодня "
        f"({DAYS_RU[now.weekday()]}, {now.strftime('%d.%m.%Y')}) вне основного сюжета, без войн и драм: "
        "чем он занят в каждую часть суток и какое у него настроение. Верни ТОЛЬКО JSON без пояснений и markdown:\n"
        '{"mood": "...", "утро": "...", "день": "...", "вечер": "...", "ночь": "...", "event": "...", '
        '"busy": "утро|день|вечер|ночь или пусто"}\n'
        "Каждое значение 3-10 слов, от третьего лица. «event» — одно небольшое забавное или тёплое событие дня. "
        "«busy» — часть суток, когда он сильно занят и может отвечать с задержкой (или пусто). "
        f"Не повторяй вчерашнее: {prev}."
    )
    new = {"day": day}
    try:
        resp = await ai_client.chat.completions.create(
            model=AI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.9,
            max_tokens=LIFE_MAX_TOKENS,
        )
        new.update(parse_life(resp.choices[0].message.content or ""))
    except Exception as e:
        print(f"Ошибка плана дня: {e}")
    if "mood" not in new:
        new["mood"] = random.choice(FALLBACK_MOODS)
    data["life"] = new


def life_line(data: dict) -> str:
    life = data.get("life") or {}
    now = now_local()
    if life.get("day") != now.strftime("%Y-%m-%d"):
        return get_life_state()
    line = life.get(day_part(now)) or get_life_state()
    if life.get("mood"):
        line += f". Твоё настроение сегодня: {life['mood']} (влияет на тон, но без драмы)"
    if life.get("event"):
        line += f". Событие твоего дня: {life['event']}"
    return line


# ───── погода ─────
def format_weather(j: dict) -> str:
    cur, d = j["current"], j["daily"]
    t = round(cur["temperature_2m"])
    desc = WMO.get(cur.get("weather_code"), "")
    parts = [f"{t:+d}°C" + (f", {desc}" if desc else "")]
    wind = cur.get("wind_speed_10m")
    if wind is not None and wind >= 10:
        parts.append(f"ветер {round(wind)} км/ч")
    parts.append(f"сегодня от {round(d['temperature_2m_min'][0]):+d} до {round(d['temperature_2m_max'][0]):+d}")
    pp = (d.get("precipitation_probability_max") or [None])[0]
    if pp is not None and pp >= 40:
        parts.append(f"вероятность осадков {pp}%")
    city = f" ({CITY_NAME})" if CITY_NAME else ""
    return f"у неё{city}: " + ", ".join(parts)


async def ensure_weather(data: dict):
    if not (CITY_LAT and CITY_LON):
        return
    w = data.get("weather") or {}
    if now_ts() - w.get("ts", 0) < WEATHER_TTL_H * 3600:
        return
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={CITY_LAT}&longitude={CITY_LON}"
        "&current=temperature_2m,weather_code,wind_speed_10m"
        "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
        "&forecast_days=1&timezone=auto"
    )
    data["weather"] = {"ts": now_ts(), "text": w.get("text", "")}  # не долбим API при сбоях
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(url) as r:
                if r.status != 200:
                    print(f"Погода {r.status}: {(await r.text())[:200]}")
                    return
                j = await r.json()
        data["weather"]["text"] = format_weather(j)
    except Exception as e:
        print(f"Ошибка погоды: {e}")


# ───── её события ─────
def last_user_text(data: dict) -> str:
    for m in reversed(data.get("messages", [])):
        if m["role"] == "user":
            return "" if m["content"].startswith("[") else m["content"]
    return ""


def calendar_line() -> str:
    now = now_local()
    items = []
    for i in range(1, 8):
        d = now + timedelta(days=i)
        label = {1: "завтра", 2: "послезавтра"}.get(i, WEEKDAYS_SHORT[d.weekday()])
        items.append(f"{label} {d.strftime('%Y-%m-%d')}")
    return (
        f"Календарь для тега [событие]: сегодня {now.strftime('%Y-%m-%d')} ({WEEKDAYS_SHORT[now.weekday()]}); "
        + ", ".join(items) + "."
    )


async def save_event(date_s: str, what: str):
    try:
        d = datetime.strptime(date_s, "%Y-%m-%d").date()
    except ValueError:
        return
    today = now_local().date()
    if d < today or (d - today).days > 90:
        return
    try:
        async with LOCK:
            data = load_data()
            evs = data.setdefault("events", [])
            if any(e["date"] == date_s and e["what"].lower() == what.lower() for e in evs):
                return
            evs.append({"date": date_s, "what": what.strip()[:100], "wished": False, "asked": False})
            cutoff = (today - timedelta(days=4)).strftime("%Y-%m-%d")
            data["events"] = [e for e in evs if e["date"] >= cutoff][-30:]
            save_data(data)
    except Exception as e:
        print(f"Ошибка сохранения события: {e}")


def events_line(data: dict) -> str:
    today = now_local().date()
    items = []
    for e in data.get("events", []):
        delta = (datetime.strptime(e["date"], "%Y-%m-%d").date() - today).days
        if -2 <= delta <= 6:
            when = {-2: "позавчера", -1: "вчера", 0: "сегодня", 1: "завтра"}.get(delta, f"через {delta} дн.")
            items.append(f"{when}: {e['what']}")
    return "; ".join(items)


def pick_event_action(data: dict):
    now = now_local()
    minutes = now.hour * 60 + now.minute
    today = now.date()
    for e in data.get("events", []):
        delta = (today - datetime.strptime(e["date"], "%Y-%m-%d").date()).days
        if delta == 0:
            if not e.get("wished") and 9 * 60 + 30 <= minutes < 19 * 60:
                return "event_wish", e
            if not e.get("asked") and minutes >= 19 * 60 + 30:
                return "event_ask", e
        elif 1 <= delta <= 3 and not e.get("asked") and now.hour >= 10:
            return "event_ask", e
    return None, None


def event_hint(kind: str, e: dict) -> str:
    if kind == "event_wish":
        return (
            f"У неё сегодня: {e['what']}. Напиши первым, коротко пожелай удачи или поддержи по-своему, "
            "без пафоса и без «как дела»."
        )
    return (
        f"У неё было: {e['what']} (дата {e['date']}). Напиши первым и спроси, как прошло, "
        "по-своему и с живым интересом."
    )


def world_block(data: dict) -> str:
    out = ""
    ev = events_line(data)
    if ev:
        out += f"\n\n[ЕЁ БЛИЖАЙШИЕ ПЛАНЫ, упоминай по делу, не навязчиво]: {ev}"
    wt = (data.get("weather") or {}).get("text")
    if wt:
        out += f"\n[ПОГОДА]: {wt}"
    return out


def life_hints(data: dict, automated: bool) -> str:
    out = ""
    if LATE["v"]:
        LATE["v"] = False
        out += " Ты ответил с задержкой: коротко скажи, чем был занят (по плану дня), без длинных извинений."
    if (data.get("weather") or {}).get("text"):
        if WEATHER_FORCE["v"] or random.random() < 0.12:
            out += " Можешь мимоходом упомянуть погоду у неё (она в системной подсказке)."
        else:
            out += " Погоду у неё в этом ответе не упоминай."
    WEATHER_FORCE["v"] = False
    if not automated and FUTURE_RE.search(last_user_text(data)):
        out += " " + calendar_line() + " Если она назвала реальное будущее событие, добавь тег [событие: ГГГГ-ММ-ДД | что]."
    return out


def pick_style_hint(data: dict, automated: bool = False) -> str:
    assistant_msgs = [m["content"] for m in data["messages"] if m["role"] == "assistant"][-6:]
    starts = []
    for m in assistant_msgs:
        words = m.replace("|||", " ").split()[:2]
        if words:
            starts.append(" ".join(words))

    if random.random() < 0.65:
        addr = "В этом ответе вообще не используй ласковых обращений и прозвищ."
    else:
        addr = f"Если уместно, можешь обратиться так: {random.choice(ADDRESS_FORMS)}. Других прозвищ не используй."

    hint = addr + " Построй ответ свежо, своими словами, не повторяя оборотов из последних реплик."
    if TIME_OK["v"]:
        TIME_OK["v"] = False
        hint += " Упомянуть время суток уместно: это твоё приветствие или пожелание."
    elif random.random() < 0.12:
        hint += " О времени суток можно упомянуть мимоходом, без точных цифр, если это к месту."
    else:
        hint += " Не упоминай время, час и время суток в этом ответе (кроме случая, когда она сама спросила о времени)."
    hint += sticker_policy_hint(data)
    hint += extras_hint(data, automated)
    if starts:
        hint += f" Твои последние начала фраз: {starts}. Начни иначе."
    return hint


def build_api_messages(data: dict, custom_user_payload, task_hint: str) -> list:
    sys_prompt = (
        f"{CHARACTER_PROMPT}\n\n"
        f"[ДОЛГОСРОЧНАЯ ПАМЯТЬ О НЕЙ]:\n{data['long_term_facts']}\n\n"
        f"[ЧЕМ ТЫ СЕЙЧАС ЗАНЯТ, упоминай только если уместно]: {life_line(data)}{world_block(data)}"
    )
    api = [{"role": "system", "content": sys_prompt}]

    # история: у сообщений пользователя проставляем реальное время отправки
    for m in data["messages"]:
        content = m["content"]
        if m["role"] == "user" and m.get("ts"):
            content = f"[{fmt_ts(m['ts'])}] {content}"
        api.append({"role": m["role"], "content": content})

    # служебная пометка с текущим временем — в самом конце, где модель её точно заметит
    note = f"[Пометка системы, не часть её сообщения. Для твоей ориентации, вслух без нужды не называй: сейчас {get_time_str()}."
    if task_hint:
        note += f" Задача: {task_hint}"
    note += f" Стиль: {pick_style_hint(data, bool(task_hint))}"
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
    await ensure_life(data)
    await ensure_weather(data)
    api_msgs = build_api_messages(data, custom_user_payload, task_hint)
    resp = await ai_client.chat.completions.create(
        model=AI_MODEL,
        messages=api_msgs,
        temperature=0.85,
        max_tokens=CHAT_MAX_TOKENS,
    )
    print(resp.usage)  # убери, когда убедишься, что расход в норме
    text = clean_ai_output(resp.choices[0].message.content)
    return enforce_sticker_policy(text)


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
        await send_reply(MY_USER_ID, reply)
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
    hint = f"Напиши ей первым прямо сейчас. Повод: {pick_seed()}."
    try:
        async with LOCK:
            data = load_data()
            reply = await ask_suguru(data, task_hint=hint)
            add_msg(data, "assistant", reply)
            data["last_ts"] = now_ts()
            save_data(data)
        await send_reply(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка /write: {e}")


# ───────────────────────── СООБЩЕНИЯ ─────────────────────────
@dp.message(Command("plan"))
async def cmd_plan(message: Message):
    if message.from_user.id != MY_USER_ID:
        return
    async with LOCK:
        data = load_data()
        await ensure_life(data)
        await ensure_weather(data)
        save_data(data)
    life = data.get("life") or {}
    lines = [f"🗓 План на сегодня. Настроение: {life.get('mood', '-')}"]
    for part in LIFE_PARTS:
        lines.append(f"{part}: {life.get(part, '-')}")
    lines.append(f"Событие дня: {life.get('event', '-')}")
    if life.get("busy"):
        lines.append(f"Занят: {life['busy']}")
    lines.append(f"\n📌 Твои события: {events_line(data) or 'нет'}")
    lines.append(f"🌤 Погода: {(data.get('weather') or {}).get('text') or 'не настроена (CITY_LAT/CITY_LON)'}")
    await message.answer("\n".join(lines))


@dp.message(F.sticker)
async def handle_sticker(message: Message):
    if message.from_user.id != MY_USER_ID:
        return

    st = message.sticker
    await maybe_react(message, 0.1)
    LAST_USER_MSG["id"] = message.message_id
    await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")

    desc = f"[Прислала стикер {st.emoji or ''}"
    if st.set_name:
        desc += f" из набора «{st.set_name}»"
    desc += "]"

    parts = [{"type": "text", "text": desc}]
    img = await sticker_image(st)
    if img:
        mime, b64 = img
        parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
    payload = {"role": "user", "content": parts}

    STICKER_STATE["boost"] = True
    try:
        async with LOCK:
            data = load_data()
            add_stickers_to_pool(data, [st])
            reply = await ask_suguru(data, custom_user_payload=payload)
            add_msg(data, "user", desc)
            add_msg(data, "assistant", reply)
            update_relationship(data, message.text or message.caption or "")
            data["last_ts"] = data["last_user_ts"] = now_ts()
            data["unanswered"] = 0
            schedule_ping(data)
            save_data(data)
            stamp = data["last_ts"]
        await send_reply(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка стикера: {e}")
        return

    if st.set_name:
        asyncio.create_task(load_sticker_set(st.set_name))
    asyncio.create_task(update_long_term_memory())
    asyncio.create_task(maybe_followup(stamp))


@dp.message(F.photo)
async def handle_photo(message: Message):
    if message.from_user.id != MY_USER_ID:
        return

    await maybe_react(message, 0.35)
    LAST_USER_MSG["id"] = message.message_id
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
            update_relationship(data, message.text or message.caption or "")
            data["last_ts"] = data["last_user_ts"] = now_ts()
            data["unanswered"] = 0
            schedule_ping(data)
            save_data(data)
            stamp = data["last_ts"]
        await send_reply(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка фото: {e}")
        return

    asyncio.create_task(update_long_term_memory())
    asyncio.create_task(maybe_followup(stamp))


REPLY_GEN = {"n": 0}


@dp.message(F.text)
async def handle_text(message: Message):
    if message.from_user.id != MY_USER_ID:
        return

    await maybe_react(message, 0.15)
    LAST_USER_MSG["id"] = message.message_id
    BURST["count"] += 1
    if BURST["first_id"] is None:
        BURST["first_id"] = message.message_id

    async with LOCK:
        data = load_data()
        add_msg(data, "user", message.text)
        update_relationship(data, message.text or message.caption or "")
        data["last_ts"] = data["last_user_ts"] = now_ts()
        data["unanswered"] = 0
        schedule_ping(data)
        save_data(data)

    # если она пишет несколькими сообщениями подряд, ответит один раз на всё
    REPLY_GEN["n"] += 1
    asyncio.create_task(reply_after_delay(REPLY_GEN["n"]))


async def reply_after_delay(gen: int):
    busy_chance = BUSY_CHANCE
    try:
        busy_part = (load_data().get("life") or {}).get("busy")
        if busy_part and busy_part == day_part(now_local()):
            busy_chance = 0.25
    except Exception:
        pass
    busy = random.random() < busy_chance
    delay = random.uniform(*BUSY_DELAY) if busy else random.uniform(*READ_DELAY)
    await asyncio.sleep(delay)
    if gen != REPLY_GEN["n"]:
        return  # пришло новое сообщение: ответ будет по нему
    LATE["v"] = busy

    try:
        await bot.send_chat_action(chat_id=MY_USER_ID, action="typing")
        async with LOCK:
            data = load_data()
            reply = await ask_suguru(data)
            add_msg(data, "assistant", reply)
            data["last_ts"] = now_ts()
            save_data(data)
            stamp = data["last_ts"]
        await send_reply(MY_USER_ID, reply)
    except Exception as e:
        print(f"Ошибка ответа: {e}")
        return

    asyncio.create_task(update_long_term_memory())
    asyncio.create_task(maybe_followup(stamp))


# ───────────────────────── ПРОАКТИВНЫЕ СООБЩЕНИЯ ─────────────────────────
MORNING_ANGLES = [
    "просто пожелай доброго утра по-своему, коротко",
    "подколи, что она, наверное, ещё не проснулась",
    "скажи, что подумал о ней, как только проснулся",
    "поделись, что у тебя за окном или в чашке с утра",
    "пожелай хорошего дня и зацепись за что-то из её планов",
    "ворчливо-ласково: утро, а ты уже скучаешь",
    "спроси, как спалось, но не банально, с деталью",
]

NIGHT_ANGLES = [
    "пожелай спокойной ночи тихо и тепло",
    "подколи, что пора спать, и сам не торопись заканчивать разговор",
    "скажи, что хотел бы пожелать ей спокойной ночи лично",
    "коротко: пусть ей приснится что-то хорошее",
    "признайся, что день был длинным и хорошо, что она есть",
    "шутливо потребуй отложить телефон",
]


def plan_day(data: dict) -> dict:
    now = now_local()
    shifted = now - timedelta(hours=4)  # новый «день» начинается в 04:00
    day_key = shifted.strftime("%Y-%m-%d")
    plan = data.get("plan")
    if plan and plan.get("day") == day_key:
        return plan
    base = datetime.strptime(day_key, "%Y-%m-%d").replace(tzinfo=ZoneInfo(TIMEZONE))
    m_ts = (base + timedelta(minutes=random.randint(*MORNING_MIN))).timestamp()
    n_ts = (base + timedelta(minutes=random.randint(*NIGHT_MIN))).timestamp()
    plan = {
        "day": day_key,
        "day_start": base.timestamp(),
        "morning_ts": m_ts,
        "morning_deadline": m_ts + 2 * 3600,
        "morning_done": False,
        "night_ts": n_ts,
        "night_deadline": n_ts + 90 * 60,
        "night_done": False,
    }
    data["plan"] = plan
    return plan


def anchor_near(plan: dict, now: float) -> bool:
    for key in ("morning", "night"):
        if not plan[f"{key}_done"] and 0 <= plan[f"{key}_ts"] - now < 3600:
            return True
    return False


async def proactive_loop():
    while True:
        await asyncio.sleep(120)
        try:
            kind = None
            ev_item = None
            async with LOCK:
                data = load_data()
                plan = plan_day(data)
                now = now_ts()
                un = data.get("unanswered", 0)

                # утреннее приветствие
                if not plan["morning_done"] and plan["morning_ts"] <= now < plan["morning_deadline"]:
                    if data.get("last_user_ts", 0) >= plan["day_start"] + 5 * 3600:
                        plan["morning_done"] = True  # она уже написала сегодня первой
                    elif un < ANCHOR_MAX_UNANSWERED:
                        kind = "morning"

                # пожелание спокойной ночи
                if kind is None and not plan["night_done"] and plan["night_ts"] <= now < plan["night_deadline"]:
                    if now - data["last_ts"] < 8 * 60:
                        plan["night_ts"] = now + 10 * 60  # они сейчас болтают, подождём
                    elif un < ANCHOR_MAX_UNANSWERED:
                        kind = "night"

                # события из её жизни: пожелание удачи и «как прошло?»
                if kind is None and not in_quiet_hours() and un < ANCHOR_MAX_UNANSWERED \
                        and now - data["last_ts"] >= 10 * 60:
                    ev_kind, ev_item = pick_event_action(data)
                    if ev_kind:
                        kind = ev_kind

                # обычная инициатива в течение дня
                if kind is None and not in_quiet_hours():
                    if un < PING_MAX_UNANSWERED and now >= data.get("next_ping_ts", 0) and not anchor_near(plan, now):
                        kind = "ping"

                if kind is None:
                    save_data(data)
                    continue

                recent = [m["content"] for m in data["messages"] if m["role"] == "assistant"][-3:]
                silent_h = int((now - data["last_ts"]) / 3600)
                if kind == "morning":
                    hint = (
                        "Сейчас утро, и ты первым пишешь ей доброе утро, но по-своему, не шаблонно. "
                        f"Подход: {random.choice(MORNING_ANGLES)}. Коротко. Недавние твои фразы не повторяй: {recent}"
                    )
                    TIME_OK["v"] = True
                    WEATHER_FORCE["v"] = random.random() < 0.5
                elif kind == "night":
                    hint = (
                        "Уже поздно, и ты первым желаешь ей спокойной ночи, но по-своему, не шаблонно. "
                        f"Подход: {random.choice(NIGHT_ANGLES)}. Коротко. Недавние твои фразы не повторяй: {recent}"
                    )
                    TIME_OK["v"] = True
                elif kind in ("event_wish", "event_ask"):
                    hint = event_hint(kind, ev_item)
                else:
                    hint = (
                        f"Она не отвечает уже около {silent_h} ч. Напиши первым, коротко и естественно. "
                        f"Повод: {pick_seed()}. "
                        f"Твои последние заходы (НЕ повторяй их по смыслу): {recent}"
                    )

                reply = await ask_suguru(data, task_hint=hint)
                add_msg(data, "assistant", reply)
                data["last_ts"] = now_ts()
                data["unanswered"] = data.get("unanswered", 0) + 1
                if kind == "morning":
                    plan["morning_done"] = True
                elif kind == "night":
                    plan["night_done"] = True
                elif kind == "event_wish":
                    ev_item["wished"] = True
                elif kind == "event_ask":
                    ev_item["asked"] = True
                schedule_ping(data)
                save_data(data)

            await send_reply(MY_USER_ID, reply)
        except Exception as e:
            print(f"Ошибка proactive_loop: {e}")


async def main():
    print(f"Сугуру онлайн! Модель: {AI_MODEL} | URL: {AI_BASE_URL}")
    await preload_sticker_sets()
    asyncio.create_task(proactive_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
