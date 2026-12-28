import asyncio
import logging
import os
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import imageio_ffmpeg
from aiosplus import Bot, Dispatcher, F
from aiosplus.types import InputFile, Message
from aiosplus.filters import CommandStart, Command
from aiosplus.utils import InlineKeyboardBuilder


# ============ CONFIG ============

TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
ADMIN_ID = 71638002
SUPPORT_USERNAME = "@SaviLone_coder"

DB_PATH = "users.db"
MAX_SIZE = 45 * 1024 * 1024

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()


# ============ DATABASE ============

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


# ============ KEYBOARD ============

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
        text="📞 پشتیبانی و سازنده ربات",
        callback_data="support"
    )

    kb.button(
        text="📚 راهنمای استفاده",
        callback_data="help"
    )

    kb.adjust(1)

    return kb.as_markup()


# ============ WELCOME ============

WELCOME = """
🤖 <b>به ربات دانلود و تبدیل ویدیو خوش آمدید!</b>

سلام دوست عزیز 👋

با این ربات می‌توانی:

📥 ویدیوهای عمومی و قابل‌دسترسی اینستاگرام را دریافت کنی.

🎥 فیلم‌های خودت را به ویدیو مسیج گرد تبدیل کنی.

📞 با پشتیبانی و سازنده ربات ارتباط بگیری.

👇 یکی از گزینه‌های زیر را انتخاب کن.
"""


# ============ START ============

@dp.message(CommandStart())
async def start(message: Message):
    add_user(message.from_user.id)

    await message.answer(
        WELCOME,
        reply_markup=main_keyboard()
    )


# ============ CALLBACKS ============

@dp.callback_query(F.data == "instagram")
async def instagram_button(callback):
    await callback.answer()
    await callback.message.answer(
        "📥 لطفاً لینک پست یا ریلز عمومی اینستاگرام را ارسال کن."
    )


@dp.callback_query(F.data == "convert")
async def convert_button(callback):
    await callback.answer()
    await callback.message.answer(
        "🎥 لطفاً فیلم موردنظرت را ارسال کن.\n\n"
        "🔊 صدای فیلم نیز در صورت وجود حفظ خواهد شد."
    )


@dp.callback_query(F.data == "support")
async def support_button(callback):
    await callback.answer()

    await callback.message.answer(
        "📞 پشتیبانی و سازنده ربات\n\n"
        "برای ارتباط با ما از آیدی زیر استفاده کن:\n\n"
        f"{SUPPORT_USERNAME}\n\n"
        "❤️ ممنون از همراهی شما"
    )


@dp.callback_query(F.data == "help")
async def help_button(callback):
    await callback.answer()

    await callback.message.answer(
        "📚 راهنمای ربات\n\n"
        "📥 دانلود اینستاگرام:\n"
        "لینک پست یا ریلز عمومی را ارسال کن.\n\n"
        "🎥 تبدیل ویدیو:\n"
        "یک فیلم برای ربات بفرست تا به ویدیو مسیج تبدیل شود.\n\n"
        "📞 پشتیبانی:\n"
        "از گزینه پشتیبانی استفاده کن."
    )


# ============ INSTAGRAM ============

def valid_instagram_url(url):
    pattern = (
        r"^https?://(?:www\.)?instagram\.com/"
        r"(?:reel|reels|p|tv)/[A-Za-z0-9_-]+/?(?:\?.*)?$"
    )

    if not re.match(pattern, url, re.IGNORECASE):
        return False

    host = urlparse(url).hostname or ""

    return host.lower() in (
        "instagram.com",
        "www.instagram.com"
    )


@dp.message(F.text)
async def instagram_download(message: Message):

    url = (message.text or "").strip()

    if not valid_instagram_url(url):
        return

    user_id = message.from_user.id
    add_user(user_id)

    folder = Path(tempfile.mkdtemp())

    status = await message.answer(
        "⏳ در حال دریافت ویدیو..."
    )

    try:
        process = await asyncio.create_subprocess_exec(
            "yt-dlp",
            "--no-playlist",
            "--no-warnings",
            "--socket-timeout", "20",
            "--retries", "1",
            "--max-filesize", "45M",
            "-f", "best[ext=mp4]/best",
            "--merge-output-format", "mp4",
            "-o", str(folder / "video.%(ext)s"),
            url,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0:
            raise RuntimeError(
                "دریافت ویدیو ممکن نشد. ممکن است لینک خصوصی یا محدود باشد."
            )

        files = [
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in
            (".mp4", ".mkv", ".webm", ".mov")
        ]

        if not files:
            raise RuntimeError("فایل ویدیو پیدا نشد.")

        video = max(files, key=lambda p: p.stat().st_size)

        if video.stat().st_size > MAX_SIZE:
            raise RuntimeError("حجم ویدیو بیشتر از حد مجاز است.")

        await bot.send_video(
            chat_id=message.chat.id,
            video=InputFile(video),
            caption="✅ ویدیو آماده است."
        )

        update_count(user_id, "downloads")

    except Exception as e:
        logging.exception("Instagram error")
        await message.answer(f"❌ {e}")

    finally:
        try:
            await status.delete()
        except Exception:
            pass

        shutil.rmtree(folder, ignore_errors=True)


# ============ VIDEO CONVERTER ============

async def convert_video(message, file_id, suffix):

    user_id = message.from_user.id
    add_user(user_id)

    folder = Path(tempfile.mkdtemp())

    status = await message.answer(
        "⏳ در حال تبدیل فیلم به ویدیو مسیج...\n"
        "لطفاً کمی صبر کن."
    )

    try:
        file_info = await bot.get_file(file_id=file_id)

        source = folder / f"input{suffix}"
        output = folder / "video_note.mp4"

        await bot.download_file(
            file_info,
            destination=source
        )

        if source.stat().st_size > MAX_SIZE:
            raise RuntimeError(
                "حجم فیلم بیشتر از ۴۵ مگابایت است."
            )

        process = await asyncio.create_subprocess_exec(
            FFMPEG,
            "-y",
            "-i", str(source),

            "-t", "60",

            "-map", "0:v:0",
            "-map", "0:a:0?",

            "-vf",
            "scale=480:480:force_original_aspect_ratio=increase,"
            "crop=480:480,fps=30",

            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "25",
            "-pix_fmt", "yuv420p",

            "-c:a", "aac",
            "-b:a", "96k",
            "-ac", "2",

            "-movflags", "+faststart",

            str(output),

            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        stdout, stderr = await process.communicate()

        if process.returncode != 0 or not output.exists():
            raise RuntimeError(
                "تبدیل فیلم ناموفق بود."
            )

        if output.stat().st_size > MAX_SIZE:
            raise RuntimeError(
                "حجم ویدیو مسیج خروجی بیشتر از حد مجاز است."
            )

        await bot.send_video_note(
            chat_id=message.chat.id,
            video_note=InputFile(output)
        )

        update_count(user_id, "conversions")

        await message.answer(
            "✅ ویدیو مسیج با موفقیت آماده شد.",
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


# ============ VIDEO HANDLER ============

@dp.message(F.video)
async def video_handler(message: Message):

    if message.video.file_size and message.video.file_size > MAX_SIZE:
        await message.answer("❌ حجم فیلم بیشتر از ۴۵ مگابایت است.")
        return

    await convert_video(
        message,
        message.video.file_id,
        ".mp4"
    )


@dp.message(F.document)
async def document_handler(message: Message):

    doc = message.document

    if not doc:
        return

    mime = getattr(doc, "mime_type", "") or ""
    filename = getattr(doc, "file_name", "") or ""

    if not (
        mime.startswith("video/")
        or filename.lower().endswith(
            (".mp4", ".mov", ".mkv", ".webm")
        )
    ):
        return

    if doc.file_size and doc.file_size > MAX_SIZE:
        await message.answer("❌ حجم فایل بیشتر از ۴۵ مگابایت است.")
        return

    suffix = Path(filename).suffix or ".mp4"

    await convert_video(
        message,
        doc.file_id,
        suffix
    )


# ============ ADMIN ============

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
        "📊 <b>آمار ربات</b>\n\n"
        f"👥 تعداد کاربران: {users}\n"
        f"📥 تعداد دانلودها: {downloads}\n"
        f"🎥 تعداد تبدیل‌ها: {conversions}"
    )


# ============ RUN ============

async def main():

    if not TOKEN or TOKEN == "YOUR_BOT_TOKEN":
        raise RuntimeError("توکن ربات را تنظیم کن.")

    init_db()

    print("Soroush Plus Bot Started!")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
