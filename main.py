import os
import logging
from PySPlusthon import Client

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise ValueError("BOT_TOKEN is missing")

bot = Client(TOKEN)

@bot.on_message()
async def on_message(message):
    logging.info("MESSAGE RECEIVED: %s", message.text)

    try:
        await message.reply("ربات فعاله ✅")
    except Exception:
        logging.exception("Reply failed")

if __name__ == "__main__":
    logging.info("Bot is starting...")
    bot.run()
