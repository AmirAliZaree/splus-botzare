import asyncio
import logging
import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from aiosplus import Bot, Dispatcher, F
from aiosplus.types import InputFile, Message

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 71638002

if not TOKEN:
    raise RuntimeError("BOT_TOKEN تنظیم نشده است.")

DB_PATH = os.getenv("DB_PATH", "/app/data/users.db")
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

bot = Bot(token=TOKEN)
dp = Dispatcher()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("video-note-bot")


# ---------- DATABASE ----------

def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS allowed_users (
                user_id INTEGER PRIMARY KEY
            )
        """)
        db.commit()


def add_user(user_id):
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            "INSERT OR IGNORE INTO allowed_users (user_id) VALUES (?)",
            (user_id,)
        )
        db.commit()


def remove_user(user_id):
    with sqlite3.connect(DB_PATH) as db:
        cursor = db.execute(
            "DELETE FROM allowed_users WHERE user_id = ?",
            (user_id,)
        )
        db.commit()
        return cursor.rowcount > 0


def is_allowed(user_id):
    if user_id == ADMIN_ID:
        return True

    with sqlite3.connect(DB_PATH) as db:
        result = db.execute(
            "SELECT 1 FROM allowed_users WHERE user_id = ?",
            (user_id,)
        ).fetchone()

    return result is not None


def get_users():
    with sqlite3.connect(DB_PATH) as db:
        return db.execute(
            "SELECT user_id FROM allowed_users ORDER BY user_id"
        ).fetchall()


# ---------- VIDEO CONVERTER ----------

def make_video_note(source: Path, destination: Path):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    command = [
        ffmpeg, "-y",
        "-i", str(source),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-vf", r"crop=min(iw\,ih):min(iw\,ih),scale=512:512",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "96k",
        "-ac", "1",
        "-ar", "48000",
        "-movflags", "+faststart",
        str(destination)
    ]

    subprocess.run(
        command,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE
    )


# ---------- TEXT COMMANDS ----------

@dp.message(F.text)
async def handle_text(message: Message):

    text = (message.text or "").strip()
    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    # Welcome message for everyone
    if text == "/start":
        await message.answer(
            "سلام ! خوش آمدید🫠❤️‍🩹\n"
            ".\n"
            "‌.\n"
            "قدرت گرفته از < @uzerz >"
        )

        await message.answer(
            "برای استفاده از ربات به سازنده ربات پیام دهید"
        )
        return

    # Only main admin can manage users
    if sender != ADMIN_ID:
        return

    if text.startswith("/adduser"):
        parts = text.split()

        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer(
                "فرمت صحیح:\n/adduser 12345678"
            )
            return

        user_id = int(parts[1])

        if user_id == ADMIN_ID:
            await message.answer("مدیر اصلی از قبل دسترسی دارد.")
            return

        add_user(user_id)
        await message.answer(
            f"کاربر {user_id} با موفقیت اضافه شد."
        )
        return

    if text.startswith("/removeuser"):
        parts = text.split()

        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer(
                "فرمت صحیح:\n/removeuser 12345678"
            )
            return

        user_id = int(parts[1])

        if user_id == ADMIN_ID:
            await message.answer(
                "امکان حذف دسترسی مدیر اصلی وجود ندارد."
            )
            return

        if remove_user(user_id):
            await message.answer(
                f"دسترسی کاربر {user_id} حذف شد."
            )
        else:
            await message.answer(
                "این کاربر در فهرست کاربران مجاز نبود."
            )
        return

    if text == "/users":
        users = get_users()

        if not users:
            await message.answer(
                "هنوز هیچ کاربری اضافه نشده است."
            )
            return

        result = "فهرست کاربران مجاز:\n\n"

        for index, row in enumerate(users, 1):
            result += f"{index}. {row[0]}\n"

        await message.answer(result)
        return


# ---------- VIDEO HANDLER ----------

@dp.message(F.video)
async def handle_video(message: Message):

    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    if sender is None or not is_allowed(sender):
        return

    if not message.video:
        return

    await message.answer(
        "ویدیو دریافت شد؛ در حال تبدیل..."
    )

    with tempfile.TemporaryDirectory() as temp_dir:

        folder = Path(temp_dir)
        input_path = folder / "input.mp4"
        output_path = folder / "video_note.mp4"

        try:
            file_info = await bot.get_file(
                file_id=message.video.file_id
            )

            await bot.download_file(
                file_info,
                destination=input_path
            )

            await asyncio.to_thread(
                make_video_note,
                input_path,
                output_path
            )

            await bot.send_video_note(
                chat_id=message.chat.id,
                video_note=InputFile(output_path)
            )

        except subprocess.CalledProcessError as exc:
            logger.error(
                "FFmpeg error: %s",
                exc.stderr.decode(errors="ignore")
                if exc.stderr else "Unknown"
            )

            await message.answer(
                "تبدیل ویدیو ناموفق بود."
            )

        except Exception:
            logger.exception("Video processing failed")

            await message.answer(
                "هنگام پردازش ویدیو خطایی رخ داد."
            )


# ---------- START BOT ----------

async def main():
    init_db()

    logger.info("Bot started successfully.")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
