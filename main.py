import asyncio
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import hmac
import uuid

from pathlib import Path
from urllib.parse import urlparse

import imageio_ffmpeg

from aiosplus import Bot, Dispatcher, F
from aiosplus.types import InputFile, Message
from aiosplus.filters import CommandStart, Command
from aiosplus.utils import InlineKeyboardBuilder

from spluslib import SplusClient


# ================= CONFIG =================

TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "71638002"))
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

SUPPORT_USERNAME = "@YourSupportUsername"

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = os.getenv(
    "DB_PATH",
    str(DATA_DIR / "users.db")
)

MEDIA_DIR = Path(
    os.getenv("MEDIA_DIR", str(DATA_DIR / "design_media"))
)
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

SESSION_PATH = os.getenv(
    "SPLUS_SESSION_PATH",
    str(DATA_DIR / "Amirali_Design")
)

SESSION_FILE = Path(SESSION_PATH + ".session")

MAX_SIZE = 45 * 1024 * 1024
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()

user_client = SplusClient(SESSION_PATH)

admin_states = {}
authenticated_admins = set()
pending_broadcast = {}
user_states = {}

DESIGNS = {
    "red": "🔴 دیزاین قرمز",
    "bw": "⚫ دیزاین سیاه و سفید",
    "cute": "🎀 دیزاین کیوت",
    "dey": "🗓️ دیزاین ۱۸ و ۱۹ دی",
}


# ================= DATABASE =================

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

        db.execute("""
            CREATE TABLE IF NOT EXISTS design_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                source_chat INTEGER,
                message_id INTEGER,
                added_by INTEGER NOT NULL,
                content_type TEXT DEFAULT 'legacy',
                text_content TEXT,
                file_path TEXT,
                caption TEXT
            )
        """)

        user_columns = {
            row[1] for row in
            db.execute("PRAGMA table_info(users)").fetchall()
        }

        if "first_seen" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN first_seen TEXT"
            )

        if "last_seen" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN last_seen TEXT"
            )

        design_columns = {
            row[1] for row in
            db.execute("PRAGMA table_info(design_messages)").fetchall()
        }

        migrations = {
            "content_type": "TEXT DEFAULT 'legacy'",
            "text_content": "TEXT",
            "file_path": "TEXT",
            "caption": "TEXT"
        }

        for column, definition in migrations.items():
            if column not in design_columns:
                db.execute(
                    f"ALTER TABLE design_messages ADD COLUMN "
                    f"{column} {definition}"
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


def save_design_message(
    category,
    admin_id,
    content_type,
    text_content=None,
    file_path=None,
    caption=None
):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            INSERT INTO design_messages (
                category,
                source_chat,
                message_id,
                added_by,
                content_type,
                text_content,
                file_path,
                caption
            )
            VALUES (?, 0, 0, ?, ?, ?, ?, ?)
        """, (
            category,
            admin_id,
            content_type,
            text_content,
            file_path,
            caption
        ))
        db.commit()


def get_design_messages(category):
    with sqlite3.connect(DB_PATH) as db:
        return db.execute("""
            SELECT id, content_type, text_content, file_path, caption
            FROM design_messages
            WHERE category=?
            ORDER BY id ASC
        """, (category,)).fetchall()


def count_design_messages(category):
    with sqlite3.connect(DB_PATH) as db:
        return db.execute(
            "SELECT COUNT(*) FROM design_messages WHERE category=?",
            (category,)
        ).fetchone()[0]


def delete_design_messages(category):
    with sqlite3.connect(DB_PATH) as db:
        rows = db.execute(
            "SELECT file_path FROM design_messages WHERE category=?",
            (category,)
        ).fetchall()

        for row in rows:
            if row[0]:
                try:
                    Path(row[0]).unlink(missing_ok=True)
                except Exception:
                    logging.exception("Could not delete design media")

        db.execute(
            "DELETE FROM design_messages WHERE category=?",
            (category,)
        )
        db.commit()


# ================= KEYBOARDS =================

def main_keyboard(user_id):
    kb = InlineKeyboardBuilder()

    kb.button(text="📥 دانلود از اینستاگرام", callback_data="instagram")
    kb.button(text="🎥 تبدیل فیلم به ویدیو مسیج", callback_data="convert")
    kb.button(text="🎨 دیزاین چنل", callback_data="design")
    kb.button(text="📞 پشتیبانی و سازنده", callback_data="support")
    kb.button(text="📚 راهنمای استفاده", callback_data="help")

    if user_id == ADMIN_ID:
        kb.button(text="🔐 پنل مدیریت", callback_data="admin:open")

    kb.adjust(1)
    return kb.as_markup()


def admin_keyboard():
    kb = InlineKeyboardBuilder()

    kb.button(text="📊 آمار کاربران", callback_data="admin:stats")
    kb.button(text="📢 پیام همگانی", callback_data="admin:broadcast")
    kb.button(text="🎨 مدیریت محتوای دیزاین‌ها", callback_data="design:manage")
    kb.button(text="🚪 خروج از پنل", callback_data="admin:logout")

    kb.adjust(1)
    return kb.as_markup()


def design_keyboard():
    kb = InlineKeyboardBuilder()

    for key, title in DESIGNS.items():
        kb.button(
            text=title,
            callback_data=f"design:{key}"
        )

    kb.adjust(1)
    return kb.as_markup()


def manage_design_keyboard():
    kb = InlineKeyboardBuilder()

    for key, title in DESIGNS.items():
        kb.button(
            text=f"➕ افزودن محتوا: {title}",
            callback_data=f"design:add:{key}"
        )

    kb.button(
        text="📋 مشاهده تعداد محتواها",
        callback_data="design:counts"
    )

    kb.button(
        text="🗑 پاک کردن محتوای یک دسته",
        callback_data="design:delete"
    )

    kb.button(
        text="🔙 بازگشت",
        callback_data="admin:back"
    )

    kb.adjust(1)
    return kb.as_markup()


def confirm_keyboard():
    kb = InlineKeyboardBuilder()

    kb.button(text="✅ تأیید ارسال", callback_data="broadcast:yes")
    kb.button(text="❌ لغو", callback_data="broadcast:no")

    kb.adjust(2)
    return kb.as_markup()


# ================= WELCOME =================

WELCOME = """
🤖 <b>به ربات دانلود و تبدیل ویدیو خوش آمدید!</b>

امکانات ربات:

📥 دانلود ویدیوهای عمومی اینستاگرام
🎥 تبدیل فیلم به ویدیو مسیج گرد
🎨 ارسال دیزاین برای کانال
📞 ارتباط با پشتیبانی

👇 یکی از گزینه‌های زیر را انتخاب کن.
"""


# ================= START =================

@dp.message(CommandStart())
async def start(message: Message):
    user_id = message.from_user.id

    add_user(user_id)
    user_states.pop(user_id, None)

    await message.answer(
        WELCOME,
        reply_markup=main_keyboard(user_id)
    )


# ================= USER BUTTONS =================

@dp.callback_query(F.data == "instagram")
async def instagram_button(callback):
    await callback.answer()

    user_states[callback.from_user.id] = "instagram"

    await callback.message.answer(
        "📥 لینک پست یا ریلز عمومی اینستاگرام را ارسال کن."
    )


@dp.callback_query(F.data == "convert")
async def convert_button(callback):
    await callback.answer()

    user_states[callback.from_user.id] = "convert"

    await callback.message.answer(
        "🎥 فیلم خودت را ارسال کن.\n"
        "🔊 صدای فیلم در صورت وجود حفظ می‌شود."
    )


@dp.callback_query(F.data == "design")
async def design_button(callback):
    await callback.answer()

    await callback.message.answer(
        "🎨 یکی از سبک‌های دیزاین را انتخاب کن:",
        reply_markup=design_keyboard()
    )


async def select_design(callback, category):
    user_id = callback.from_user.id

    if category not in DESIGNS:
        await callback.answer("دسته‌بندی نامعتبر است.", show_alert=True)
        return

    messages = get_design_messages(category)

    await callback.answer()

    if not messages:
        await callback.message.answer(
            "❌ هنوز محتوایی برای این دسته ثبت نشده است."
        )
        return

    user_states[user_id] = f"channel:{category}"

    await callback.message.answer(
        f"✅ انتخاب شد: {DESIGNS[category]}\n\n"
        "حالا آیدی کانال را بفرست.\n"
        "مثال: @MyChannel\n\n"
        "⚠️ حساب دوم باید عضو کانال باشد و اجازه انتشار داشته باشد."
    )


@dp.callback_query(F.data == "design:red")
async def design_red(callback):
    await select_design(callback, "red")


@dp.callback_query(F.data == "design:bw")
async def design_bw(callback):
    await select_design(callback, "bw")


@dp.callback_query(F.data == "design:cute")
async def design_cute(callback):
    await select_design(callback, "cute")


@dp.callback_query(F.data == "design:dey")
async def design_dey(callback):
    await select_design(callback, "dey")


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
        "📥 لینک پست عمومی اینستاگرام را بفرست.\n\n"
        "🎥 برای تبدیل، فیلم خودت را ارسال کن.\n\n"
        "🎨 برای دیزاین چنل، دسته‌بندی را انتخاب کن و آیدی کانالت را بفرست.\n\n"
        "حساب دوم باید در کانال اجازه انتشار داشته باشد."
    )


# ================= ADMIN SECURITY =================

def is_admin(user_id):
    return user_id == ADMIN_ID


async def show_admin_panel(message):
    await message.answer(
        "🔐 <b>پنل مدیریت ربات</b>\n\n"
        "یکی از امکانات زیر را انتخاب کن:",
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
        "🔒 رمز اختصاصی پنل مدیریت را وارد کن:"
    )


@dp.callback_query(F.data == "admin:open")
async def admin_open(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id):
        await callback.answer(
            "⛔ دسترسی غیرمجاز",
            show_alert=True
        )
        return

    await callback.answer()

    if user_id in authenticated_admins:
        await show_admin_panel(callback.message)
    else:
        admin_states[user_id] = "password"

        await callback.message.answer(
            "🔒 رمز اختصاصی پنل مدیریت را وارد کن:"
        )


@dp.callback_query(F.data.startswith("admin:"))
async def admin_actions(callback):
    user_id = callback.from_user.id
    data = callback.data

    if not is_admin(user_id):
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    if data == "admin:open":
        return

    if data == "admin:back":
        if user_id not in authenticated_admins:
            await callback.answer(
                "ابتدا وارد پنل شوید.",
                show_alert=True
            )
            return

        await callback.answer()
        await show_admin_panel(callback.message)
        return

    if user_id not in authenticated_admins:
        await callback.answer(
            "ابتدا وارد پنل مدیریت شوید.",
            show_alert=True
        )
        return

    await callback.answer()

    if data == "admin:stats":
        users, downloads, conversions, active = get_stats()

        await callback.message.answer(
            "📊 <b>آمار کامل ربات</b>\n\n"
            f"👥 کل کاربران: {users}\n"
            f"🟢 کاربران فعال در ۳۰ روز اخیر: {active}\n"
            f"📥 مجموع دانلودها: {downloads}\n"
            f"🎥 مجموع تبدیل‌ها: {conversions}"
        )

    elif data == "admin:broadcast":
        admin_states[user_id] = "broadcast"

        await callback.message.answer(
            "📢 پیام متنی موردنظر برای ارسال همگانی را بفرست.\n"
            "برای لغو: /cancel"
        )

    elif data == "admin:logout":
        authenticated_admins.discard(user_id)
        admin_states.pop(user_id, None)

        await callback.message.answer(
            "🚪 از پنل مدیریت خارج شدی.",
            reply_markup=main_keyboard(user_id)
        )


# ================= DESIGN MANAGEMENT =================

@dp.callback_query(F.data == "design:manage")
async def design_manage(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id) or user_id not in authenticated_admins:
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    await callback.answer()

    await callback.message.answer(
        "🎨 <b>مدیریت محتوای دیزاین‌ها</b>\n\n"
        "دسته موردنظر را انتخاب کن و سپس متن یا فایل را بفرست.",
        reply_markup=manage_design_keyboard()
    )


@dp.callback_query(F.data.startswith("design:add:"))
async def design_add(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id) or user_id not in authenticated_admins:
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    category = callback.data.split(":")[-1]

    if category not in DESIGNS:
        await callback.answer("دسته‌بندی نامعتبر است.", show_alert=True)
        return

    await callback.answer()

    admin_states[user_id] = f"add_content:{category}"

    await callback.message.answer(
        f"📥 متن، عکس، ویدیو یا فایلی را برای "
        f"{DESIGNS[category]} بفرست.\n\n"
        "برای لغو /cancel را بفرست."
    )


@dp.callback_query(F.data == "design:counts")
async def design_counts(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id) or user_id not in authenticated_admins:
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    await callback.answer()

    result = "📋 <b>تعداد محتواهای ثبت‌شده</b>\n\n"

    for key, title in DESIGNS.items():
        result += f"{title}: {count_design_messages(key)} مورد\n"

    await callback.message.answer(result)


@dp.callback_query(F.data == "design:delete")
async def design_delete_menu(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id) or user_id not in authenticated_admins:
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    await callback.answer()

    kb = InlineKeyboardBuilder()

    for key, title in DESIGNS.items():
        kb.button(
            text=f"🗑 {title}",
            callback_data=f"design:delete:{key}"
        )

    kb.adjust(1)

    await callback.message.answer(
        "کدام دسته را می‌خواهی خالی کنی؟",
        reply_markup=kb.as_markup()
    )


@dp.callback_query(F.data.startswith("design:delete:"))
async def design_delete(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id) or user_id not in authenticated_admins:
        await callback.answer("⛔ دسترسی غیرمجاز", show_alert=True)
        return

    category = callback.data.split(":")[-1]

    if category not in DESIGNS:
        await callback.answer("دسته نامعتبر است.", show_alert=True)
        return

    delete_design_messages(category)

    await callback.answer("محتوای دسته پاک شد.", show_alert=True)

    await callback.message.answer(
        f"🗑 محتوای {DESIGNS[category]} پاک شد."
    )


# ================= SAVE ADMIN CONTENT =================

async def save_admin_content(
    message,
    content_type,
    text_content=None,
    file_id=None,
    filename=None,
    caption=None
):
    user_id = message.from_user.id
    state = admin_states.get(user_id, "")

    if not state.startswith("add_content:"):
        return False

    if not is_admin(user_id) or user_id not in authenticated_admins:
        return False

    category = state.split(":")[1]

    if category not in DESIGNS:
        admin_states.pop(user_id, None)
        return False

    saved_path = None

    try:
        if file_id:
            file_info = await bot.get_file(file_id=file_id)

            extension = Path(filename or "").suffix or ".bin"

            saved_path = MEDIA_DIR / (
                f"{uuid.uuid4().hex}{extension}"
            )

            await bot.download_file(
                file_info,
                destination=saved_path
            )

            if saved_path.stat().st_size > MAX_SIZE:
                saved_path.unlink(missing_ok=True)

                await message.answer(
                    "❌ حجم فایل بیشتر از ۴۵ مگابایت است."
                )
                return True

        save_design_message(
            category=category,
            admin_id=user_id,
            content_type=content_type,
            text_content=text_content,
            file_path=str(saved_path) if saved_path else None,
            caption=caption
        )

        await message.answer(
            f"✅ محتوا به {DESIGNS[category]} اضافه شد.\n"
            f"تعداد کل: {count_design_messages(category)}"
        )

        return True

    except Exception:
        logging.exception("Save design content failed")

        if saved_path and saved_path.exists():
            saved_path.unlink(missing_ok=True)

        await message.answer(
            "❌ ذخیره محتوا ناموفق بود."
        )

        return True


# ================= TEXT HANDLER =================

@dp.message(F.text)
async def text_handler(message: Message):
    user_id = message.from_user.id
    text = (message.text or "").strip()

    add_user(user_id)

    state = admin_states.get(user_id)
    user_state = user_states.get(user_id)

    if text == "/cancel":
        admin_states.pop(user_id, None)
        pending_broadcast.pop(user_id, None)
        user_states.pop(user_id, None)

        await message.answer("❌ عملیات لغو شد.")
        return

    # Admin password
    if state == "password" and is_admin(user_id):
        if not ADMIN_PASSWORD:
            await message.answer(
                "❌ رمز مدیریت تنظیم نشده است."
            )
            return

        if hmac.compare_digest(text, ADMIN_PASSWORD):
            authenticated_admins.add(user_id)
            admin_states.pop(user_id, None)

            await message.answer("✅ رمز صحیح است.")
            await show_admin_panel(message)
        else:
            await message.answer("❌ رمز اشتباه است.")

        return

    # Save text content
    if state and state.startswith("add_content:"):
        await save_admin_content(
            message,
            content_type="text",
            text_content=text
        )
        return

    # Broadcast
    if state == "broadcast" and is_admin(user_id):
        if user_id not in authenticated_admins:
            admin_states.pop(user_id, None)
            return

        pending_broadcast[user_id] = text
        admin_states.pop(user_id, None)

        await message.answer(
            "📢 <b>پیش‌نمایش پیام همگانی</b>\n\n"
            f"{text}\n\n"
            "ارسال تأیید می‌شود؟",
            reply_markup=confirm_keyboard()
        )
        return

    # Channel publishing
    if user_state and user_state.startswith("channel:"):
        category = user_state.split(":")[1]

        if not (
            text.startswith("@")
            or text.lstrip("-").isdigit()
        ):
            await message.answer(
                "❌ آیدی کانال معتبر نیست.\n"
                "مثال: @MyChannel"
            )
            return

        channel = (
            int(text)
            if text.lstrip("-").isdigit()
            else text
        )

        messages = get_design_messages(category)

        if not messages:
            await message.answer(
                "❌ این دسته محتوا ندارد."
            )
            user_states.pop(user_id, None)
            return

        status = await message.answer(
            "⏳ حساب دوم در حال انتشار محتواست..."
        )

        success = 0
        failed = 0

        for item in messages:
            _, content_type, text_content, file_path, caption = item

            try:
                if content_type == "text":
                    await user_client.send_message(
                        channel,
                        text_content or ""
                    )

                elif content_type in (
                    "photo",
                    "video",
                    "document"
                ):
                    if not file_path or not Path(file_path).exists():
                        raise FileNotFoundError(
                            "Design media file not found"
                        )

                    await user_client.send_file(
                        channel,
                        file_path,
                        caption=caption or "",
                        progress=False
                    )

                else:
                    # پیام‌های قدیمی دیتابیس باید دوباره ذخیره شوند.
                    raise RuntimeError(
                        "این محتوای قدیمی باید دوباره ثبت شود."
                    )

                success += 1

            except Exception:
                logging.exception(
                    "Second account publishing failed"
                )
                failed += 1

            await asyncio.sleep(0.7)

        user_states.pop(user_id, None)

        try:
            await status.delete()
        except Exception:
            pass

        await message.answer(
            "📊 <b>گزارش انتشار دیزاین</b>\n\n"
            f"🎨 دسته: {DESIGNS[category]}\n"
            f"✅ ارسال موفق: {success}\n"
            f"❌ ارسال ناموفق: {failed}\n\n"
            "اگر ارسال ناموفق بود، عضویت و دسترسی حساب دوم "
            "به کانال را بررسی کن.",
            reply_markup=main_keyboard(user_id)
        )
        return

    # Instagram link
    if valid_instagram_url(text):
        user_states.pop(user_id, None)
        await instagram_download(message, text)
        return

    if "instagram.com/" in text:
        await message.answer(
            "❌ لینک اینستاگرام معتبر نیست."
        )


# ================= PHOTO HANDLER =================

@dp.message(F.photo)
async def photo_handler(message: Message):
    user_id = message.from_user.id
    add_user(user_id)

    photo = message.photo[-1]

    saved = await save_admin_content(
        message,
        content_type="photo",
        file_id=photo.file_id,
        filename="design.jpg",
        caption=message.caption
    )

    if saved:
        return


# ================= VIDEO HANDLER =================

@dp.message(F.video)
async def video_handler(message: Message):
    user_id = message.from_user.id
    add_user(user_id)

    video = message.video

    saved = await save_admin_content(
        message,
        content_type="video",
        file_id=video.file_id,
        filename="design.mp4",
        caption=message.caption
    )

    if saved:
        return

    if video.file_size and video.file_size > MAX_SIZE:
        await message.answer(
            "❌ حجم فیلم بیشتر از ۴۵ مگابایت است."
        )
        return

    await convert_video(
        message,
        video.file_id,
        ".mp4"
    )


# ================= DOCUMENT HANDLER =================

@dp.message(F.document)
async def document_handler(message: Message):
    user_id = message.from_user.id
    add_user(user_id)

    doc = message.document

    if not doc:
        return

    filename = getattr(doc, "file_name", "") or "design.bin"

    mime = getattr(doc, "mime_type", "") or ""

    saved = await save_admin_content(
        message,
        content_type="document",
        file_id=doc.file_id,
        filename=filename,
        caption=message.caption
    )

    if saved:
        return

    if not (
        mime.startswith("video/")
        or filename.lower().endswith(
            (".mp4", ".mov", ".mkv", ".webm")
        )
    ):
        return

    if doc.file_size and doc.file_size > MAX_SIZE:
        await message.answer(
            "❌ حجم فایل بیشتر از ۴۵ مگابایت است."
        )
        return

    await convert_video(
        message,
        doc.file_id,
        Path(filename).suffix or ".mp4"
    )


# ================= BROADCAST =================

@dp.callback_query(F.data.startswith("broadcast:"))
async def broadcast_handler(callback):
    user_id = callback.from_user.id

    if not is_admin(user_id) or user_id not in authenticated_admins:
        await callback.answer(
            "⛔ دسترسی غیرمجاز",
            show_alert=True
        )
        return

    await callback.answer()

    if callback.data == "broadcast:no":
        pending_broadcast.pop(user_id, None)

        await callback.message.answer(
            "❌ ارسال لغو شد."
        )
        return

    if callback.data != "broadcast:yes":
        return

    text = pending_broadcast.pop(user_id, None)

    if not text:
        await callback.message.answer(
            "پیامی برای ارسال وجود ندارد."
        )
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
                "Broadcast failed for %s",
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
        f"✅ موفق: {success}\n"
        f"❌ ناموفق: {failed}",
        reply_markup=admin_keyboard()
    )


# ================= INSTAGRAM =================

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

        _, error = await process.communicate()

        if process.returncode != 0:
            raise RuntimeError(
                "دریافت ویدیو ممکن نشد."
            )

        files = [
            p for p in folder.iterdir()
            if p.suffix.lower() in (
                ".mp4", ".mkv", ".webm", ".mov"
            )
        ]

        if not files:
            raise RuntimeError(
                "فایل ویدیو پیدا نشد."
            )

        video = max(
            files,
            key=lambda p: p.stat().st_size
        )

        if video.stat().st_size > MAX_SIZE:
            raise RuntimeError(
                "حجم ویدیو بیشتر از حد مجاز است."
            )

        await bot.send_video(
            chat_id=message.chat.id,
            video=InputFile(video),
            caption="✅ ویدیو آماده است."
        )

        update_count(user_id, "downloads")

    except Exception:
        logging.exception("Instagram error")

        await message.answer(
            "❌ دریافت ویدیو ناموفق بود. لینک عمومی دیگری امتحان کن."
        )

    finally:
        try:
            await status.delete()
        except Exception:
            pass

        shutil.rmtree(
            folder,
            ignore_errors=True
        )


# ================= VIDEO CONVERTER =================

async def convert_video(message, file_id, suffix):
    user_id = message.from_user.id

    folder = Path(tempfile.mkdtemp())

    status = await message.answer(
        "⏳ در حال تبدیل ویدیو..."
    )

    try:
        file_info = await bot.get_file(
            file_id=file_id
        )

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

        _, error = await process.communicate()

        if process.returncode != 0 or not output.exists():
            raise RuntimeError(
                "تبدیل ویدیو ناموفق بود."
            )

        if output.stat().st_size > MAX_SIZE:
            raise RuntimeError(
                "حجم خروجی بیشتر از حد مجاز است."
            )

        await bot.send_video_note(
            chat_id=message.chat.id,
            video_note=InputFile(output)
        )

        update_count(user_id, "conversions")

        await message.answer(
            "✅ ویدیو مسیج آماده شد.",
            reply_markup=main_keyboard(user_id)
        )

    except Exception:
        logging.exception("Conversion error")

        await message.answer(
            "❌ تبدیل ویدیو ناموفق بود."
        )

    finally:
        try:
            await status.delete()
        except Exception:
            pass

        shutil.rmtree(
            folder,
            ignore_errors=True
        )


# ================= RUN =================

async def main():
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN را در Railway تنظیم کن."
        )

    if not ADMIN_PASSWORD:
        raise RuntimeError(
            "ADMIN_PASSWORD را در Railway تنظیم کن."
        )

    if not SESSION_FILE.exists():
        raise RuntimeError(
            f"نشست حساب دوم پیدا نشد: {SESSION_FILE}"
        )

    init_db()

    logging.info("Connecting second Soroush Plus account...")

    try:
        await user_client.start()

        me = await user_client.get_me()

        logging.info(
            "Second account connected: %s",
            me.get("first_name", "Unknown")
        )

        logging.info("Main bot started.")

        await dp.start_polling(
            bot,
            drop_pending_updates=True
        )

    finally:
        try:
            await user_client.stop()
        except Exception:
            logging.exception(
                "Could not stop second account"
            )


if __name__ == "__main__":
    asyncio.run(main())
