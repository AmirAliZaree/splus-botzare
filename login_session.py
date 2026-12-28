
import asyncio
import os
from pathlib import Path
from spluslib import SplusClient

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

SESSION_PATH = os.getenv(
    "SPLUS_SESSION_PATH",
    str(DATA_DIR / "Amirali_Design")
)


async def main():
    phone = input(
        "شماره حساب دوم با کد کشور را وارد کن: "
    ).strip()

    client = SplusClient(SESSION_PATH)

    try:
        await client.start(phone=phone)

        me = await client.get_me()

        print("ورود موفق بود.")
        print("نام حساب:", me.get("first_name", "Unknown"))
        print("مسیر نشست:", SESSION_PATH + ".session")

    finally:
        await client.stop()


if __name__ == "__main__":
    asyncio.run(main())
