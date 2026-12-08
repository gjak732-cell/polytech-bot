
import os
import asyncio
import aiohttp

from bs4 import BeautifulSoup
from urllib.parse import urljoin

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

SITE_URL = "https://simfpolyteh.ru/schedule"

bot = Bot(token=TOKEN)
dp = Dispatcher()


async def get_schedule():
    async with aiohttp.ClientSession() as session:
        async with session.get(SITE_URL) as response:
            response.raise_for_status()
            html = await response.text()

        soup = BeautifulSoup(html, "html.parser")

        label = soup.find(
            string=lambda text: text and "Первый корпус" in text
        )

        if not label:
            raise Exception("Не найден раздел первого корпуса")

        image = label.find_parent().find_next("img")

        if not image:
            raise Exception("Не найдено изображение расписания")

        image_url = image.get("src")

        if not image_url:
            raise Exception("У изображения нет адреса")

        image_url = urljoin(SITE_URL, image_url)

        async with session.get(image_url) as response:
            response.raise_for_status()
            return await response.read()


@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(
        "Привет! 👋\n"
        "Я бот расписания Политехнического колледжа!\n\n"
        "Напиши «расписание», чтобы получить расписание первого корпуса."
    )


@dp.message(Command("raspisanie"))
@dp.message(F.text.casefold() == "расписание")
async def schedule(message: Message):
    await message.answer("⏳ Ищу актуальное расписание на сайте...")

    try:
        data = await get_schedule()

        photo = BufferedInputFile(
            data,
            filename="schedule.png"
        )

        await message.answer_photo(
            photo=photo,
            caption="📚 Расписание первого корпуса"
        )

    except Exception as error:
        print("Ошибка:", repr(error))
        await message.answer(
            "❌ Не удалось найти расписание на сайте."
        )


async def health(request):
    return web.Response(text="Bot is running!")


async def on_startup(bot: Bot):
    await bot.set_webhook(f"https://{HOST}/webhook")
    print("Бот запущен!")


async def main():
    if not TOKEN or not HOST:
        raise RuntimeError("Не заданы BOT_TOKEN или HOST")

    dp.startup.register(on_startup)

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
