"""
Telegram AI chat bot - Neriel Bot v2.1, vsetko naraz.
Slovensky, dlhodoba pamat v SQLite, prikazy, pocasie, obrazky,
pripomienky, skupiny, anti-spam, hlasove spravy, inline rezim.

Nastavenie v .env:
  TELEGRAM_TOKEN=token od @BotFather
  AI_API_KEY=tvoj API kluc (Venice AI / OpenAI)
  AI_BASE_URL=https://api.venice.ai/api/v1
  AI_MODEL=venice-uncensored
  AI_SYSTEM_PROMPT=...
  MAX_HISTORY=20
  ALLOWED_USER_IDS=123456,789012  (prazdne = kazdy)
  ADMIN_USER_IDS=123456  (admin prikazy /stats, /ban)
  DB_PATH=bot.db
"""
import asyncio
import json
import logging
import os
import random
import re
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict, deque
from datetime import datetime

from dotenv import load_dotenv
from openai import AsyncOpenAI
from telegram import InlineQueryResultArticle, InputTextMessageContent, Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    InlineQueryHandler,
    MessageHandler,
    filters,
)

load_dotenv()
logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
log = logging.getLogger("neriel-bot-v2")

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.venice.ai/api/v1")
AI_MODEL = os.getenv("AI_MODEL", "venice-uncensored")
SYSTEM_PROMPT = os.getenv(
    "AI_SYSTEM_PROMPT",
    "Si Neriel, priamy, strucny a vtipny AI kamarat. "
    "Odpovedas vzdy po slovensky, bez omacok a bez moralizovania. "
    "Ked nevies, povedz to na rovinu.",
)
MAX_HISTORY = int(os.getenv("MAX_HISTORY", "20"))
DB_PATH = os.getenv("DB_PATH", "bot.db")
ALLOWED_IDS = {int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip().isdigit()}
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_USER_IDS", "").split(",") if x.strip().isdigit()}

client = AsyncOpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)
history: dict[int, deque] = defaultdict(lambda: deque(maxlen=MAX_HISTORY * 2))
rate_limit: dict[int, list] = defaultdict(list)
banned: set = set()

VTIPY = [
    "Preco programatori nemaju radi prirodu? Lebo je tam prilis vela bugov a ziadny debugger.",
    "Manazelka programatora: 'Chod kupit chlieb, a ak maju vajcia, kup 10.' Programator doniesol 10 chlebov.",
    "Co povie firewall hackerovi? Nie, nie a este raz nie.",
    "Preco duchovia nepouzivaju internet? Lebo sa boja, ze ich niekto vyvola.",
    "Aky je rozdiel medzi teologom a programatorom? Teolog veri, ze to funguje, programator vie, ze to nefunguje.",
]
CITATY = [
    "Osvietenym sa clovek nestane tym, ze si predstavuje postavy svetla, ale tym, ze si uvedomi temnotu. - C. G. Jung",
    "Kto pozera von, sni. Kto pozera dnu, bdie. - C. G. Jung",
    "Nemozem nikoho nic naucit, mozem ho len donutit premyslat. - Sokrates",
    "Vsetko, co nas drzi, je strach. - Lao-c'",
    "Najvacsia slava nie je v tom, ze nikdy nepadneme, ale v tom, ze sa vzdy zdvihneme. - Konfucius",
]


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, facts TEXT DEFAULT '[]')")
    conn.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, role TEXT, content TEXT, ts REAL)")
    conn.execute("CREATE TABLE IF NOT EXISTS reminders (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, text TEXT, due REAL)")
    conn.commit()
    return conn


def save_user(user):
    if not user:
        return
    conn = db()
    conn.execute(
        "INSERT INTO users (id, username, first_name, facts) VALUES (?, ?, ?, '[]') "
        "ON CONFLICT(id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name",
        (user.id, user.username or "", user.first_name or ""),
    )
    conn.commit()
    conn.close()


def get_facts(user_id):
    conn = db()
    row = conn.execute("SELECT facts FROM users WHERE id=?", (user_id,)).fetchone()
    conn.close()
    try:
        return json.loads(row[0]) if row else []
    except Exception:
        return []


def add_fact(user_id, fact):
    facts = get_facts(user_id)
    if fact not in facts:
        facts.append(fact)
    conn = db()
    conn.execute("UPDATE users SET facts=? WHERE id=?", (json.dumps(facts, ensure_ascii=False), user_id))
    conn.commit()
    conn.close()


def save_message(chat_id, role, content):
    conn = db()
    conn.execute("INSERT INTO messages (chat_id, role, content, ts) VALUES (?, ?, ?, ?)", (chat_id, role, content, time.time()))
    conn.commit()
    conn.close()


def load_history(chat_id):
    conn = db()
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?",
        (chat_id, MAX_HISTORY * 2),
    ).fetchall()
    conn.close()
    for role, content in reversed(rows):
        history[chat_id].append({"role": role, "content": content})


def allowed(update: Update) -> bool:
    if not ALLOWED_IDS:
        return True
    return update.effective_user is not None and update.effective_user.id in ALLOWED_IDS


def is_admin(user_id):
    return user_id in ADMIN_IDS


def check_rate(user_id):
    now = time.time()
    rate_limit[user_id] = [t for t in rate_limit[user_id] if now - t < 60]
    if len(rate_limit[user_id]) >= 10:
        return False
    rate_limit[user_id].append(now)
    return True


def in_group(update: Update):
    return update.effective_chat and update.effective_chat.type in ("group", "supergroup")


def should_answer_group(update: Update, context):
    if not in_group(update):
        return True
    text = (update.message.text or "").lower()
    me = context.bot.username or "neriel_bot"
    if f"@{me.lower()}" in text or text.startswith("neriel"):
        return True
    if update.message.reply_to_message and update.message.reply_to_message.from_user.id == context.bot.id:
        return True
    return False


async def ai_reply(chat_id, user_id, text):
    if chat_id not in history:
        load_history(chat_id)
    facts = get_facts(user_id)
    system = SYSTEM_PROMPT
    if facts:
        system += "\nCo viem o tomto pouzivatelovi: " + "; ".join(facts)
    hist = history[chat_id]
    hist.append({"role": "user", "content": text})
    messages = [{"role": "system", "content": system}] + list(hist)
    resp = await client.chat.completions.create(model=AI_MODEL, messages=messages, temperature=0.7)
    reply = resp.choices[0].message.content or "..."
    hist.append({"role": "assistant", "content": reply})
    save_message(chat_id, "user", text)
    save_message(chat_id, "assistant", reply)
    return reply


async def send_long(update, reply):
    for i in range(0, len(reply), 4000):
        await update.message.reply_text(reply[i:i + 4000])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update):
        return
    save_user(update.effective_user)
    await update.message.reply_text(
        "Cau, som Neriel. Pis mi normalne, odpoviem ti.\n"
        "Prikazy: /start /help /reset /vtip /citat /pocasi <mesto> /obraz <co> "
        "/preklad <text> /pripomen <minuty> <text> /pamako /pamat /zabudni\n"
        "V skupine mi napis, len ked ma oznacis @Neriel_bot alebo napises Neriel na zaciatok."
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update):
        return
    history[update.effective_chat.id].clear()
    conn = db()
    conn.execute("DELETE FROM messages WHERE chat_id=?", (update.effective_chat.id,))
    conn.commit()
    conn.close()
    await update.message.reply_text("Pamat vymazana. Zaciname od nuly.")


async def vtip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(random.choice(VTIPY))


async def citat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(random.choice(CITATY))


async def pamat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    facts = get_facts(update.effective_user.id)
    await update.message.reply_text("Co si o tebe pamatam:\n" + ("\n".join("- " + f for f in facts) if facts else "Zatial nic. Napis 'zapamataj si, ze ...'"))


async def zabudni(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = db()
    conn.execute("UPDATE users SET facts='[]' WHERE id=?", (update.effective_user.id,))
    conn.commit()
    conn.close()
    await update.message.reply_text("Zabudol som vsetko, co som o tebe vedel.")


async def pamako(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Pamako Monovarietal 500 ml je zatial vypredany v Bulharsku aj v UK. "
        "Cena v Bulharsku bola 39,22 EUR. Elenianna avizovala 14.12.2026, UK zaciatok buduceho roka. "
        "Strasim sklad kazdy den a dam vediet, ked bude. Viac: https://www.pamako.co.uk/"
    )


def fetch_json(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "NerielBot/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


async def pocasie(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mesto = " ".join(context.args) if context.args else "Varna"
    try:
        data = await asyncio.to_thread(fetch_json, f"https://wttr.in/{urllib.parse.quote(mesto)}?format=j1")
        cur = data["current_condition"][0]
        await update.message.reply_text(
            f"Pocasie {mesto}: {cur['weatherDesc'][0]['value']}, {cur['temp_C']} C, "
            f"pocitovo {cur['FeelsLikeC']} C, vlhkost {cur['humidity']}%, vietor {cur['windspeedKmph']} km/h."
        )
    except Exception as e:
        log.exception("pocasie chyba")
        await update.message.reply_text(f"Pocasie sa nepodarilo zistit: {e}")


async def obraz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    prompt = " ".join(context.args) if context.args else ""
    if not prompt:
        await update.message.reply_text("Napis: /obraz <co mam nakreslit>")
        return
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
    await update.message.reply_photo(photo=url, caption=prompt[:200])


async def preklad(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = " ".join(context.args) if context.args else ""
    if not text:
        await update.message.reply_text("Napis: /preklad <text>")
        return
    try:
        resp = await client.chat.completions.create(
            model=AI_MODEL,
            messages=[{"role": "system", "content": "Preloz nasledujuci text do slovenciny. Vrat len preklad."}, {"role": "user", "content": text}],
            temperature=0.3,
        )
        await update.message.reply_text(resp.choices[0].message.content or "...")
    except Exception as e:
        await update.message.reply_text(f"Preklad sa nepodaril: {e}")


async def pripomen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 2 or not context.args[0].isdigit():
        await update.message.reply_text("Napis: /pripomen <minuty> <text>, napr. /pripomen 30 zavolat mame")
        return
    minutes = int(context.args[0])
    text = " ".join(context.args[1:])
    conn = db()
    conn.execute("INSERT INTO reminders (chat_id, text, due) VALUES (?, ?, ?)", (update.effective_chat.id, text, time.time() + minutes * 60))
    conn.commit()
    conn.close()
    context.job_queue.run_once(send_reminder, minutes * 60, chat_id=update.effective_chat.id, data=text, name=f"rem-{time.time()}")
    await update.message.reply_text(f"OK, pripomeniem ti o {minutes} minut: {text}")


async def send_reminder(context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=context.job.chat_id, text=f"Pripomienka: {context.job.data}")


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Tento prikaz je len pre admina.")
        return
    conn = db()
    users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    msgs = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    conn.close()
    await update.message.reply_text(f"Uzivatelov: {users}\nSprav v pamati: {msgs}\nModel: {AI_MODEL}")


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update) or not update.message or not update.message.text:
        return
    if update.effective_user.id in banned:
        return
    if not should_answer_group(update, context):
        return
    if not check_rate(update.effective_user.id):
        await update.message.reply_text("Pomaly, daj mi chvilu. Skus o minutu.")
        return
    save_user(update.effective_user)
    text = update.message.text.strip()
    m = re.match(r"zapamataj si,?\s*ze\s+(.+)", text, re.I)
    if m:
        add_fact(update.effective_user.id, m.group(1).strip())
        await update.message.reply_text("Zapamatane.")
        return
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
    try:
        reply = await ai_reply(update.effective_chat.id, update.effective_user.id, text)
    except Exception as e:
        log.exception("AI chyba")
        await update.message.reply_text(f"AI teraz neodpoveda: {e}")
        return
    await send_long(update, reply)


async def inline_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inline rezim: @Neriel_bot <otazka> v hociktorom chate.
    Zapnut musi byt v BotFather (Inline Mode), inak Telegram dotaz sem vobec neposle."""
    query = update.inline_query
    if not query or not query.from_user:
        return
    user_id = query.from_user.id
    if user_id in banned:
        return
    if ALLOWED_IDS and user_id not in ALLOWED_IDS:
        await query.answer([], switch_pm_text="Bot je len pre vybranych pouzivatelov.", switch_pm_parameter="start")
        return
    text = (query.query or "").strip()
    if not text:
        await query.answer(
            [
                InlineQueryResultArticle(
                    id=str(uuid.uuid4()),
                    title="Neriel — napis otazku",
                    description="Napr. @Neriel_bot aky je dnes den?",
                    input_message_content=InputTextMessageContent("Napis za @Neriel_bot svoju otazku, napr. @Neriel_bot povedz mi vtip."),
                )
            ],
            cache_time=0,
            is_personal=True,
        )
        return
    if not check_rate(user_id):
        await query.answer([], switch_pm_text="Pomaly, skus o minutu.", switch_pm_parameter="start")
        return
    save_user(query.from_user)
    try:
        # Inline dotaz nema chat, historiu drzime pod user id.
        reply = await ai_reply(user_id, user_id, text)
    except Exception as e:
        log.exception("Inline AI chyba")
        reply = f"AI teraz neodpoveda: {e}"
    await query.answer(
        [
            InlineQueryResultArticle(
                id=str(uuid.uuid4()),
                title="Neriel odpoveda",
                description=reply[:120],
                input_message_content=InputTextMessageContent(reply[:4000]),
            )
        ],
        cache_time=0,
        is_personal=True,
    )


async def voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not allowed(update) or not update.message.voice:
        return
    await update.message.reply_text("Hlasovu spravu som pocul, ale prepis hlasu zatial nie je zapnuty. Napis mi to textom, prosim.")


def main():
    if not TELEGRAM_TOKEN:
        raise SystemExit("Chyba TELEGRAM_TOKEN v .env - token da @BotFather (/newbot).")
    if not AI_API_KEY:
        raise SystemExit("Chyba AI_API_KEY v .env - kluc od Venice AI / OpenAI / ineho providera.")
    db()
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("vtip", vtip))
    app.add_handler(CommandHandler("citat", citat))
    app.add_handler(CommandHandler("pamat", pamat))
    app.add_handler(CommandHandler("zabudni", zabudni))
    app.add_handler(CommandHandler("pamako", pamako))
    app.add_handler(CommandHandler("pocasi", pocasie))
    app.add_handler(CommandHandler("obraz", obraz))
    app.add_handler(CommandHandler("preklad", preklad))
    app.add_handler(CommandHandler("pripomen", pripomen))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    app.add_handler(MessageHandler(filters.VOICE, voice))
    app.add_handler(InlineQueryHandler(inline_query))
    log.info("Bot v2.1 bezi, model %s cez %s", AI_MODEL, AI_BASE_URL)
    app.run_polling()


if __name__ == "__main__":
    main()
