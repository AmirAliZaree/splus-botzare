import asyncio
import logging
import os
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
from aiosplus import Bot, Dispatcher, F
from aiosplus.filters import CommandStart
from aiosplus.types import InputFile, Message

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "71638002"))

if not TOKEN:
    raise RuntimeError("BOT_TOKEN تنظیم نشده است.")

bot = Bot(token=TOKEN)
dp = Dispatcher()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("video-note-bot")


def make_video_note(source: Path, destination: Path):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    command = [
        ffmpeg, "-y", "-i", str(source),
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
        str(destination),
    ]

    subprocess.run(
        command,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


# پیام شروع برای تمام کاربران
@dp.message(CommandStart())
async def start_message(message: Message):

    logger.info("Start command received")

    await message.answer(
        "سلام ! خوش آمدید🫠❤️‍🩹\n"
        ".\n"
        "‌.\n"
        "قدرت گرفته از < @uzerz >"
    )

    await message.answer(
        "برای استفاده از ربات به سازنده ربات پیام دهید"
    )


# تبدیل ویدیو فقط برای مدیر
@dp.message(F.video)
async def handle_video(message: Message):

    sender = (
        getattr(message.from_user, "id", None)
        if message.from_user else None
    )

    if sender != ADMIN_ID:
        return

    if not message.video:
        return

    await message.answer(
        "ویدیو دریافت شد؛ در حال تبدیل..."
    )

    with tempfile.TemporaryDirectory() as temp_dir:

        folder = Path(temp_dir)
        input_path = folder / "input_video.mp4"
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

            logger.exception(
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


async def main():

    logger.info("Bot is starting...")

    await dp.start_polling(
        bot,
        drop_pending_updates=True
    )


if __name__ == "__main__":
    asyncio.run(main())
