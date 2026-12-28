import asyncio
import logging
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

import imageio_ffmpeg
from aiosplus import Bot, Dispatcher, F
from aiosplus.types import InputFile, Message
from aiosplus.filters import CommandStart, Command
from aiosplus.utils import InlineKeyboardBuilder

# ------------ CONFIG ------------

TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
ADMIN_ID = 71638002

DB_PATH = "users.db"
MAX_SIZE = 45 * 1024 * 1024

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()


# ------------ DATABASE ------------

def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            downloads INTEGER DEFAULT 0,
            conversions INTEGER DEFAULT 0
        )
        """)
        db.commit()


def add_user(user_id):
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
            (user_id,)
        )
        db.commit()


def update_count(user_id, column):
    if column not in ("downloads", "conversions"):
        return

    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            f"UPDATE users SET {column}={column}+1 WHERE user_id=?",
            (user_id,)
        )
        db.commit()


# ------------ KEYBOARD ------------

def main_keyboard():
    kb = InlineKeyboardBuilder()

    kb.button(
        text="📥 دانلود از اینستاگرام",
        callback_data="instagram"
    )

    kb.button(
        text="🎥 تبدیل فیلم به ویدیو مسیج",
        callback_data="convert"
    )

    kb.button(
        text="📚 راهنما",
        callback_data="help"
    )

    kb.adjust(1)
    return kb.as_markup()


# ------------ WELCOME ------------

WELCOME = """
🤖 <b>به ربات دانلود و تبدیل ویدیو خوش آمدید!</b>

سلام دوست عزیز 👋

با این ربات می‌توانی:

📥 ویدیوهای عمومی و قابل‌دسترسی اینستاگرام را دریافت کنی.

🎥 فیلم‌های خودت را به ویدیو مسیج گرد تبدیل کنی.

⚡ سریع و آسان از امکانات ربات استفاده کنی.

👇 یکی از گزینه‌های زیر را انتخاب کن.
"""


# ------------ START ------------

@dp.message(CommandStart())
async def start(message: Message):
    add_user(message.from_user.id)

    await message.answer(
        WELCOME,
        reply_markup=main_keyboard()
    )


# ------------ HELP ------------

@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "📚 راهنمای ربات\n\n"
        "برای دانلود، لینک پست یا ریلز عمومی را بفرست.\n"
        "برای تبدیل، فیلم خودت را ارسال کن."
    )


# ------------ CALLBACKS ------------

@dp.callback_query(F.data == "instagram")
async def instagram_button(callback):
    await callback.answer()
    await callback.message.answer(
        "📥 لینک پست یا ریلز اینستاگرام را ارسال کن."
    )


@dp.callback_query(F.data == "convert")
async def convert_button(callback):
    await callback.answer()
    await callback.message.answer(
        "🎥 حالا فیلم خودت را ارسال کن."
    )


@dp.callback_query(F.data == "help")
async def help_button(callback):
    await callback.answer()
    await callback.message.answer(
        "📚 راهنما:\n"
        "لینک عمومی اینستاگرام را برای دانلود بفرست.\n"
        "یا یک ویدیو برای تبدیل ارسال کن."
    )


# ------------ INSTAGRAM ------------

@dp.message(F.text)
async def instagram_download(message: Message):
    url = (message.text or "").strip()

    if "instagram.com/" not in url:
        return

    if not any(x in url for x in ("/reel/", "/reels/", "/p/", "/tv/")):
        await message.answer("❌ لینک اینستاگرام معتبر نیست.")
        return

    user_id = message.from_user.id
    add_user(user_id)

    folder = Path(tempfile.mkdtemp())

    status = await message.answer("⏳ در حال دریافت ویدیو...")

    try:
        process = await asyncio.create_subprocess_exec(
            "yt-dlp",
            "--no-playlist",
            "--no-warnings",
            "-f", "best[ext=mp4]/best",
            "--max-filesize", "45M",
            "-o", str(folder / "video.%(ext)s"),
            url,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        _, error = await process.communicate()

        if process.returncode != 0:
            raise RuntimeError("دریافت ویدیو ممکن نشد.")

        files = list(folder.glob("video.*"))

        if not files:
            raise RuntimeError("فایل ویدیو پیدا نشد.")

        video = files[0]

        if video.stat().st_size > MAX_SIZE:
            raise RuntimeError("حجم ویدیو بیش از حد مجاز است.")

        await bot.send_video(
            chat_id=message.chat.id,
            video=InputFile(video),
            caption="✅ ویدیو آماده است."
        )

        update_count(user_id, "downloads")

    except Exception:
        logging.exception("Instagram error")
        await message.answer(
            "❌ دریافت ویدیو ناموفق بود. ممکن است لینک خصوصی یا محدود باشد."
        )

    finally:
        try:
            await status.delete()
        except Exception:
            pass

        shutil.rmtree(folder, ignore_errors=True)


# ------------ VIDEO CONVERTER ------------

async def convert_video(message, file_id, suffix):
    user_id = message.from_user.id
    add_user(user_id)

    folder = Path(tempfile.mkdtemp())
    status = await message.answer("⏳ در حال تبدیل ویدیو...")

    try:
        file_info = await bot.get_file(file_id=file_id)

        source = folder / f"input{suffix}"
        output = folder / "video_note.mp4"

        await bot.download_file(
            file_info,
            destination=source
        )

        if source.stat().st_size > MAX_SIZE:
            raise RuntimeError("حجم فایل بیشتر از ۴۵ مگابایت است.")

        process = await asyncio.create_subprocess_exec(
            FFMPEG,
            "-y",
            "-i", str(source),
            "-t", "60",
            "-vf",
            "scale=480:480:force_original_aspect_ratio=increase,"
            "crop=480:480,fps=30",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "27",
            "-pix_fmt", "yuv420p",
            "-an",
            "-movflags", "+faststart",
            str(output),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        _, error = await process.communicate()

        if process.returncode != 0 or not output.exists():
            raise RuntimeError("تبدیل ویدیو ناموفق بود.")

        await bot.send_video_note(
            chat_id=message.chat.id,
            video_note=InputFile(output)
        )

        update_count(user_id, "conversions")

        await message.answer(
            "✅ ویدیو مسیج آماده شد.",
            reply_markup=main_keyboard()
        )

    except Exception as e:
        logging.exception("Conversion error")
        await message.answer(f"❌ خطا: {e}")

    finally:
        try:
            await status.delete()
        except Exception:
            pass

        shutil.rmtree(folder, ignore_errors=True)


@dp.message(F.video)
async def video_handler(message: Message):
    await convert_video(
        message,
        message.video.file_id,
        ".mp4"
    )


@dp.message(F.document)
async def document_handler(message: Message):
    doc = message.document

    mime = getattr(doc, "mime_type", "") or ""

    if mime.startswith("video/"):
        await convert_video(
            message,
            doc.file_id,
            ".mp4"
        )


# ------------ ADMIN ------------

@dp.message(Command("stats"))
async def stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    with sqlite3.connect(DB_PATH) as db:
        users = db.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        downloads = db.execute(
            "SELECT SUM(downloads) FROM users"
        ).fetchone()[0] or 0

        conversions = db.execute(
            "SELECT SUM(conversions) FROM users"
        ).fetchone()[0] or 0

    await message.answer(
        f"📊 آمار ربات\n\n"
        f"👥 کاربران: {users}\n"
        f"📥 دانلودها: {downloads}\n"
        f"🎥 تبدیل‌ها: {conversions}"
    )


# ------------ RUN ------------

async def main():
    init_db()

    print("Bot is running...")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
