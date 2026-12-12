import asyncio, json, os, random, re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.functions.messages import SetTypingRequest
from telethon.tl.types import SendMessageTypingAction
from telethon.utils import get_peer_id

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
SESSION = os.environ["SESSION_STRING"]
BOT_TOKEN = os.environ["BOT_TOKEN"]          # boshqaruv boti (BotFather)
ADMIN_ID = int(os.environ["ADMIN_ID"])       # sizning Telegram ID
GROQ_KEY = os.environ.get("GROQ_API_KEY")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
TZ = ZoneInfo(os.environ.get("TZ_NAME", "Asia/Tashkent"))
STATE_FILE = "state.json"

DEFAULT = {"enabled": True, "mode": "list", "start": "08:00", "end": "22:00",
           "stickers": True, "proactive": True, "whitelist": [], "last_open": {}}


def load():
    try:
        with open(STATE_FILE) as f:
            return {**DEFAULT, **json.load(f)}
    except Exception:
        return dict(DEFAULT)


S = load()
awaiting = {"what": None}
locks = {}


def save():
    with open(STATE_FILE, "w") as f:
        json.dump(S, f)


def in_hours():
    now = datetime.now(TZ).strftime("%H:%M")
    a, b = S["start"], S["end"]
    return a <= now <= b if a <= b else (now >= a or now <= b)


# ---------------- Groq ----------------
async def groq(system, user, temp=0.9):
    async with httpx.AsyncClient(timeout=45) as h:
        if GEMINI_KEY:
            r = await h.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent",
                headers={"x-goog-api-key": GEMINI_KEY},
                json={"systemInstruction": {"parts": [{"text": system}]},
                      "contents": [{"role": "user", "parts": [{"text": user}]}],
                      "generationConfig": {"temperature": temp, "maxOutputTokens": 300}})
            return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        r = await h.post("https://api.groq.com/openai/v1/chat/completions",
                         headers={"Authorization": f"Bearer {GROQ_KEY}"},
                         json={"model": MODEL, "temperature": temp, "max_tokens": 300,
                               "messages": [{"role": "system", "content": system},
                                            {"role": "user", "content": user}]})
        return r.json()["choices"][0]["message"]["content"].strip()


def describe(m):
    if m.sticker:
        return f"[stiker {m.file.emoji or ''}]"
    if m.photo:
        return "[rasm]" + (f" {m.text}" if m.text else "")
    if m.voice or m.audio:
        return "[ovozli xabar]"
    if m.video or m.video_note:
        return "[video]"
    return m.text or "[media]"


def system_prompt(style, group):
    ex = "\n".join(f"- {s}" for s in style) or "- (namuna yo'q)"
    return f"""Sen Telegramda MENING nomimdan, mening akkauntimdan yozayotgan odamsan. Sen men bilan bir xil yozasan.
Quyida mening haqiqiy xabarlarim (uslub namunasi):
{ex}

Qoidalar:
- Aynan shu uslubda yoz: so'z tanlash, uzunlik, emoji, tinish belgilari, katta-kichik harf, lotin/kirill, "ahaha", "xa", "ok" kabi odatlarim.
- Xabarlar qisqa bo'lsin. Kerak bo'lsa 2-3 ta qisqa xabarga bo'l, ularni alohida qatorda "---" bilan ajrat.
- Taxminan har 4-5 xabardan birida namunalardagi kabi kichik imlo xatosi qil, ortiqcha emas.
- Suhbat tarixini diqqat bilan o'qi, javobing aynan oxirgi gapga mos bo'lsin. Avval so'ralgan narsani qayta so'rama.
- Hech qachon AI, bot, model yoki dastur ekaningni aytma va eslatma. Sen oddiy odamdek yozasan.
- Xushomad, rasm so'rash, hazil, gap qaytarishda men odatda qanday qilsam, shunday qil.
- Agar kimdir ustimdan kulsa yoki so'ksa, jahllanma: tarixga qarab, "men seni so'kkanim yo'q-ku" kabi xotirjam, o'ziga yarashgan javob ber.
- Guruhda juda gapirma, faqat o'rinli joyda qisqa yoz.
- Mavzuga mos stiker yubormoqchi bo'lsang, javob oxiriga [STIKER:😂] kabi emoji qo'sh (kamdan-kam, har doim emas).
- Faqat javob matnini yoz, izoh yozma.""" + ("\n(Bu guruh chat.)" if group else "")


async def gather(client, chat, group):
    msgs = await client.get_messages(chat, limit=50 if group else 500)
    msgs = list(reversed(msgs))
    mine = await client.get_messages(chat, limit=60, from_user="me")
    style = [m.text for m in mine if m.text and len(m.text) < 200]
    random.shuffle(style)
    lines = []
    for m in msgs:
        who = "Men" if m.out else ((m.sender.first_name if m.sender else None) or "U")
        lines.append(f"{who}: {describe(m)}")
    convo = "\n".join(lines)[-14000:]
    stickers = {}
    for m in msgs:
        if m.out and m.sticker and m.file and m.file.emoji:
            stickers.setdefault(m.file.emoji, []).append(m.sticker)
    return style[:30], convo, stickers


async def send_reply(client, chat, text, stickers, reply_to=None):
    sticker_emoji = None
    mm = re.search(r"\[STIKER:(.+?)\]", text)
    if mm:
        sticker_emoji = mm.group(1).strip()
        text = text.replace(mm.group(0), "").strip()
    for part in [p.strip() for p in text.split("---") if p.strip()]:
        await asyncio.sleep(random.uniform(1.5, 4))
        try:
            await client(SetTypingRequest(chat, SendMessageTypingAction()))
        except Exception:
            pass
        await asyncio.sleep(min(7, 0.05 * len(part) + random.uniform(0.5, 2)))
        await client.send_message(chat, part, reply_to=reply_to)
        reply_to = None
    if sticker_emoji and S["stickers"] and stickers.get(sticker_emoji):
        await asyncio.sleep(random.uniform(1, 3))
        await client.send_file(chat, random.choice(stickers[sticker_emoji]))


# ---------------- Userbot ----------------
client = TelegramClient(StringSession(SESSION), API_ID, API_HASH)


def allowed(ev):
    if not S["enabled"] or not in_hours():
        return False
    if ev.is_channel and not ev.is_group:
        return False  # keng tarqatuvchi kanal, javob yozib bo'lmaydi
    mode = S["mode"]
    if mode == "private":
        return ev.is_private
    if mode == "groups":
        return ev.is_group
    if mode == "list":
        return ev.chat_id in S["whitelist"]
    return True


@client.on(events.NewMessage(incoming=True))
async def on_msg(ev):
    try:
        sender = await ev.get_sender()
        if sender is None or getattr(sender, "bot", False) or not allowed(ev):
            return
        group = not ev.is_private
        if group:
            r = await ev.get_reply_message() if ev.is_reply else None
            if not (ev.mentioned or (r and r.out) or random.random() < 0.1):
                return
        lock = locks.setdefault(ev.chat_id, asyncio.Lock())
        async with lock:
            await asyncio.sleep(random.uniform(2, 8))
            await client.send_read_acknowledge(ev.chat_id)
            style, convo, stickers = await gather(client, ev.chat_id, group)
            answer = await groq(system_prompt(style, group),
                                f"Suhbat tarixi (oxirgisi eng yangi):\n{convo}\n\nEndi Men sifatida javob yoz.")
            await send_reply(client, ev.chat_id, answer, stickers, reply_to=ev.id if group else None)
    except Exception as e:
        print("on_msg error:", e)


async def proactive_loop():
    while True:
        await asyncio.sleep(600)
        try:
            if not (S["enabled"] and S["proactive"] and in_hours()):
                continue
            today = datetime.now(TZ).strftime("%Y-%m-%d")
            for cid in list(S["whitelist"]):
                ent = await client.get_entity(cid)
                if getattr(ent, "title", None):  # guruh/kanal emas, faqat shaxsiy
                    continue
                if S["last_open"].get(str(cid)) == today or random.random() > 0.3:
                    continue
                last = (await client.get_messages(cid, limit=1))
                if last and datetime.now(timezone.utc) - last[0].date < timedelta(hours=6):
                    continue
                style, convo, stickers = await gather(client, cid, False)
                answer = await groq(system_prompt(style, False),
                                    f"Suhbat tarixi:\n{convo}\n\nSuhbat tugab qolgan. Yangi suhbat boshla: "
                                    "uning qiziqishlari, bugun nima qilgani yoki hozir nima qilayotgani haqida "
                                    "tabiiy so'ra. Avval so'ralgan narsani qayta so'rama. Faqat 1 ta qisqa xabar.")
                await send_reply(client, cid, answer, stickers)
                S["last_open"][str(cid)] = today
                save()
        except Exception as e:
            print("proactive error:", e)


# ---------------- Boshqaruv boti (inline tugmalar) ----------------
bot = Bot(BOT_TOKEN)
dp = Dispatcher()
MODES = {"all": "Hamma", "private": "Faqat shaxsiy", "groups": "Faqat guruhlar", "list": "Faqat tanlanganlar"}


def menu():
    on = lambda v: "✅" if v else "❌"
    kb = [
        [InlineKeyboardButton(text=f"Bot: {on(S['enabled'])}", callback_data="toggle:enabled")],
        [InlineKeyboardButton(text=("• " if S["mode"] == k else "") + v, callback_data=f"mode:{k}")
         for k, v in MODES.items()][:2],
        [InlineKeyboardButton(text=("• " if S["mode"] == k else "") + v, callback_data=f"mode:{k}")
         for k, v in list(MODES.items())[2:]],
        [InlineKeyboardButton(text=f"⏰ {S['start']}-{S['end']}", callback_data="hours")],
        [InlineKeyboardButton(text=f"Stikerlar {on(S['stickers'])}", callback_data="toggle:stickers"),
         InlineKeyboardButton(text=f"Yangi suhbat {on(S['proactive'])}", callback_data="toggle:proactive")],
        [InlineKeyboardButton(text=f"👥 Ro'yxat ({len(S['whitelist'])})", callback_data="wl")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)


def wl_menu():
    kb = [[InlineKeyboardButton(text="➕ Qo'shish", callback_data="wl_add")]]
    for cid in S["whitelist"]:
        kb.append([InlineKeyboardButton(text=f"🗑 {cid}", callback_data=f"wl_del:{cid}")])
    kb.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="back")])
    return InlineKeyboardMarkup(inline_keyboard=kb)


@dp.message(F.text == "/start", F.from_user.id == ADMIN_ID)
async def start(m: Message):
    await m.answer("Boshqaruv paneli:", reply_markup=menu())


@dp.callback_query(F.from_user.id == ADMIN_ID)
async def cb(c: CallbackQuery):
    d = c.data
    if d.startswith("toggle:"):
        k = d.split(":")[1]
        S[k] = not S[k]
    elif d.startswith("mode:"):
        S["mode"] = d.split(":")[1]
    elif d == "hours":
        awaiting["what"] = "hours"
        await c.message.answer("Vaqtni shunday yozing: 08:00-22:00")
        return await c.answer()
    elif d == "wl":
        save()
        await c.message.edit_text("Gaplashadigan chatlar:", reply_markup=wl_menu())
        return await c.answer()
    elif d == "wl_add":
        awaiting["what"] = "wl"
        await c.message.answer("Username (@user) yoki ID yuboring:")
        return await c.answer()
    elif d.startswith("wl_del:"):
        cid = int(d.split(":")[1])
        S["whitelist"] = [x for x in S["whitelist"] if x != cid]
        save()
        await c.message.edit_reply_markup(reply_markup=wl_menu())
        return await c.answer()
    save()
    await c.message.edit_text("Boshqaruv paneli:", reply_markup=menu())
    await c.answer()


@dp.message(F.from_user.id == ADMIN_ID)
async def text_in(m: Message):
    w = awaiting["what"]
    awaiting["what"] = None
    if w == "hours":
        mm = re.match(r"^(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})$", (m.text or "").strip())
        if not mm:
            return await m.answer("Format noto'g'ri. Misol: 08:00-22:00")
        S["start"], S["end"] = (x.zfill(5) for x in mm.groups())
        save()
        await m.answer("Saqlandi.", reply_markup=menu())
    elif w == "wl":
        try:
            t = m.text.strip()
            ent = await client.get_entity(int(t) if t.lstrip("-").isdigit() else t)
            cid = get_peer_id(ent)
            if cid not in S["whitelist"]:
                S["whitelist"].append(cid)
            save()
            await m.answer("Qo'shildi.", reply_markup=wl_menu())
        except Exception as e:
            await m.answer(f"Topilmadi: {e}")


# ---------------- Render uchun health server ----------------
async def health():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="ok"))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000))).start()


async def main():
    await client.start()
    await health()
    asyncio.create_task(proactive_loop())
    await asyncio.gather(client.run_until_disconnected(), dp.start_polling(bot))


if __name__ == "__main__":
    asyncio.run(main())
