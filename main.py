
import os
import logging
from PySPlusthon import Client

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing")

bot = Client(TOKEN)

@bot.on_message()
async def handle_message(message):
    print("MESSAGE RECEIVED", flush=True)
    print("TEXT:", getattr(message, "text", None), flush=True)
    print("VIDEO:", bool(getattr(message, "video", None)), flush=True)
    print("SENDER:", getattr(message, "from_user", None), flush=True)

if __name__ == "__main__":
    bot.run()
