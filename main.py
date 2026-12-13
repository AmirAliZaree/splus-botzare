import os
from PySPlusthon import Client

TOKEN = os.environ.get("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing!")

OWNER_ID = 71638002

bot = Client(TOKEN)

@bot.on_message()
async def handle_message(message):
    print("New message received")

    # فعلاً فقط آزمایش دریافت پیام
    print("Message type:", type(message).__name__)

if __name__ == "__main__":
    bot.run()
