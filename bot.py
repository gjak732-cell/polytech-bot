
import os
import asyncio
import aiohttp

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, BufferedInputFile
from aiogram.webhook.aiohttp_server import (
    SimpleRequestHandler,
    setup_application
)

TOKEN = os.getenv("BOT_TOKEN")
HOST = os.getenv("RENDER_EXTERNAL_HOSTNAME")
PORT = int(os.getenv("PORT", 10000))

SCHEDULE_URL = (
    "https://simfpolyteh.ru/api/uploads/1796733200439.png"
)

bot = Bot(token=TOKEN)
dp = Dispatcher()


@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "Привет! 👋\n"
        "Я бот расписания Политехнического колледжа!\n\n"
        "Напиши «расписание», чтобы получить расписание первого корпуса."
    )


@dp.message(Command("raspisanie"))
@dp.message(F.text.lower() == "расписание")
async def schedule(message: Message):
    await message.answer("⏳ Загружаю расписание с сайта...")

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(SCHEDULE_URL) as response:
                response.raise_for_status()
                data = await response.read()

        photo = BufferedInputFile(data, filename="schedule.png")

        await message.answer_photo(
            photo=photo,
            caption="📚 Расписание первого корпуса"
        )

    except Exception as error:
        print("Ошибка загрузки:", error)
        await message.answer("❌ Не удалось получить расписание.")


async def on_startup(bot: Bot):
    await bot.set_webhook(f"https://{HOST}/webhook")
    print("Бот запущен!")


async def on_shutdown(bot: Bot):
    await bot.delete_webhook()


async def health(request):
    return web.Response(text="Bot is running!")


async def main():
    if not TOKEN or not HOST:
        raise RuntimeError("Не заданы BOT_TOKEN или RENDER_EXTERNAL_HOSTNAME")

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    app = web.Application()

    app.router.add_get("/", health)

    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot
    ).register(app, path="/webhook")

    setup_application(app, dp, bot=bot)

    web.run_app(app, host="0.0.0.0", port=PORT)


if __name__ == "__main__":
    asyncio.run(main())
