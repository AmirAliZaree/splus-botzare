import os
import tempfile
import logging
import subprocess

from PySPlusthon import Client

TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = 71638002

logging.basicConfig(level=logging.INFO)

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing!")

bot = Client(TOKEN)


@bot.on_message()
async def handle_message(message):
    try:
        if message.from_user.id != OWNER_ID:
            return

        if not message.video:
            return

        with tempfile.TemporaryDirectory() as folder:
            input_file = os.path.join(folder, "input.mp4")
            output_file = os.path.join(folder, "output.mp4")

            # دریافت فایل ویدیو
            await message.download(input_file)

            # تبدیل به ویدیوی مربعی
            subprocess.run([
                "ffmpeg", "-y",
                "-i", input_file,
                "-vf",
                "scale=480:480:force_original_aspect_ratio=decrease,"
                "pad=480:480:(ow-iw)/2:(oh-ih)/2",
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-an",
                "-t", "60",
                output_file
            ], check=True)

            # ارسال به صورت Video Note
            await bot.send_file(
                message.chat.id,
                output_file,
                video_note=True
            )

    except Exception:
        logging.exception("Video processing failed")


if __name__ == "__main__":
    bot.run()
