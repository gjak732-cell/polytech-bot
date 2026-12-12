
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
