import os
from PySPlusthon import Client

TOKEN = os.environ["BOT_TOKEN"]

bot = Client(TOKEN)

@bot.on_message()
async def on_message(message):
    print("New message received")

if __name__ == "__main__":
    bot.run()
