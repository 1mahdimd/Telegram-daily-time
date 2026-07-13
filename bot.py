"""
دستیار شخصی تلگرامی
- سر وقت‌های مشخص یادآوری می‌فرسته (تمرین، رژیم، معاملات)
- جواب‌ها رو ذخیره می‌کنه توی logs.jsonl
- با کلود صحبت می‌کنه تا لحن مربی رو حفظ کنه

اجرا: python bot.py
"""

import os
import json
import logging
import asyncio
from datetime import datetime, date
from pathlib import Path

import pytz
from dotenv import load_dotenv
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, ContextTypes, filters
import anthropic

load_dotenv()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Tehran")

BASE_DIR = Path(__file__).parent
CONFIG_PATH = BASE_DIR / "tasks_config.json"
LOG_PATH = BASE_DIR / "logs.jsonl"

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

# وضعیت: کدوم چک‌این الان منتظر جوابه
pending_checkin = {"id": None, "question": None}


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def append_log(checkin_id: str, answer: str):
    entry = {
        "date": date.today().isoformat(),
        "checkin_id": checkin_id,
        "answer": answer,
        "timestamp": datetime.now().isoformat(),
    }
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_recent_logs(days: int = 7):
    if not LOG_PATH.exists():
        return []
    lines = LOG_PATH.read_text(encoding="utf-8").strip().splitlines()
    entries = [json.loads(l) for l in lines if l.strip()]
    return entries[-(days * 5):]  # تقریبی، کافیه برای نمایش اخیر


async def ask_claude(persona: str, user_message: str, context_note: str = "") -> str:
    system_prompt = persona
    if context_note:
        system_prompt += f"\n\nزمینه: {context_note}"
    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=300,
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}],
        )
        return "".join(block.text for block in response.content if block.type == "text")
    except Exception as e:
        logger.error(f"Claude API error: {e}")
        return "مشکلی توی ارتباط با کلود پیش اومد. دوباره امتحان کن."


async def send_checkin(app: Application, checkin: dict):
    global pending_checkin
    pending_checkin = {"id": checkin["id"], "question": checkin["question"]}
    await app.bot.send_message(chat_id=CHAT_ID, text=checkin["question"])
    logger.info(f"Sent checkin: {checkin['id']}")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global pending_checkin
    if str(update.effective_chat.id) != str(CHAT_ID):
        return  # فقط به صاحب ربات جواب میده

    config = load_config()
    persona = config["persona"]
    user_text = update.message.text

    if pending_checkin["id"]:
        checkin_id = pending_checkin["id"]
        append_log(checkin_id, user_text)
        reply = await ask_claude(
            persona,
            user_text,
            context_note=f"کاربر داره به این سوال جواب میده: '{pending_checkin['question']}'. "
                          f"یه واکنش کوتاه و مستقیم بده به جوابش، بدون تعارف. اگه جواب نشون میده کم‌کاری کرده، رک بگو.",
        )
        pending_checkin = {"id": None, "question": None}
    else:
        reply = await ask_claude(persona, user_text)

    await update.message.reply_text(reply)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.effective_chat.id) != str(CHAT_ID):
        return
    today = date.today().isoformat()
    entries = [e for e in read_recent_logs() if e["date"] == today]
    if not entries:
        await update.message.reply_text("امروز هنوز هیچ چک‌اینی جواب داده نشده.")
        return
    lines = [f"- {e['checkin_id']}: {e['answer']}" for e in entries]
    await update.message.reply_text("امروز:\n" + "\n".join(lines))


async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.effective_chat.id) != str(CHAT_ID):
        return
    entries = read_recent_logs(days=7)
    if not entries:
        await update.message.reply_text("هنوز چیزی ثبت نشده.")
        return
    lines = [f"{e['date']} - {e['checkin_id']}: {e['answer']}" for e in entries]
    await update.message.reply_text("\n".join(lines[-30:]))


async def post_init(app: Application):
    config = load_config()
    scheduler = AsyncIOScheduler(timezone=pytz.timezone(TIMEZONE))
    for checkin in config["checkins"]:
        hour, minute = map(int, checkin["time"].split(":"))
        scheduler.add_job(
            send_checkin,
            "cron",
            hour=hour,
            minute=minute,
            args=[app, checkin],
            id=checkin["id"],
        )
    scheduler.start()
    logger.info("Scheduler started with %d jobs", len(config["checkins"]))


def main():
    if not BOT_TOKEN or not CHAT_ID or not ANTHROPIC_API_KEY:
        raise SystemExit("یکی از متغیرهای .env تنظیم نشده. فایل .env.example رو چک کن.")

    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot starting...")
    app.run_polling()


if __name__ == "__main__":
    main()
