"""Yangilik va savollarni guruh va kanallarga yuboradigan Telegram bot."""
import logging
import os

from dotenv import load_dotenv
from google import genai
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

import admin
import news

load_dotenv()

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # token logga tushmasin

client = genai.Client(api_key=GEMINI_API_KEY,
                      http_options={"timeout": 60000})  # 60 soniya


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == "private":
        await update.message.reply_text(
            "Assalomu alaykum! Men yangilik va savollar yuboradigan botman.\n"
            "Guruh yoki kanalga qo'shib, /news_on deb yozing.")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    logging.error("Xato: %r", context.error)


def main():
    app = (Application.builder().token(TELEGRAM_TOKEN)
           .concurrent_updates(True)
           .connect_timeout(30).read_timeout(30)
           .write_timeout(30).pool_timeout(30)
           .build())
    app.add_error_handler(on_error)
    app.add_handler(CommandHandler("start", start))
    news.setup(app, client, MODEL, admin.get_section)
    admin.setup(app)
    app.run_polling(bootstrap_retries=5)


if __name__ == "__main__":
    main()
