async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN تنظیم نشده است.")

    init_db()

    logging.info("Starting main bot polling...")

    await dp.start_polling(
        bot,
        drop_pending_updates=False
    )


if __name__ == "__main__":
    asyncio.run(main())
