"""Telegram ichidagi admin panel va bot sozlamalari."""
import asyncio
import json
import logging
import os
import re
from pathlib import Path

from telegram import InlineKeyboardButton as Button
from telegram import InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (ApplicationHandlerStop, CallbackQueryHandler,
                          CommandHandler, ContextTypes, MessageHandler, filters)

import news

FILE = Path(__file__).with_name("settings.json")
MAX_TIMES = 10  # kuniga ko'pi bilan nechta vaqt qo'yish mumkin


DEFAULT_QUIZ = "Arab tili kursi o'quvchilari uchun savollar"
TITLES = {"news": "📰 Yangiliklar", "quiz": "🧩 Savol-topishmoq"}


def migrate(saved):
    """Eski bitta bo'limli sozlamani ikki bo'limga ajratadi."""
    topic = saved.get("topic", "")
    times = saved.get("news_times", [saved.get("news_time", "09:00")])
    mode = saved.get("mode") or (
        "create" if re.search(r"savol|test|viktorina|topishmoq|mashq", topic, re.I)
        else "news")
    quiz = mode == "create"
    enabled = saved.get("enabled", True)
    return {
        "news": {"enabled": enabled, "times": [] if quiz else times,
                 "topic": "" if quiz else topic,
                 "queries": [] if quiz else saved.get("queries", [])},
        "quiz": {"enabled": enabled, "times": times if quiz else [],
                 "topic": topic if quiz else DEFAULT_QUIZ},
    }


def load():
    saved = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}
    return saved if "news" in saved and "quiz" in saved else migrate(saved)


def save(data):
    FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def get_section(kind):
    return load()[kind]


def is_admin(user_id):
    return str(user_id) == os.getenv("ADMIN_ID", "").strip()


def status(section):
    return (f"{'✅ yoqilgan' if section['enabled'] else '⛔ ochirilgan'}, "
            f"vaqtlar: {', '.join(section['times']) or 'qo`yilmagan'}")


def panel():
    data = load()
    text = ("⚙️ Admin panel\n\n"
            + "".join(f"{TITLES[k]}: {status(data[k])}\n" for k in TITLES)
            + f"\nGuruh va kanallar: {len(news.load()['groups'])}")
    keys = [
        [Button(TITLES["news"], callback_data="a:news:menu")],
        [Button(TITLES["quiz"], callback_data="a:quiz:menu")],
        [Button("👥 Guruh va kanallar", callback_data="a:groups"),
         Button("📢 Xabar yuborish", callback_data="a:cast")],
        [Button("🔄 Yangilash", callback_data="a:refresh")],
    ]
    return text, InlineKeyboardMarkup(keys)


def section_menu(kind):
    section = load()[kind]
    topic = section["topic"][:300] or "arab tili (standart)"
    text = (f"{TITLES[kind]}\n\nHolat: {status(section)}\nMavzu: {topic}")

    def key(label, action):
        return Button(label, callback_data=f"a:{kind}:{action}")

    return text, InlineKeyboardMarkup([
        [key("⛔ O'chirish" if section["enabled"] else "✅ Yoqish", "toggle")],
        [key("🕘 Vaqtlar", "times"), key("📝 Mavzu", "topic")],
        [key("📤 Hozir yuborish", "now")],
        [Button("↩️ Orqaga", callback_data="a:refresh")],
    ])


def times_menu(kind):
    """Vaqtlar ro'yxati: vaqtni bosish o'chiradi."""
    times = load()[kind]["times"]
    keys = [[Button(f"❌ {t}", callback_data=f"a:{kind}:rm{t}")] for t in times]
    keys.append([Button("➕ Vaqt qo'shish", callback_data=f"a:{kind}:add")])
    keys.append([Button("↩️ Orqaga", callback_data=f"a:{kind}:menu")])
    text = f"{TITLES[kind]}: yuborish vaqtlari (Namangan vaqti).\n" + (
        "O'chirish uchun vaqtni bosing." if times else
        "Vaqt qo'yilmagan, o'zi yuborilmaydi.")
    return text, InlineKeyboardMarkup(keys)


def add_times(current, value):
    """Yozilgan vaqtlarni ro'yxatga qo'shadi. Xato bo'lsa None."""
    found = [t for t in re.split(r"[,;\s]+", value) if t]
    if not found or not all(re.fullmatch(r"([01]?\d|2[0-3])[:.][0-5]\d", t)
                            for t in found):
        return None
    return sorted({*current, *(t.replace(".", ":").zfill(5) for t in found)})


async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"Sizning ID: {update.effective_user.id}")


async def open_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private" and is_admin(update.effective_user.id):
        context.user_data.clear()
        text, keys = panel()
        await update.message.reply_text(text, reply_markup=keys)


async def broadcast(bot, text, chats):
    sent = 0
    for chat_id in chats:
        try:
            await bot.send_message(chat_id, text)
            sent += 1
        except TelegramError as e:
            logging.warning("Yuborilmadi %s: %r", chat_id, e)
        await asyncio.sleep(0.05)  # Telegram cheklovidan oshmaslik uchun
    return sent


async def show(query, menu):
    text, keys = menu
    try:
        await query.edit_message_text(text, reply_markup=keys)
    except TelegramError:
        pass  # matn o'zgarmagan bo'lsa, Telegram xato qaytaradi


async def on_section(query, context, kind, action):
    """Yangilik yoki savol bo'limidagi tugmalar."""
    data = load()
    section = data[kind]
    reply = query.message.reply_text

    if action == "toggle":
        section["enabled"] = not section["enabled"]
        save(data)
    elif action == "times":
        return await show(query, times_menu(kind))
    elif action.startswith("rm"):
        section["times"] = [t for t in section["times"] if t != action[2:]]
        save(data)
        news.schedule(context.application, kind, section["times"])
        return await show(query, times_menu(kind))
    elif action == "add":
        context.user_data["wait"] = ("add", kind)
        await reply("Vaqtni yozing. Bir nechtasini birdan yozish mumkin, masalan:\n"
                    "09:00 13:00 18:00\nBekor qilish: /admin")
        return
    elif action == "topic":
        context.user_data["wait"] = ("topic", kind)
        example = ("Arab tili o'quvchilari uchun topishmoq va lug'at savollari."
                   if kind == "quiz" else
                   "Sun'iy intellekt yangiliklari. Siyosat va jinoyat kerak emas.")
        await reply(f"Mavzuni o'z so'zingiz bilan yozing. Masalan:\n{example}\n"
                    "Bekor qilish: /admin",
                    reply_markup=InlineKeyboardMarkup([[Button(
                        "↩️ Standart (arab tili)",
                        callback_data=f"a:{kind}:default")]]))
        return
    elif action == "default":
        section["topic"] = DEFAULT_QUIZ if kind == "quiz" else ""
        if kind == "news":
            section["queries"] = []
        save(data)
    elif action == "now":
        groups = news.load()["groups"]
        ok, error = False, ""
        if groups:
            try:
                ok = await context.application.bot_data["send"](context.bot, groups, kind)
            except Exception as e:
                logging.exception("Yuborish xatosi")
                error = news.explain(e)
        await reply("Yuborildi." if ok else
                    f"Yuborilmadi. {error}" if error else
                    "Yuborilmadi: ro'yxat bo'sh, mos narsa topilmadi yoki guruhga "
                    "yozib bo'lmadi (terminalga qarang).")
        return
    await show(query, section_menu(kind))


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("Ruxsat yo'q", show_alert=True)
        return
    await query.answer()
    action = query.data[2:]
    reply = query.message.reply_text
    context.user_data.pop("wait", None)

    kind, _, rest = action.partition(":")
    if kind in TITLES and rest:
        await on_section(query, context, kind, rest)
    elif action == "cast":
        context.user_data["wait"] = ("cast", None)
        await reply("Guruh va kanallarga yuboriladigan xabarni yozing.\n"
                    "Bekor qilish: /admin")
    elif action == "groups":
        keys = []
        for chat_id in news.load()["groups"]:
            try:
                title = (await context.bot.get_chat(chat_id)).title
            except TelegramError:
                title = str(chat_id)
            keys.append([Button(f"❌ {title}", callback_data=f"a:del{chat_id}")])
        await reply("O'chirish uchun nomini bosing:" if keys else
                    "Ro'yxat bo'sh. Guruh yoki kanalda /news_on yozing.",
                    reply_markup=InlineKeyboardMarkup(keys) if keys else None)
        return
    elif action.startswith("del"):
        stored = news.load()
        stored["groups"] = [g for g in stored["groups"] if g != int(action[3:])]
        news.save(stored)
        await reply("O'chirildi.")
        return
    elif action == "send":
        text = context.user_data.pop("cast", None)
        if text:
            await query.edit_message_reply_markup(None)
            groups = news.load()["groups"]
            sent = await broadcast(context.bot, text, groups)
            await reply(f"Yuborildi: {sent}/{len(groups)}")
        return
    elif action == "cancel":
        context.user_data.pop("cast", None)
        await query.edit_message_reply_markup(None)
        return

    else:
        await show(query, panel())


async def on_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Panel so'ragan qiymatni qabul qiladi."""
    wait = context.user_data.get("wait")
    if not wait or not is_admin(update.effective_user.id):
        return
    context.user_data.pop("wait")
    action, kind = wait
    value = update.message.text.strip()
    reply = update.message.reply_text

    if action == "add":
        data = load()
        times = add_times(data[kind]["times"], value)
        if times is None:
            context.user_data["wait"] = wait
            await reply("Format noto'g'ri. Masalan: 09:00 13:00 18:00\n"
                        "Bekor qilish: /admin")
        elif len(times) > MAX_TIMES:
            await reply(f"Ko'pi bilan {MAX_TIMES} ta vaqt qo'yiladi. "
                        "/admin orqali keraksizini o'chiring.")
        else:
            data[kind]["times"] = times
            save(data)
            news.schedule(context.application, kind, times)
            text, keys = times_menu(kind)
            await reply(text, reply_markup=keys)
    elif action == "topic":
        topic = value[:1000]
        changes = {"topic": topic}
        summary = f"Savol mavzusi: {topic[:500]}"
        if kind == "news":
            try:
                summary, changes["queries"] = (
                    await context.application.bot_data["plan"](topic))
            except Exception as e:
                logging.exception("Mavzu xatosi")
                context.user_data["wait"] = wait
                await reply(f"Saqlay olmadim. {news.explain(e)}\nQayta yozing "
                            "yoki /admin bilan bekor qiling.")
                raise ApplicationHandlerStop
        data = load()
        data[kind].update(changes)
        save(data)
        await reply(f"✅ Saqlandi.\n{summary}\n\n/admin")
    elif action == "cast":
        context.user_data["cast"] = value
        await reply(f"Shu xabar yuborilsinmi?\n\n{value[:3500]}",
                    reply_markup=InlineKeyboardMarkup([[
                        Button("✅ Yuborish", callback_data="a:send"),
                        Button("Bekor qilish", callback_data="a:cancel")]]))
    raise ApplicationHandlerStop


def setup(app):
    app.add_handler(CommandHandler("id", show_id))
    app.add_handler(CommandHandler("admin", open_panel))
    app.add_handler(CallbackQueryHandler(on_button, pattern="^a:"))
    app.add_handler(MessageHandler(
        filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_input), group=-1)
