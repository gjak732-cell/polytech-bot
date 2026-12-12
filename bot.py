
import asyncio
import logging
import os
import io
import re
from difflib import SequenceMatcher
from urllib.parse import urljoin, urlparse
from pathlib import PurePosixPath

import aiohttp
import pytesseract
from PIL import Image, ImageOps
from bs4 import BeautifulSoup

from aiohttp import web

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message,
    CallbackQuery,
    BufferedInputFile,
    InlineKeyboardMarkup,
    InlineKeyboardButton
)
from aiogram.webhook.aiohttp_server import (
    SimpleRequestHandler,
    setup_application
)


TOKEN = os.getenv("BOT_TOKEN")
HOST = os.getenv("RENDER_EXTERNAL_HOSTNAME")
PORT = int(os.getenv("PORT", "10000"))

WEBHOOK_PATH = "/telegram-webhook"
SCHEDULE_PAGE = "https://simfpolyteh.ru/schedule"

logging.basicConfig(level=logging.INFO)
dp = Dispatcher()


# Нормализуем название группы для сравнения с OCR
def normalize(text):
    text = text.upper().replace("З", "3")
    text = text.replace("О", "0")
    return re.sub(r"[^А-ЯA-Z0-9]", "", text)


# Получаем свежую фотографию с сайта
async def get_schedule_image():

    timeout = aiohttp.ClientTimeout(total=60)
    headers = {"User-Agent": "Mozilla/5.0"}

    async with aiohttp.ClientSession(
        timeout=timeout,
        headers=headers
    ) as session:

        async with session.get(SCHEDULE_PAGE) as response:
            response.raise_for_status()
            html = await response.text()

        soup = BeautifulSoup(html, "html.parser")

        label = soup.find(
            string=lambda text: (
                text and "Первый корпус" in text
            )
        )

        if label is None:
            raise Exception("Не найден раздел первого корпуса")

        image = label.find_next("img")

        if image is None:
            raise Exception("Не найдена фотография расписания")

        image_url = (
            image.get("src")
            or image.get("data-src")
        )

        if not image_url:
            raise Exception("Не найден адрес фотографии")

        image_url = urljoin(SCHEDULE_PAGE, image_url)

        async with session.get(image_url) as response:
            response.raise_for_status()

            content_type = response.headers.get(
                "Content-Type", ""
            )

            if not content_type.startswith("image/"):
                raise Exception("Сайт вернул не фотографию")

            image_data = await response.read()

        if not image_data:
            raise Exception("Фотография пустая")

        return image_data


# Находим название группы на фотографии
def find_group_box(image, group):

    prepared = ImageOps.grayscale(image)
    prepared = ImageOps.autocontrast(prepared)

    # Увеличиваем изображение для распознавания
    scale = 2
    prepared = prepared.resize(
        (prepared.width * scale, prepared.height * scale)
    )

    data = pytesseract.image_to_data(
        prepared,
        lang="rus+eng",
        config="--psm 11",
        output_type=pytesseract.Output.DICT
    )

    target = normalize(group)
    found = []

    # Собираем слова в строки OCR
    lines = {}

    for i, word in enumerate(data["text"]):
        word = word.strip()

        if not word:
            continue

        key = (
            data["block_num"][i],
            data["par_num"][i],
            data["line_num"][i]
        )

        if key not in lines:
            lines[key] = []

        lines[key].append({
            "text": word,
            "left": data["left"][i],
            "top": data["top"][i],
            "width": data["width"][i],
            "height": data["height"][i]
        })

    for words in lines.values():

        line_text = normalize(
            "".join(word["text"] for word in words)
        )

        ratio = SequenceMatcher(
            None,
            target,
            line_text
        ).ratio()

        if target in line_text or ratio >= 0.82:

            left = min(w["left"] for w in words)
            top = min(w["top"] for w in words)

            right = max(
                w["left"] + w["width"] for w in words
            )

            bottom = max(
                w["top"] + w["height"] for w in words
            )

            found.append((
                left / scale,
                top / scale,
                right / scale,
                bottom / scale,
                ratio
            ))

    if not found:
        raise Exception(
            f"Не удалось найти группу {group} на фотографии"
        )

    # Берём наиболее подходящее совпадение
    found.sort(key=lambda item: item[4], reverse=True)

    return found[0][:4]


# Определяем вертикальные границы колонки
def find_vertical_lines(image):

    gray = ImageOps.grayscale(image)
    width, height = gray.size

    candidates = []

    for x in range(width):

        dark = 0

        for y in range(height):
            if gray.getpixel((x, y)) < 100:
                dark += 1

        if dark > height * 0.25:
            candidates.append(x)

    lines = []

    if candidates:
        start = candidates[0]
        previous = candidates[0]

        for x in candidates[1:]:

            if x > previous + 3:
                lines.append((start + previous) // 2)
                start = x

            previous = x

        lines.append((start + previous) // 2)

    return lines


# Обрезаем колонку нужной группы
def extract_group_image(image_data, group):

    image = Image.open(
        io.BytesIO(image_data)
    ).convert("RGB")

    left, top, right, bottom = find_group_box(
        image,
        group
    )

    vertical_lines = find_vertical_lines(image)

    center_x = (left + right) / 2

    left_lines = [
        x for x in vertical_lines if x < center_x
    ]

    right_lines = [
        x for x in vertical_lines if x > center_x
    ]

    if not left_lines or not right_lines:
        raise Exception(
            "Не удалось определить границы колонки группы"
        )

    x0 = max(left_lines)
    x1 = min(right_lines)

    # Небольшой отступ от линий таблицы
    padding = 2

    x0 = max(0, x0 + padding)
    x1 = min(image.width, x1 - padding)

    if x1 <= x0:
        raise Exception("Неверные границы вырезки")

    # Вырезаем всю высоту выбранной колонки
    result = image.crop((
        x0,
        0,
        x1,
        image.height
    ))

    output = io.BytesIO()

    result.save(
        output,
        format="PNG"
    )

    return output.getvalue()


# Получение и обработка расписания
async def get_group_schedule(group):

    image_data = await get_schedule_image()

    cropped = await asyncio.to_thread(
        extract_group_image,
        image_data,
        group
    )

    return cropped


# Кнопки выбора группы
def group_keyboard():

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="34ИСП-П",
                    callback_data="group:34ИСП-П"
                )
            ],
            [
                InlineKeyboardButton(
                    text="3ИСП-В1",
                    callback_data="group:3ИСП-В1"
                )
            ]
        ]
    )


# Команда старт
@dp.message(Command("start"))
async def start(message: Message):

    await message.answer(
        "Привет! 👋\n"
        "Я бот расписания Политехнического колледжа.\n\n"
        "Выбери свою группу:",
        reply_markup=group_keyboard()
    )


# Команда расписание
@dp.message(Command("raspisanie"))
@dp.message(F.text.casefold() == "расписание")
async def schedule(message: Message):

    await message.answer(
        "Выбери свою группу:",
        reply_markup=group_keyboard()
    )


# Пользователь выбрал группу
@dp.callback_query(F.data.startswith("group:"))
async def send_group_schedule(callback: CallbackQuery):

    group = callback.data.split(":", 1)[1]

    await callback.answer("Загружаю расписание...")

    status = await callback.message.answer(
        f"⏳ Ищу актуальное расписание группы {group}..."
    )

    try:

        image_data = await get_group_schedule(group)

        photo = BufferedInputFile(
            image_data,
            filename=f"{group}.png"
        )

        await callback.message.answer_photo(
            photo=photo,
            caption=f"📚 Расписание группы {group}"
        )

        await status.delete()

    except Exception:

        logging.exception("Ошибка получения расписания")

        await status.edit_text(
            "❌ Не удалось найти или обрезать расписание. "
            "Попробуй позже."
        )


# Проверка работы сервера
async def health(request):

    return web.Response(text="Bot is running!")


# Установка webhook
async def on_startup(bot: Bot):

    webhook_url = f"https://{HOST}{WEBHOOK_PATH}"

    await bot.set_webhook(webhook_url)

    logging.info("Webhook установлен: %s", webhook_url)


async def on_shutdown(bot: Bot):

    await bot.session.close()


# Запуск
def main():

    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN")

    if not HOST:
        raise RuntimeError("Не найден RENDER_EXTERNAL_HOSTNAME")

    bot = Bot(token=TOKEN)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    app = web.Application()

    app.router.add_get("/", health)

    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot
    ).register(
        app,
        path=WEBHOOK_PATH
    )

    setup_application(
        app,
        dp,
        bot=bot
    )

    web.run_app(
        app,
        host="0.0.0.0",
        port=PORT
    )


if __name__ == "__main__":
    main()
