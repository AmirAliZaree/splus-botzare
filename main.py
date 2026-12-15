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

# ---------- CONFIG ----------

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 71638002
CHANNEL_ID = "@as14040529"

DB_PATH = os.getenv("DB_PATH", "/app/data/users.db")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN تنظیم نشده است.")

Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

bot = Bot(token=TOKEN)
dp = Dispatcher()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("video-note-bot")

admin_mode = "private"

# ارسال مستقیم رسانه
admin_send_state = {}

# ساخت پیام ترکیبی
mix_state = {}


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
    global admin_mode

    text = (message.text or "").strip()

    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    if text == "/start":
        await message.answer(
            "سلام! خوش آمدید 🫠❤️‍🩹\n"
            "قدرت گرفته از < @uzerz >"
        )
        await message.answer(
            "برای استفاده از ربات به سازنده ربات پیام دهید."
        )
        return

    if sender != ADMIN_ID:
        return

    # لغو عملیات
    if text == "/cancel":
        admin_send_state.pop(sender, None)
        mix_state.pop(sender, None)
        await message.answer("عملیات لغو شد.")
        return

    # شروع ترکیب عکس و موزیک
    if text == "/mix":
        admin_send_state.pop(sender, None)

        target = (
            CHANNEL_ID
            if admin_mode == "channel"
            else message.chat.id
        )

        mix_state[sender] = {
            "step": "photo",
            "target": target
        }

        await message.answer(
            "🎵 ساخت پیام ترکیبی فعال شد.\n\n"
            "مرحله ۱: عکس یا استیکر را ارسال کن.\n"
            "برای لغو: /cancel"
        )
        return

    # شروع ارسال مستقیم رسانه
    if text == "/sendmedia":
        mix_state.pop(sender, None)
        admin_send_state[sender] = "waiting_id"

        await message.answer(
            "آیدی عددی گیرنده را ارسال کن:"
        )
        return

    # تغییر حالت انتشار
    if text == "/channel":
        admin_mode = "channel"

        await message.answer(
            "حالت انتشار کانال فعال شد.\n"
            "خروجی‌های بعدی در کانال منتشر می‌شوند."
        )
        return

    if text == "/private":
        admin_mode = "private"

        await message.answer(
            "حالت خصوصی فعال شد.\n"
            "خروجی‌ها در چت خصوصی ارسال می‌شوند."
        )
        return

    # دریافت آیدی گیرنده
    if admin_send_state.get(sender) == "waiting_id":

        if not text.isdigit() or int(text) <= 0:
            await message.answer(
                "لطفاً یک آیدی عددی معتبر بفرست."
            )
            return

        target_id = int(text)
        admin_send_state[sender] = target_id

        await message.answer(
            f"آیدی گیرنده ثبت شد: {target_id}\n"
            "حالا عکس یا ویدئو را ارسال کن.\n"
            "لغو: /cancel"
        )
        return

    # دریافت متن پیام ترکیبی
    state = mix_state.get(sender)

    if state and state.get("step") == "caption":

        state["caption"] = text
        state["step"] = "audio"

        await message.answer(
            "متن دریافت شد ✅\n\n"
            "مرحله ۳: حالا فایل موزیک را به‌صورت Audio بفرست."
        )
        return

    # افزودن کاربر
    if text.startswith("/adduser"):
        parts = text.split()

        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer(
                "فرمت صحیح:\n/adduser 12345678"
            )
            return

        user_id = int(parts[1])

        if user_id == ADMIN_ID:
            await message.answer(
                "مدیر اصلی از قبل دسترسی دارد."
            )
            return

        add_user(user_id)

        await message.answer(
            f"کاربر {user_id} اضافه شد."
        )
        return

    # حذف کاربر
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
                "حذف مدیر اصلی امکان‌پذیر نیست."
            )
            return

        if remove_user(user_id):
            await message.answer(
                f"دسترسی {user_id} حذف شد."
            )
        else:
            await message.answer(
                "این کاربر در فهرست مجاز نبود."
            )
        return

    # فهرست کاربران
    if text == "/users":
        users = get_users()

        if not users:
            await message.answer(
                "هنوز کاربری اضافه نشده است."
            )
            return

        result = "فهرست کاربران مجاز:\n\n"

        for index, row in enumerate(users, 1):
            result += f"{index}. {row[0]}\n"

        await message.answer(result)
        return


# ---------- PHOTO HANDLER ----------

@dp.message(F.photo)
async def handle_photo(message: Message):

    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    if sender != ADMIN_ID:
        return

    # عکس برای پیام ترکیبی
    state = mix_state.get(sender)

    if state and state.get("step") == "photo":

        state["photo"] = message.photo[-1].file_id
        state["media_type"] = "photo"
        state["step"] = "caption"

        await message.answer(
            "عکس دریافت شد ✅\n"
            "مرحله ۲: متن دلخواهت را بفرست."
        )
        return

    # ارسال مستقیم عکس
    target_id = admin_send_state.get(sender)

    if not isinstance(target_id, int):
        return

    try:
        await bot.send_photo(
            chat_id=target_id,
            photo=message.photo[-1].file_id
        )

        admin_send_state.pop(sender, None)

        await message.answer(
            "عکس با موفقیت ارسال شد. ✅"
        )

    except Exception:
        logger.exception("Photo sending failed")

        await message.answer(
            "ارسال عکس ناموفق بود."
        )


# ---------- STICKER HANDLER ----------

@dp.message(F.sticker)
async def handle_sticker(message: Message):

    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    if sender != ADMIN_ID:
        return

    state = mix_state.get(sender)

    if not state or state.get("step") != "photo":
        return

    state["photo"] = message.sticker.file_id
    state["media_type"] = "sticker"
    state["step"] = "caption"

    await message.answer(
        "استیکر دریافت شد ✅\n"
        "مرحله ۲: متن دلخواهت را بفرست."
    )


# ---------- AUDIO / MIX HANDLER ----------

@dp.message(F.audio)
async def handle_audio(message: Message):

    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    if sender != ADMIN_ID:
        return

    state = mix_state.get(sender)

    if not state or state.get("step") != "audio":
        return

    target = state["target"]

    try:
        await message.answer(
            "موزیک دریافت شد 🎵\n"
            "در حال ارسال پیام ترکیبی..."
        )

        # ابتدا موزیک همراه متن
        await bot.send_audio(
            chat_id=target,
            audio=message.audio.file_id,
            caption=state.get("caption", "")
        )

        # سپس عکس یا استیکر
        if state["media_type"] == "photo":

            await bot.send_photo(
                chat_id=target,
                photo=state["photo"]
            )

        elif state["media_type"] == "sticker":

            await bot.send_sticker(
                chat_id=target,
                sticker=state["photo"]
            )

        mix_state.pop(sender, None)

        await message.answer(
            "ارسال موزیک و تصویر با موفقیت انجام شد. ✅"
        )

    except Exception:
        logger.exception("Mix sending failed")

        await message.answer(
            "خطا در ارسال رسانه‌ها رخ داد.\n"
            "برای تلاش مجدد یا لغو از /cancel استفاده کن."
        )


# ---------- VIDEO HANDLER ----------

@dp.message(F.video)
async def handle_video(message: Message):
    global admin_mode

    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    if sender is None:
        return

    # ارسال مستقیم ویدئو توسط مدیر
    if sender == ADMIN_ID:

        target_id = admin_send_state.get(sender)

        if isinstance(target_id, int):
            try:
                await bot.send_video(
                    chat_id=target_id,
                    video=message.video.file_id
                )

                admin_send_state.pop(sender, None)

                await message.answer(
                    "ویدئو با موفقیت ارسال شد. ✅"
                )

            except Exception:
                logger.exception(
                    "Direct video sending failed"
                )

                await message.answer(
                    "ارسال ویدئو ناموفق بود."
                )

            return

    if not is_allowed(sender):
        return

    if not message.video:
        return

    publish_to_channel = (
        sender == ADMIN_ID and admin_mode == "channel"
    )

    await message.answer(
        "ویدئو دریافت شد؛ در حال تبدیل..."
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

            if publish_to_channel:

                await bot.send_video_note(
                    chat_id=CHANNEL_ID,
                    video_note=InputFile(output_path)
                )

                await message.answer(
                    "ویدئومسیج با موفقیت به کانال ارسال شد."
                )

            else:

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
                "تبدیل ویدئو ناموفق بود."
            )

        except Exception:

            logger.exception(
                "Video processing failed"
            )

            await message.answer(
                "هنگام پردازش یا ارسال ویدئو خطایی رخ داد."
            )


# ---------- START BOT ----------

async def main():
    init_db()

    logger.info(
        "Bot started successfully."
    )

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
