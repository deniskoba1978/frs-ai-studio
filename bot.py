import json
import logging
import os
import random
import sqlite3
import time
import urllib.parse
import urllib.request

# === НАСТРОЙКИ БОТА И ТОКЕНА FRS ===
BOT_TOKEN = os.getenv("BOT_TOKEN", "9143271469:AAGhfgO2fuWPoz_DuJYLj6-td9XtWa-DsF4")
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

STONFI_SWAP_URL = "https://ston.fi" + "swap?ft=GRAM&tt=EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR&chartVisible=true&chartInterval=1w"
STONFI_POOL_URL = "https://ston.fi" + "liquidity/provide?type=Balanced&ft=GRAM&tt=EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR&pool=EQC379TYFRAG7yg2XPh1aVVyNBfzVm6VsKt3Gm0U6btS_0Ek"

logging.basicConfig(level=logging.INFO)
TG_HOST = "https://api.telegram.org"
API_URL = f"{TG_HOST}/bot{BOT_TOKEN}"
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
        return row, row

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


# === ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ TELEGRAM API ===
def tg_request(method: str, payload: dict):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(f"{API_URL}/{method}", data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=35) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        logging.error(f"TG API error ({method}): {e}")
        return None


def send_message(chat_id: int, text: str, reply_markup: dict = None, parse_mode: str = "Markdown"):
    payload = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
    res = tg_request("sendMessage", payload)
    return res["result"]["message_id"] if res and res.get("ok") else None


def edit_message(chat_id: int, message_id: int, text: str):
    tg_request("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text})


def delete_message(chat_id: int, message_id: int):
    tg_request("deleteMessage", {"chat_id": chat_id, "message_id": message_id})


def send_media(chat_id: int, method: str, field_name: str, file_bytes: bytes, filename: str, caption: str):
    boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="caption"\r\n\r\n{caption}\r\n'
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf-8")
    body = head + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(f"{API_URL}/{method}", data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        logging.error(f"Media upload error: {e}")
        return None


def main_menu() -> dict:
    return {
        "keyboard": [
            [{"text": "📝 Сценарий (1 кр.)"}, {"text": "🖼 Кадр (2 кр.)"}],
            [{"text": "🎬 Видеосцена (5 кр.)"}],
            [{"text": "💳 Баланс и оплата FRS"}, {"text": "💱 Купить FRS на STON.fi"}],
        ],
        "resize_keyboard": True,
    }


# === ПРОВЕРКА ОПЛАТЫ FRS В СЕТИ TON ===
def check_frs_payments(user_id: int, memo_code: str):
    params = urllib.parse.urlencode({"owner_address": RECEIVER_WALLET, "jetton_master": FRS_MASTER_ADDRESS, "direction": "in", "limit": 30})
    ton_api = "https://toncenter.com" + "/api/v3/jetton/transfers"
    url = f"{ton_api}?{params}"
    headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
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
            amount_frs = raw_amount / (10 ** FRS_DECIMALS)
            credits_to_add = int(amount_frs * CREDITS_PER_FRS)
            if credits_to_add > 0:
                save_used_tx(tx_hash, user_id, amount_frs)
                change_credits(user_id, credits_to_add)
                added_credits += credits_to_add
                total_frs += amount_frs

    return added_credits, total_frs


# === ОБРАБОТКА СООБЩЕНИЙ И КНОПОК ===
def handle_update(update: dict):
    if "callback_query" in update:
        call = update["callback_query"]
        tg_request("answerCallbackQuery", {"callback_query_id": call["id"], "text": "Проверяю транзакции..."})
        if call.get("data") == "check_payment":
            user_id = call["from"]["id"]
            chat_id = call["message"]["chat"]["id"]
            _, memo = get_or_create_user(user_id)
            added, amount_frs = check_frs_payments(user_id, memo)
            if added == -1:
                send_message(chat_id, "⚠️ Ошибка связи с TON Center API. Попробуйте через 10 секунд.", parse_mode="")
            elif added > 0:
                new_balance, _ = get_or_create_user(user_id)
                send_message(chat_id, f"✅ Оплата получена: **{amount_frs} FRS**!\nНачислено: **+{added} кр.**\nТекущий баланс: **{new_balance} кр.**")
            else:
                send_message(chat_id, f"Новых платежей от {MIN_FRS_DEPOSIT} FRS с вашим комментарием пока не найдено. Подождите 15–30 секунд и проверьте снова.", parse_mode="")
        return

    msg = update.get("message")
    if not msg or "text" not in msg:
        return

    user_id = msg["from"]["id"]
    chat_id = msg["chat"]["id"]
    text = msg["text"].strip()

    if text == "/start":
        user_states.pop(user_id, None)
        credits, _ = get_or_create_user(user_id)
        send_message(
            chat_id,
            f"Привет! Я AI-студия для создания мультиков, клипов и фильмов.\n"
            f"Ваш баланс: **{credits} кр.** (начислен стартовый бонус).\n\n"
            f"Оплата генераций принимается в токенах **FRS** через Tonkeeper.",
            reply_markup=main_menu(),
        )
        return

    if text == "💳 Баланс и оплата FRS":
        credits, memo = get_or_create_user(user_id)
        tk_base = "https://tonkeeper.com" + f"/transfer/{RECEIVER_WALLET}"
        tonkeeper_link = f"{tk_base}?jetton={FRS_MASTER_ADDRESS}&text={urllib.parse.quote(memo)}"
        kb = {
            "inline_keyboard": [
                [{"text": "💎 Оплатить в Tonkeeper (FRS)", "url": tonkeeper_link}],
                [{"text": "🔄 Проверить оплату", "callback_data": "check_payment"}],
                [{"text": "💱 Купить FRS (GRAM/FRS)", "url": STONFI_SWAP_URL}],
            ]
        }
        credits_per_1000 = int(1000 * CREDITS_PER_FRS)
        send_message(
            chat_id,
            f"💰 **Ваш баланс:** {credits} кредитов\n"
            f"📊 **Курс:** 1 000 FRS = {credits_per_1000} кредитов (от ~28 FRS за генерацию)\n"
            f"⚠️ **Минимальная сумма пополнения:** {MIN_FRS_DEPOSIT} FRS\n\n"
            f"**Инструкция для пополнения:**\n"
            f"1. Отправьте от **{MIN_FRS_DEPOSIT} FRS** на адрес:\n`{RECEIVER_WALLET}`\n"
            f"2. Укажите комментарий (Memo):\n`{memo}`\n"
            f"3. Нажмите **«Проверить оплату»** ниже.",
            reply_markup=kb,
        )
        return

    if text == "💱 Купить FRS на STON.fi":
        kb = {
            "inline_keyboard": [
