
import asyncio
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import hmac
from pathlib import Path
from urllib.parse import urlparse

import imageio_ffmpeg
from aiosplus import Bot, Dispatcher, F
from aiosplus.types import InputFile, Message
from aiosplus.filters import CommandStart, Command
from aiosplus.utils import InlineKeyboardBuilder


# ============ CONFIG ============

TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "71638002"))
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

SUPPORT_USERNAME = "@SaviLone_coder"

DB_PATH = "users.db"
MAX_SIZE = 45 * 1024 * 1024
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()

# وضعیت ورود مدیر و عملیات پنل
admin_states = {}
authenticated_admins = set()
pending_broadcast = {}


# ============ DATABASE ============

def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                downloads INTEGER DEFAULT 0,
                conversions INTEGER DEFAULT 0,
                first_seen TEXT DEFAULT CURRENT_TIMESTAMP,
                last_seen TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        columns = {
            row[1] for row in
            db.execute("PRAGMA table_info(users)").fetchall()
        }

        if "first_seen" not in columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN first_seen TEXT"
            )

        if "last_seen" not in columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN last_seen TEXT"
            )

        db.commit()


def add_user(user_id):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            INSERT INTO users(user_id)
            VALUES(?)
            ON CONFLICT(user_id)
            DO UPDATE SET last_seen=CURRENT_TIMESTAMP
        """, (user_id,))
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


def get_stats():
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

        active = db.execute("""
            SELECT COUNT(*) FROM users
            WHERE last_seen >= datetime('now', '-30 days')
        """).fetchone()[0]

    return users, downloads, conversions, active


def get_all_users():
    with sqlite3.connect(DB_PATH) as db:
        return [
            row[0] for row in
            db.execute("SELECT user_id FROM users").fetchall()
        ]


# ============ KEYBOARDS ============

def main_keyboard(user_id):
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
        text="📞 پشتیبانی و سازنده",
        callback_data="support"
    )

    kb.button(
        text="📚 راهنمای استفاده",
        callback_data="help"
    )

    if user_id == ADMIN_ID:
        kb.button(
            text="🔐 پنل مدیریت",
            callback_data="admin:open"
        )

    kb.adjust(1)
    return kb.as_markup()


def admin_keyboard():
    kb = InlineKeyboardBuilder()

    kb.button(
        text="📊 آمار کاربران",
        callback_data="admin:stats"
    )

    kb.button(
        text="📢 پیام همگانی",
        callback_data="admin:broadcast"
    )

    kb.button(
        text="🚪 خروج از پنل",
        callback_data="admin:logout"
    )

    kb.adjust(1)
    return kb.as_markup()


def confirm_keyboard():
    kb = InlineKeyboardBuilder()

    kb.button(
        text="✅ تأیید ارسال",
        callback_data="broadcast:yes"
    )

    kb.button(
        text="❌ لغو",
        callback_data="broadcast:no"
    )

    kb.adjust(2)
    return kb.as_markup()


# ============ WELCOME ============

WELCOME = """
🤖 <b>به ربات دانلود و تبدیل ویدیو خوش آمدید!</b>

سلام دوست عزیز 👋

امکانات ربات:

📥 دانلود ویدیوهای عمومی اینستاگرام

🎥 تبدیل فیلم به ویدیو مسیج گرد

📞 ارتباط با پشتیبانی

👇 یکی از گزینه‌های زیر را انتخاب کن.
"""


# ============ START ============

@dp.message(CommandStart())
async def start(message: Message):
    user_id = message.from_user.id

    add_user(user_id)

    await message.answer(
        WELCOME,
        reply_markup=main_keyboard(user_id)
    )


# ============ USER BUTTONS ============

@dp.callback_query(F.data == "instagram")
async def instagram_button(callback):
    await callback.answer()
    await callback.message.answer(
        "📥 لینک پست یا ریلز عمومی اینستاگرام را ارسال کن."
    )


@dp.callback_query(F.data == "convert")
async def convert_button(callback):
    await callback.answer()
    await callback.message.answer(
        "🎥 فیلم خودت را ارسال کن.\n"
    )


@dp.callback_query(F.data == "support")
async def support_button(callback):
    await callback.answer()

    await callback.message.answer(
        "📞 پشتیبانی و سازنده ربات\n\n"
        f"آیدی پشتیبانی:\n{SUPPORT_USERNAME}"
    )


@dp.callback_query(F.data == "help")
async def help_button(callback):
    await callback.answer()

    await callback.message.answer(
        "📚 راهنمای ربات\n\n"
        "📥 لینک پست یا ریلز عمومی را بفرست.\n\n"
        "🎥 برای تبدیل، فیلم خودت را ارسال کن.\n\n"
        "📞 برای ارتباط با پشتیبانی از منو استفاده کن."
    )


# ============ ADMIN SECURITY ============

def is_admin(user_id):
    return user_id == ADMIN_ID


async def show_admin_panel(message):
    await message.answer(
        "🔐 <b>پنل مدیریت ربات</b>\n\n"
        "خوش آمدید مدیر عزیز!\n"
        "لطفاً یکی از امکانات زیر را انتخاب کنید.",
        reply_markup=admin_keyboard()
    )


@dp.message(Command("admin"))
async def admin_command(message):
    user_id = message.from_user.id

    if not is_admin(user_id):
        return

    if user_id in authenticated_admins:
        await show_admin_panel(message)
        return

    admin_states[user_id] = "password"

    await message.answer(
        "🔒 لطفاً رمز اختصاصی پنل مدیریت را وارد کنید:"
    )


@dp.callback_query(F.data == "admin:open")
async def admin_open(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id):
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    await callback.answer()

    if user_id in authenticated_admins:
        await show_admin_panel(callback.message)
    else:
        admin_states[user_id] = "password"

        await callback.message.answer(
            "🔒 لطفاً رمز اختصاصی پنل مدیریت را وارد کنید:"
        )


@dp.callback_query(F.data.startswith("admin:"))
async def admin_actions(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id):
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    if user_id not in authenticated_admins:
        await callback.answer(
            "ابتدا وارد پنل مدیریت شوید.",
            show_alert=True
        )
        return

    data = callback.data
    await callback.answer()

    if data == "admin:stats":
        users, downloads, conversions, active = get_stats()

        await callback.message.answer(
            "📊 <b>آمار کامل ربات</b>\n\n"
            f"👥 کل کاربران: {users}\n"
            f"🟢 کاربران فعال در ۳۰ روز اخیر: {active}\n\n"
            f"📥 مجموع دانلودها: {downloads}\n"
            f"🎥 مجموع تبدیل‌ها: {conversions}\n\n"
            "🔐 مخصوص مدیریت"
        )

    elif data == "admin:broadcast":
        admin_states[user_id] = "broadcast"

        await callback.message.answer(
            "📢 <b>ارسال پیام همگانی</b>\n\n"
            "پیامی را که می‌خواهی برای کاربران ارسال شود بفرست.\n\n"
            "برای لغو، دستور /cancel را ارسال کن."
        )

    elif data == "admin:logout":
        authenticated_admins.discard(user_id)
        admin_states.pop(user_id, None)

        await callback.message.answer(
            "🚪 با موفقیت از پنل مدیریت خارج شدی.",
            reply_markup=main_keyboard(user_id)
        )


# ============ ADMIN TEXT HANDLER ============

@dp.message(F.text)
async def text_handler(message: Message):
    user_id = message.from_user.id
    text = (message.text or "").strip()

    add_user(user_id)

    state = admin_states.get(user_id)

    # لغو عملیات مدیر
    if text == "/cancel" and is_admin(user_id):
        admin_states.pop(user_id, None)
        pending_broadcast.pop(user_id, None)

        if user_id in authenticated_admins:
            await show_admin_panel(message)
        else:
            await message.answer("عملیات لغو شد.")

        return

    # دریافت رمز
    if state == "password" and is_admin(user_id):

        if not ADMIN_PASSWORD:
            admin_states.pop(user_id, None)
            await message.answer(
                "❌ رمز مدیریت در تنظیمات سرور تعریف نشده است."
            )
            return

        if hmac.compare_digest(text, ADMIN_PASSWORD):
            authenticated_admins.add(user_id)
            admin_states.pop(user_id, None)

            await message.answer("✅ رمز صحیح است.")
            await show_admin_panel(message)

        else:
            await message.answer(
                "❌ رمز اشتباه است. دوباره تلاش کن."
            )

        return

    # دریافت متن پیام همگانی
    if state == "broadcast" and is_admin(user_id):
        if user_id not in authenticated_admins:
            admin_states.pop(user_id, None)
            return

        pending_broadcast[user_id] = text
        admin_states.pop(user_id, None)

        await message.answer(
            "📢 <b>پیش‌نمایش پیام همگانی</b>\n\n"
            f"{text}\n\n"
            "آیا ارسال این پیام به تمام کاربران ثبت‌شده تأیید می‌شود؟",
            reply_markup=confirm_keyboard()
        )

        return

    # دریافت لینک اینستاگرام
    if not valid_instagram_url(text):
        if "instagram.com/" in text:
            await message.answer("❌ لینک اینستاگرام معتبر نیست.")
        return

    await instagram_download(message, text)


# ============ BROADCAST ============

@dp.callback_query(F.data.startswith("broadcast:"))
async def broadcast_handler(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id) or user_id not in authenticated_admins:
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    await callback.answer()

    if callback.data == "broadcast:no":
        pending_broadcast.pop(user_id, None)

        await callback.message.answer(
            "❌ ارسال پیام همگانی لغو شد.",
            reply_markup=admin_keyboard()
        )
        return

    if callback.data != "broadcast:yes":
        return

    text = pending_broadcast.pop(user_id, None)

    if not text:
        await callback.message.answer("پیامی برای ارسال وجود ندارد.")
        return

    users = get_all_users()

    success = 0
    failed = 0

    status = await callback.message.answer(
        f"⏳ ارسال پیام به {len(users)} کاربر شروع شد..."
    )

    for target_id in users:
        try:
            await bot.send_message(
                chat_id=target_id,
                text=text
            )
            success += 1

        except Exception:
            failed += 1
            logging.exception(
                "Broadcast failed for user %s",
                target_id
            )

        await asyncio.sleep(0.05)

    try:
        await status.delete()
    except Exception:
        pass

    await callback.message.answer(
        "✅ <b>گزارش پیام همگانی</b>\n\n"
        f"👥 کل کاربران: {len(users)}\n"
        f"✅ ارسال موفق: {success}\n"
        f"❌ ارسال ناموفق: {failed}",
        reply_markup=admin_keyboard()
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


async def instagram_download(message, url):
    user_id = message.from_user.id

    folder = Path(tempfile.mkdtemp())
    status = await message.answer("⏳ در حال دریافت ویدیو...")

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

        _, error = await process.communicate()

        if process.returncode != 0:
            raise RuntimeError("دریافت ویدیو ممکن نشد.")

        files = [
            p for p in folder.iterdir()
            if p.suffix.lower() in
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
            raise RuntimeError("حجم فیلم بیشتر از ۴۵ مگابایت است.")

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

        _, error = await process.communicate()

        if process.returncode != 0 or not output.exists():
            raise RuntimeError("تبدیل ویدیو ناموفق بود.")

        if output.stat().st_size > MAX_SIZE:
            raise RuntimeError("حجم خروجی بیشتر از حد مجاز است.")

        await bot.send_video_note(
            chat_id=message.chat.id,
            video_note=InputFile(output)
        )

        update_count(user_id, "conversions")

        await message.answer(
            "✅ ویدیو مسیج آماده شد.",
            reply_markup=main_keyboard(user_id)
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


# ============ VIDEO HANDLERS ============

@dp.message(F.video)
async def video_handler(message: Message):
    video = message.video

    if video.file_size and video.file_size > MAX_SIZE:
        await message.answer("❌ حجم فیلم بیشتر از ۴۵ مگابایت است.")
        return

    await convert_video(
        message,
        video.file_id,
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

    await convert_video(
        message,
        doc.file_id,
        Path(filename).suffix or ".mp4"
    )


# ============ RUN ============

async def main():
    if not TOKEN or TOKEN == "YOUR_BOT_TOKEN":
        raise RuntimeError("BOT_TOKEN را تنظیم کن.")

    if not ADMIN_PASSWORD:
        raise RuntimeError("ADMIN_PASSWORD را تنظیم کن.")

    init_db()

    print("Soroush Plus Bot Started!")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
