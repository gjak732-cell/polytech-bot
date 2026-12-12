
import asyncio
import io
import logging
import os
import re
from difflib import SequenceMatcher
from urllib.parse import urljoin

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
    InlineKeyboardButton,
)
from aiogram.webhook.aiohttp_server import (
    SimpleRequestHandler,
    setup_application,
)


# ---------------- НАСТРОЙКИ ----------------

TOKEN = os.getenv("BOT_TOKEN")
HOST = os.getenv("RENDER_EXTERNAL_HOSTNAME")
PORT = int(os.getenv("PORT", "10000"))

WEBHOOK_PATH = "/telegram-webhook"
SCHEDULE_PAGE = "https://simfpolyteh.ru/schedule"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

dp = Dispatcher()


# ---------------- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ----------------

def normalize(text):
    text = text.upper()
    text = text.replace("З", "3")
    text = text.replace("О", "0")
    return re.sub(r"[^А-ЯA-Z0-9]", "", text)


def group_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="34ИСП-П",
                    callback_data="group:34ИСП-П",
                )
            ],
            [
                InlineKeyboardButton(
                    text="3ИСП-В1",
                    callback_data="group:3ИСП-В1",
                )
            ],
        ]
    )


# ---------------- ЗАГРУЗКА ФОТОГРАФИИ ----------------

async def get_schedule_image():

    timeout = aiohttp.ClientTimeout(total=60)

    headers = {
        "User-Agent": "Mozilla/5.0"
    }

    async with aiohttp.ClientSession(
        timeout=timeout,
        headers=headers,
    ) as session:

        async with session.get(SCHEDULE_PAGE) as response:
            response.raise_for_status()
            html = await response.text()

        soup = BeautifulSoup(html, "html.parser")

        # Ищем раздел первого корпуса
        label = soup.find(
            string=lambda text: (
                text and "Первый корпус" in text
            )
        )

        candidates = []

        if label:
            img = label.find_next("img")

            if img:
                candidates.extend([
                    img.get("src"),
                    img.get("data-src"),
                    img.get("data-original"),
                ])

                parent = img.find_parent("a")

                if parent:
                    candidates.append(parent.get("href"))

        # Запасной поиск изображений расписания
        for img in soup.find_all("img"):
            candidates.extend([
                img.get("src"),
                img.get("data-src"),
                img.get("data-original"),
            ])

        image_url = None

        for candidate in candidates:
            if not candidate:
                continue

            candidate = urljoin(SCHEDULE_PAGE, candidate)

            if "/api/uploads/" in candidate:
                image_url = candidate
                break

        if not image_url:
            raise RuntimeError(
                "На странице не удалось найти фотографию первого корпуса"
            )

        logging.info("Найдена фотография: %s", image_url)

        async with session.get(image_url) as response:
            response.raise_for_status()

            content_type = response.headers.get(
                "Content-Type", ""
            )

            if not content_type.startswith("image/"):
                raise RuntimeError(
                    f"Вместо фотографии получен: {content_type}"
                )

            image_data = await response.read()

        if not image_data:
            raise RuntimeError("Фотография пустая")

        logging.info(
            "Фотография загружена: %s байт",
            len(image_data),
        )

        return image_data


# ---------------- ПОИСК ГРУППЫ ----------------


def find_group_position(image, group):
    prepared = ImageOps.grayscale(image)
    prepared = ImageOps.autocontrast(prepared)

    scale = 2
    prepared = prepared.resize(
        (prepared.width * scale, prepared.height * scale)
    )

    logging.info("Начинаю OCR распознавание группы: %s", group)

    data = pytesseract.image_to_data(
        prepared,
        lang="rus+eng",
        config="--psm 11",
        output_type=pytesseract.Output.DICT,
        timeout=40,
    )

    logging.info("OCR распознавание завершено")

    target = normalize(group)
    lines = {}
    headers = []

    for i, word in enumerate(data["text"]):
        word = word.strip()
        if not word:
            continue

        key = (
            data["block_num"][i],
            data["par_num"][i],
            data["line_num"][i],
        )

        lines.setdefault(key, []).append({
            "text": word,
            "left": data["left"][i],
            "top": data["top"][i],
            "width": data["width"][i],
            "height": data["height"][i],
        })

    found = []

    for words in lines.values():
        text = "".join(w["text"] for w in words)
        normalized = normalize(text)

        if not normalized:
            continue

        left = min(w["left"] for w in words)
        top = min(w["top"] for w in words)
        right = max(w["left"] + w["width"] for w in words)
        bottom = max(w["top"] + w["height"] for w in words)

        ratio = SequenceMatcher(
            None, target, normalized
        ).ratio()

        if target in normalized or ratio >= 0.75:
            found.append({
                "left": left / scale,
                "top": top / scale,
                "right": right / scale,
                "bottom": bottom / scale,
                "score": ratio,
            })

        if (
            4 <= len(normalized) <= 12
            and re.match(r"^\d+[А-ЯA-Z0-9]+$", normalized)
        ):
            headers.append({
                "left": left / scale,
                "top": top / scale,
                "right": right / scale,
                "bottom": bottom / scale,
            })

    if not found:
        raise RuntimeError(
            f"OCR не нашёл группу {group} на фотографии"
        )

    found.sort(
        key=lambda item: item["score"],
        reverse=True,
    )

    result = found[0]

    logging.info("Группа %s найдена: %s", group, result)

    return result, headers

data = pytesseract.image_to_data(
    prepared,
    lang="rus+eng",
    config="--psm 11",
    output_type=pytesseract.Output.DICT,
    timeout=40,
)

logging.info("OCR распознавание завершено")

    target = normalize(group)

    lines = {}

    for i, word in enumerate(data["text"]):

        word = word.strip()

        if not word:
            continue

        key = (
            data["block_num"][i],
            data["par_num"][i],
            data["line_num"][i],
        )

        if key not in lines:
            lines[key] = []

        lines[key].append({
            "text": word,
            "left": data["left"][i],
            "top": data["top"][i],
            "width": data["width"][i],
            "height": data["height"][i],
        })

    found = []
    headers = []

    for words in lines.values():

        text = "".join(w["text"] for w in words)
        normalized = normalize(text)

        if not normalized:
            continue

        left = min(w["left"] for w in words)
        top = min(w["top"] for w in words)

        right = max(
            w["left"] + w["width"]
            for w in words
        )

        bottom = max(
            w["top"] + w["height"]
            for w in words
        )

        ratio = SequenceMatcher(
            None,
            target,
            normalized,
        ).ratio()

        if target in normalized or ratio >= 0.75:

            found.append({
                "left": left / scale,
                "top": top / scale,
                "right": right / scale,
                "bottom": bottom / scale,
                "score": ratio,
            })

        # Запоминаем возможные заголовки других групп
        if (
            4 <= len(normalized) <= 12
            and re.match(r"^\d+[А-ЯA-Z0-9]+$", normalized)
        ):
            headers.append({
                "left": left / scale,
                "top": top / scale,
                "right": right / scale,
                "bottom": bottom / scale,
            })

    if not found:
        raise RuntimeError(
            f"OCR не нашёл группу {group} на фотографии"
        )

    found.sort(
        key=lambda item: item["score"],
        reverse=True,
    )

    result = found[0]

    logging.info(
        "Группа %s найдена: %s",
        group,
        result,
    )

    return result, headers


# ---------------- ГРАНИЦЫ ТАБЛИЦЫ ----------------

def find_vertical_lines(image):

    gray = ImageOps.grayscale(image)

    width, height = gray.size
    candidates = []

    for x in range(width):

        dark = sum(
            1
            for y in range(height)
            if gray.getpixel((x, y)) < 110
        )

        if dark > height * 0.20:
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


# ---------------- ОБРЕЗКА РАСПИСАНИЯ ----------------

def extract_group_image(image_data, group):

    image = Image.open(
        io.BytesIO(image_data)
    ).convert("RGB")

    position, headers = find_group_position(
        image,
        group,
    )

    center_x = (
        position["left"] + position["right"]
    ) / 2

    center_y = (
        position["top"] + position["bottom"]
    ) / 2

    vertical_lines = find_vertical_lines(image)

    left_lines = [
        x for x in vertical_lines
        if x < center_x
    ]

    right_lines = [
        x for x in vertical_lines
        if x > center_x
    ]

    if not left_lines or not right_lines:
        raise RuntimeError(
            "Не удалось определить границы столбца группы"
        )

    x0 = max(left_lines)
    x1 = min(right_lines)

    # Ищем следующий заголовок группы
    # в том же столбце таблицы
    next_headers = []

    for header in headers:

        header_x = (
            header["left"] + header["right"]
        ) / 2

        header_y = (
            header["top"] + header["bottom"]
        ) / 2

        if (
            x0 < header_x < x1
            and header_y > center_y + 10
        ):
            next_headers.append(header_y)

    if next_headers:
        y1 = min(next_headers) - 5
    else:
        y1 = image.height

    y0 = max(0, int(position["top"]) - 8)

    x0 = max(0, x0 + 2)
    x1 = min(image.width, x1 - 2)
    y1 = min(image.height, int(y1))

    if x1 <= x0 or y1 <= y0:
        raise RuntimeError(
            "Получились неправильные границы вырезки"
        )

    result = image.crop((
        x0,
        y0,
        x1,
        y1,
    ))

    output = io.BytesIO()

    result.save(
        output,
        format="PNG",
    )

    logging.info(
        "Размер вырезки группы %s: %s",
        group,
        result.size,
    )

    return output.getvalue()


# ---------------- ПОЛУЧЕНИЕ РАСПИСАНИЯ ----------------

async def get_group_schedule(group):

    image_data = await get_schedule_image()

    cropped = await asyncio.to_thread(
        extract_group_image,
        image_data,
        group,
    )

    return cropped


# ---------------- КОМАНДЫ БОТА ----------------

@dp.message(Command("start"))
async def start(message: Message):

    await message.answer(
        "Привет! 👋\n"
        "Я бот расписания Политехнического колледжа.\n\n"
        "Выбери свою группу:",
        reply_markup=group_keyboard(),
    )


@dp.message(Command("raspisanie"))
@dp.message(F.text.casefold() == "расписание")
async def schedule(message: Message):

    await message.answer(
        "Выбери свою группу:",
        reply_markup=group_keyboard(),
    )


# ---------------- ОБРАБОТКА КНОПОК ----------------

@dp.callback_query(F.data.startswith("group:"))
async def send_group_schedule(callback: CallbackQuery):

    group = callback.data.split(":", 1)[1]

    await callback.answer()

    status = await callback.message.answer(
        f"⏳ Ищу актуальное расписание группы {group}..."
    )

    try:

        logging.info(
            "Начинаю поиск группы: %s",
            group,
        )

        image_data = await get_group_schedule(group)

        photo = BufferedInputFile(
            image_data,
            filename=f"{group}.png",
        )

        await callback.message.answer_photo(
            photo=photo,
            caption=f"📚 Расписание группы {group}",
        )

        await status.delete()

    except Exception as error:

        logging.exception(
            "Ошибка получения расписания группы %s",
            group,
        )

        await status.edit_text(
            "❌ Не удалось получить расписание.\n\n"
            f"Причина: {str(error)[:700]}"
        )


# ---------------- СЕРВЕР RENDER ----------------

async def health(request):

    return web.Response(
        text="Bot is running!"
    )


async def on_startup(bot: Bot):

    webhook_url = (
        f"https://{HOST}{WEBHOOK_PATH}"
    )

    await bot.set_webhook(webhook_url)

    logging.info(
        "Webhook установлен: %s",
        webhook_url,
    )


async def on_shutdown(bot: Bot):

    await bot.session.close()


# ---------------- ЗАПУСК ----------------

def main():

    if not TOKEN:
        raise RuntimeError(
            "Не задан BOT_TOKEN"
        )

    if not HOST:
        raise RuntimeError(
            "Не найден RENDER_EXTERNAL_HOSTNAME"
        )

    bot = Bot(token=TOKEN)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    app = web.Application()

    app.router.add_get(
        "/",
        health,
    )

    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
    ).register(
        app,
        path=WEBHOOK_PATH,
    )

    setup_application(
        app,
        dp,
        bot=bot,
    )

    web.run_app(
        app,
        host="0.0.0.0",
        port=PORT,
    )


if __name__ == "__main__":
    main()
