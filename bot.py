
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
