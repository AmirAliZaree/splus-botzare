import os
import logging
from PySPlusthon import Client

logging.basicConfig(level=logging.INFO)

bot = Client(os.environ["BOT_TOKEN"])

@bot.on_message()
async def on_message(message):
    print("MESSAGE RECEIVED", flush=True)
    print("TEXT:", message.text, flush=True)

if __name__ == "__main__":
    bot.run()
