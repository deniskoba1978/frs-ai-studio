import asyncio
import logging
import os
import random
import sqlite3
import urllib.parse
import aiohttp
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

# === НАСТРОЙКИ БОТА И ТОКЕНА FRS ===
BOT_TOKEN = os.getenv("BOT_TOKEN", "9143271469:AAGhfgO2fuWPoz_DuJYLj6-td9XtWa-DsF4")
POLLINATIONS_KEY = os.getenv("POLLINATIONS_KEY", "")

# Бесплатный ключ из @toncenter (увеличивает лимит запросов к блокчейну)
TONCENTER_API_KEY = os.getenv("TONCENTER_API_KEY", "")

# Мастер-контракт вашего токена FRS и ваш кошелек Tonkeeper
FRS_MASTER_ADDRESS = "EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR"
RECEIVER_WALLET = "UQAS3rYRaSgvySOkxJ-kxIsR-EZ_Sc5sm0fLukrHIw0U9QOW"

# Параметры токена и цены (настроено под курс 1 GRAM ≈ 2773.831 FRS)
FRS_DECIMALS = 9          # Стандарт для жетонов в сети TON (10^9)
CREDITS_PER_FRS = 0.036   # 1 000 FRS = 36 кредитов (1 GRAM ≈ 100 кредитов)
MIN_FRS_DEPOSIT = 30      # Минимальный платеж для начисления хотя бы 1 кредита
COST_SCRIPT = 1           # Цена сценария в кредитах (~28 FRS)
COST_IMAGE = 2            # Цена картинки в кредитах (~56 FRS)
COST_VIDEO = 5            # Цена видеосцены в кредитах (~139 FRS)
START_BONUS = 5           # Бесплатные кредиты при первом запуске

# Ваши точные ссылки на STON.fi
STONFI_SWAP_URL = "https://ston.fi"
STONFI_POOL_URL = "https://ston.fi"

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


# === РАБОТА С БАЗОЙ ДАННЫХ SQLITE ===
def init_db():
    conn = sqlite3.connect("users.db")
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            credits INTEGER DEFAULT 0,
            memo_code TEXT UNIQUE
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS used_txs (
            tx_hash TEXT PRIMARY KEY,
            user_id INTEGER,
            amount_frs REAL
        )
        """
    )
    conn.commit()
    conn.close()


def get_or_create_user(user_id: int) -> tuple[int, str]:
    conn = sqlite3.connect("users.db")
    cur = conn.cursor()
    cur.execute("SELECT credits, memo_code FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    if row:
        conn.close()
        return row[0], row[1]

    memo = f"FRS-{user_id}-{random.randint(100, 999)}"
    cur.execute(
        "INSERT INTO users (user_id, credits, memo_code) VALUES (?, ?, ?)",
        (user_id, START_BONUS, memo),
    )
    conn.commit()
    conn.close()
    return START_BONUS, memo


def change_credits(user_id: int, delta: int):
    conn = sqlite3.connect("users.db")
    cur = conn.cursor()
    cur.execute("UPDATE users SET credits = credits + ? WHERE user_id = ?", (delta, user_id))
    conn.commit()
    conn.close()


def is_tx_used(tx_hash: str) -> bool:
    conn = sqlite3.connect("users.db")
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM used_txs WHERE tx_hash = ?", (tx_hash,))
    exists = cur.fetchone() is not None
    conn.close()
    return exists


def save_used_tx(tx_hash: str, user_id: int, amount_frs: float):
    conn = sqlite3.connect("users.db")
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO used_txs (tx_hash, user_id, amount_frs) VALUES (?, ?, ?)",
        (tx_hash, user_id, amount_frs),
    )
    conn.commit()
    conn.close()


# === ПРОВЕРКА ОПЛАТЫ В СЕТИ TON ЧЕРЕЗ TON CENTER API V3 ===
async def check_frs_payments(user_id: int, memo_code: str) -> tuple[int, float]:
    url = "https://toncenter.com"
    params = {
        "owner_address": RECEIVER_WALLET,
        "jetton_master": FRS_MASTER_ADDRESS,
        "direction": "in",
        "limit": 30,
    }
    headers = {}
    if TONCENTER_API_KEY:
        headers["X-API-Key"] = TONCENTER_API_KEY

    added_credits = 0
    total_frs = 0.0

    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params, headers=headers) as resp:
            if resp.status != 200:
                return -1, 0.0
            data = await resp.json()

    transfers = data.get("jetton_transfers", [])
    for tx in transfers:
        if tx.get("transaction_aborted"):
            continue
        tx_hash = tx.get("transaction_hash")
        if not tx_hash or is_tx_used(tx_hash):
            continue

        decoded_payload = tx.get("decoded_forward_payload") or {}
        comment = str(decoded_payload.get("text", "")).strip()

        if comment == memo_code:
            raw_amount = int(tx.get("amount", 0))
            amount_frs = raw_amount / (10**FRS_DECIMALS)
            credits_to_add = int(amount_frs * CREDITS_PER_FRS)
            if credits_to_add > 0:
                save_used_tx(tx_hash, user_id, amount_frs)
                change_credits(user_id, credits_to_add)
                added_credits += credits_to_add
                total_frs += amount_frs

    return added_credits, total_frs


# === ИНТЕРФЕЙС И СОСТОЯНИЯ ===
class GenState(StatesGroup):
    waiting_script = State()
    waiting_image = State()
    waiting_video = State()


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📝 Сценарий (1 кр.)"), KeyboardButton(text="🖼 Кадр (2 кр.)")],
            [KeyboardButton(text="🎬 Видеосцена (5 кр.)")],
            [KeyboardButton(text="💳 Баланс и оплата FRS"), KeyboardButton(text="💱 Купить FRS на STON.fi")],
        ],
        resize_keyboard=True,
    )


@dp.message(CommandStart())
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    credits, _ = get_or_create_user(message.from_user.id)
    await message.answer(
        f"Привет! Я AI-студия для создания мультиков, клипов и фильмов.\n"
        f"Ваш баланс: **{credits} кр.** (начислен стартовый бонус).\n\n"
        f"Оплата генераций принимается в токенах **FRS** через Tonkeeper.",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )


@dp.message(F.text == "💳 Баланс и оплата FRS")
async def show_billing(message: types.Message):
    credits, memo = get_or_create_user(message.from_user.id)

    tonkeeper_link = (
        f"https://tonkeeper.com{RECEIVER_WALLET}"
        f"?jetton={FRS_MASTER_ADDRESS}&text={urllib.parse.quote(memo)}"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💎 Оплатить в Tonkeeper (FRS)", url=tonkeeper_link)],
            [InlineKeyboardButton(text="🔄 Проверить оплату", callback_data="check_payment")],
            [InlineKeyboardButton(text="💱 Купить FRS (GRAM/FRS)", url=STONFI_SWAP_URL)],
        ]
    )

    credits_per_1000 = int(1000 * CREDITS_PER_FRS)
    await message.answer(
        f"💰 **Ваш баланс:** {credits} кредитов\n"
        f"📊 **Курс:** 1 000 FRS = {credits_per_1000} кредитов (от ~28 FRS за генерацию)\n"
        f"⚠️ **Минимальная сумма пополнения:** {MIN_FRS_DEPOSIT} FRS (платежи меньше {MIN_FRS_DEPOSIT} FRS не начисляются из-за округления).\n\n"
        f"**Инструкция для пополнения вручную:**\n"
        f"1. Отправьте от **{MIN_FRS_DEPOSIT} FRS** на адрес:\n`{RECEIVER_WALLET}`\n"
        f"2. Обязательно укажите комментарий (Memo):\n`{memo}`\n"
        f"3. Нажмите кнопку **«Проверить оплату»** ниже.",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@dp.callback_query(F.data == "check_payment")
async def process_check_payment(callback: types.CallbackQuery):
    await callback.answer("Проверяю транзакции в сети TON...")
    credits, memo = get_or_create_user(callback.from_user.id)
    added, amount_frs = await check_frs_payments(callback.from_user.id, memo)

    if added == -1:
        await callback.message.answer("⚠️ Ошибка связи с TON Center API. Попробуйте через 10 секунд.")
    elif added > 0:
        new_balance, _ = get_or_create_user(callback.from_user.id)
        await callback.message.answer(
            f"✅ Оплата получена: **{amount_frs} FRS**!\n"
            f"Начислено: **+{added} кр.**\n"
            f"Текущий баланс: **{new_balance} кр.**",
            parse_mode="Markdown",
        )
    else:
        await callback.message.answer(
            f"Новых платежей от {MIN_FRS_DEPOSIT} FRS с вашим комментарием пока не найдено. "
            "Подождите 15–30 секунд после отправки в Tonkeeper и нажмите проверку снова."
        )


@dp.message(F.text == "💱 Купить FRS на STON.fi")
async def buy_frs_info(message: types.Message):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обменять GRAM на FRS", url=STONFI_SWAP_URL)],
            [InlineKeyboardButton(text="💧 Добавить ликвидность в пул", url=STONFI_POOL_URL)],
        ]
    )
    await message.answer(
        "Приобрести токены **FRS** можно на децентрализованной бирже **STON.fi** в паре `GRAM / FRS`.\n"
        f"Контракт токена:\n`{FRS_MASTER_ADDRESS}`",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@dp.message(F.text == "📝 Сценарий (1 кр.)")
async def ask_script(message: types.Message, state: FSMContext):
    credits, _ = get_or_create_user(message.from_user.id)
    if credits < COST_SCRIPT:
        await message.answer("Недостаточно кредитов. Пополните баланс токенами FRS в меню.")
        return
    await state.set_state(GenState.waiting_script)
    await message.answer("Опиши идею мультика, клипа или фильма:")


@dp.message(F.text == "🖼 Кадр (2 кр.)")
