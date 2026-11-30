import logging
import os
import random
import sqlite3
import urllib.parse
import requests
import telebot
from telebot import types

# === НАСТРОЙКИ БОТА И ТОКЕНА FRS ===
BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬТЕ_СЮДА_НОВЫЙ_ТОКЕН_ОТ_BOTFATHER")
POLLINATIONS_KEY = os.getenv("POLLINATIONS_KEY", "")
TONCENTER_API_KEY = os.getenv("TONCENTER_API_KEY", "")

# Контракт токена FRS и кошелек Tonkeeper
FRS_MASTER_ADDRESS = "EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR"
RECEIVER_WALLET = "UQAS3rYRaSgvySOkxJ-kxIsR-EZ_Sc5sm0fLukrHIw0U9QOW"

# Курс и цены (1 GRAM ≈ 2773.831 FRS)
FRS_DECIMALS = 9
CREDITS_PER_FRS = 0.036
MIN_FRS_DEPOSIT = 30
COST_SCRIPT = 1
COST_IMAGE = 2
COST_VIDEO = 5
START_BONUS = 5

STONFI_SWAP_URL = "https://ston.fi"
STONFI_POOL_URL = "https://ston.fi"

logging.basicConfig(level=logging.INFO)
bot = telebot.TeleBot(BOT_TOKEN)
user_states = {}


# === БАЗА ДАННЫХ SQLITE ===
def init_db():
    conn = sqlite3.connect("users.db")
    cur = conn.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, credits INTEGER DEFAULT 0, memo_code TEXT UNIQUE)")
    cur.execute("CREATE TABLE IF NOT EXISTS used_txs (tx_hash TEXT PRIMARY KEY, user_id INTEGER, amount_frs REAL)")
    conn.commit()
    conn.close()


def get_or_create_user(user_id: int):
    conn = sqlite3.connect("users.db")
    cur = conn.cursor()
    cur.execute("SELECT credits, memo_code FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    if row:
        conn.close()
        return row[0], row[1]

    memo = f"FRS-{user_id}-{random.randint(100, 999)}"
    cur.execute("INSERT INTO users (user_id, credits, memo_code) VALUES (?, ?, ?)", (user_id, START_BONUS, memo))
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
    cur.execute("INSERT INTO used_txs (tx_hash, user_id, amount_frs) VALUES (?, ?, ?)", (tx_hash, user_id, amount_frs))
    conn.commit()
    conn.close()


# === ПРОВЕРКА ПЛАТЕЖЕЙ FRS В СЕТИ TON ===
def check_frs_payments(user_id: int, memo_code: str):
    url = "https://toncenter.com"
    params = {"owner_address": RECEIVER_WALLET, "jetton_master": FRS_MASTER_ADDRESS, "direction": "in", "limit": 30}
    headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}

    try:
        resp = requests.get(url, params=params, headers=headers, timeout=15)
        if resp.status_code != 200:
            return -1, 0.0
        data = resp.json()
    except Exception:
        return -1, 0.0

    added_credits = 0
    total_frs = 0.0
    for tx in data.get("jetton_transfers", []):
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


# === МЕНЮ И ОБРАБОТЧИКИ ===
def main_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.row("📝 Сценарий (1 кр.)", "🖼 Кадр (2 кр.)")
    markup.row("🎬 Видеосцена (5 кр.)")
    markup.row("💳 Баланс и оплата FRS", "💱 Купить FRS на STON.fi")
    return markup


@bot.message_handler(commands=["start"])
def cmd_start(message):
    user_states.pop(message.from_user.id, None)
    credits, _ = get_or_create_user(message.from_user.id)
    bot.send_message(
        message.chat.id,
        f"Привет! Я AI-студия для создания мультиков, клипов и фильмов.\n"
        f"Ваш баланс: **{credits} кр.** (начислен стартовый бонус).\n\n"
        f"Оплата генераций принимается в токенах **FRS** через Tonkeeper.",
        parse_mode="Markdown",
        reply_markup=main_menu(),
    )


@bot.message_handler(func=lambda m: m.text == "💳 Баланс и оплата FRS")
def show_billing(message):
    credits, memo = get_or_create_user(message.from_user.id)
    tonkeeper_link = f"https://tonkeeper.com{RECEIVER_WALLET}?jetton={FRS_MASTER_ADDRESS}&text={urllib.parse.quote(memo)}"

    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("💎 Оплатить в Tonkeeper (FRS)", url=tonkeeper_link))
    kb.add(types.InlineKeyboardButton("🔄 Проверить оплату", callback_data="check_payment"))
    kb.add(types.InlineKeyboardButton("💱 Купить FRS (GRAM/FRS)", url=STONFI_SWAP_URL))

    credits_per_1000 = int(1000 * CREDITS_PER_FRS)
    bot.send_message(
        message.chat.id,
        f"💰 **Ваш баланс:** {credits} кредитов\n"
        f"📊 **Курс:** 1 000 FRS = {credits_per_1000} кредитов (от ~28 FRS за генерацию)\n"
        f"⚠️ **Минимальная сумма пополнения:** {MIN_FRS_DEPOSIT} FRS\n\n"
        f"**Инструкция для пополнения:**\n"
        f"1. Отправьте от **{MIN_FRS_DEPOSIT} FRS** на адрес:\n`{RECEIVER_WALLET}`\n"
        f"2. Укажите комментарий (Memo):\n`{memo}`\n"
        f"3. Нажмите **«Проверить оплату»** ниже.",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.callback_query_handler(func=lambda call: call.data == "check_payment")
def process_check_payment(call):
    bot.answer_callback_query(call.id, "Проверяю транзакции в сети TON...")
    credits, memo = get_or_create_user(call.from_user.id)
    added, amount_frs = check_frs_payments(call.from_user.id, memo)

    if added == -1:
        bot.send_message(call.message.chat.id, "⚠️ Ошибка связи с TON Center API. Попробуйте через 10 секунд.")
    elif added > 0:
        new_balance, _ = get_or_create_user(call.from_user.id)
        bot.send_message(
            call.message.chat.id,
            f"✅ Оплата получена: **{amount_frs} FRS**!\nНачислено: **+{added} кр.**\nТекущий баланс: **{new_balance} кр.**",
            parse_mode="Markdown",
        )
    else:
        bot.send_message(
            call.message.chat.id,
            f"Новых платежей от {MIN_FRS_DEPOSIT} FRS с вашим комментарием пока не найдено. Подождите 15–30 секунд и проверьте снова.",
        )


@bot.message_handler(func=lambda m: m.text == "💱 Купить FRS на STON.fi")
def buy_frs_info(message):
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("🔄 Обменять GRAM на FRS", url=STONFI_SWAP_URL))
    kb.add(types.InlineKeyboardButton("💧 Добавить ликвидность в пул", url=STONFI_POOL_URL))
    bot.send_message(
        message.chat.id,
        f"Приобрести токены **FRS** можно на бирже **STON.fi** в паре `GRAM / FRS`.\nКонтракт токена:\n`{FRS_MASTER_ADDRESS}`",
        parse_mode="Markdown",
        reply_markup=kb,
    )


@bot.message_handler(func=lambda m: m.text == "📝 Сценарий (1 кр.)")
def ask_script(message):
    credits, _ = get_or_create_user(message.from_user.id)
    if credits < COST_SCRIPT:
        bot.send_message(message.chat.id, "Недостаточно кредитов. Пополните баланс токенами FRS.")
        return
    user_states[message.from_user.id] = "script"
    bot.send_message(message.chat.id, "Опиши идею мультика, клипа или фильма:")


@bot.message_handler(func=lambda m: m.text == "🖼 Кадр (2 кр.)")
def ask_image(message):
    credits, _ = get_or_create_user(message.from_user.id)
    if credits < COST_IMAGE:
        bot.send_message(message.chat.id, "Недостаточно кредитов. Пополните баланс токенами FRS.")
        return
    user_states[message.from_user.id] = "image"
    bot.send_message(message.chat.id, "Опиши сцену для картинки (на английском, например: cyberpunk city, anime style):")


@bot.message_handler(func=lambda m: m.text == "🎬 Видеосцена (5 кр.)")
def ask_video(message):
    credits, _ = get_or_create_user(message.from_user.id)
    if credits < COST_VIDEO:
        bot.send_message(message.chat.id, "Недостаточно кредитов. Пополните баланс токенами FRS.")
        return
    user_states[message.from_user.id] = "video"
    bot.send_message(message.chat.id, "Опиши короткую видеосцену (на английском, например: cartoon astronaut raccoon dancing):")


@bot.message_handler(func=lambda m: True)
def handle_generation(message):
    state = user_states.pop(message.from_user.id, None)
    if not state:
        bot.send_message(message.chat.id, "Выберите действие в меню ниже:", reply_markup=main_menu())
        return

    if state == "script":
        change_credits(message.from_user.id, -COST_SCRIPT)
        wait_msg = bot.send_message(message.chat.id, "⏳ Пишу сценарий...")
        prompt = urllib.parse.quote(f"Напиши короткий сценарий из 4 сцен для видео на тему: {message.text}. Для каждой сцены дай описание и промпт на английском.")
        try:
            resp = requests.get(f"https://pollinations.ai{prompt}", timeout=60)
            if resp.status_code == 200:
