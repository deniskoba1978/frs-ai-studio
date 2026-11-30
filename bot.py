import json, logging, os, random, sqlite3, time, urllib.parse, urllib.request

# ВСТАВЬТЕ ВАШ ТОКЕН ОТ @BotFather ВМЕСТО TOKEN_HERE (КАВЫЧКИ ОСТАВЬТЕ!)
BOT_TOKEN = os.getenv("BOT_TOKEN", "9143271469:AAGhfgO2fuWPoz_DuJYLj6-td9XtWa-DsF4")
POLLINATIONS_KEY = os.getenv("POLLINATIONS_KEY", "")
TONCENTER_API_KEY = os.getenv("TONCENTER_API_KEY", "")

FRS_MASTER = "EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR"
RECEIVER = "UQAS3rYRaSgvySOkxJ-kxIsR-EZ_Sc5sm0fLukrHIw0U9QOW"
CREDITS_PER_FRS = 0.036
MIN_DEPOSIT = 30
STONFI_SWAP = "https://ston.fi"
STONFI_POOL = "https://ston.fi"

logging.basicConfig(level=logging.INFO)
API_URL = f"https://telegram.org{9143271469:AAGhfgO2fuWPoz_DuJYLj6-td9XtWa-DsF4}"
states = {}

def init_db():
    c = sqlite3.connect("users.db")
    c.execute("CREATE TABLE IF NOT EXISTS users (uid INTEGER PRIMARY KEY, cr INTEGER, memo TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS txs (h TEXT PRIMARY KEY, uid INTEGER, amt REAL)")
    c.commit()
    c.close()

def get_user(uid):
    c = sqlite3.connect("users.db")
    row = c.execute("SELECT cr, memo FROM users WHERE uid=?", (uid,)).fetchone()
    if row:
        c.close()
        return row[0], row[1]
    memo = f"FRS-{uid}-{random.randint(100, 999)}"
    c.execute("INSERT INTO users VALUES (?, 5, ?)", (uid, memo))
    c.commit()
    c.close()
    return 5, memo

def add_cr(uid, delta):
    c = sqlite3.connect("users.db")
    c.execute("UPDATE users SET cr = cr + ? WHERE uid=?", (delta, uid))
    c.commit()
    c.close()

def tg(method, payload):
    req = urllib.request.Request(f"{API_URL}/{method}", data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=35) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        logging.error(f"TG error ({method}): {e}")
        return None

def send_msg(cid, text, kb=None, md=True):
    p = {"chat_id": cid, "text": text}
    if md: p["parse_mode"] = "Markdown"
    if kb: p["reply_markup"] = kb
    res = tg("sendMessage", p)
    return res["result"]["message_id"] if res and res.get("ok") else None

def send_file(cid, method, field, data, fname, cap):
    b = "----Boundary7MA4YWxkTrZu0gW"
    head = f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{cid}\r\n--{b}\r\nContent-Disposition: form-data; name="caption"\r\n\r\n{cap}\r\n--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{fname}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode("utf-8")
    body = head + data + f"\r\n--{b}--\r\n".encode("utf-8")
    req = urllib.request.Request(f"{API_URL}/{method}", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        logging.error(f"Upload error: {e}")

def menu():
    return {"keyboard": [[{"text": "📝 Сценарий (1 кр.)"}, {"text": "🖼 Кадр (2 кр.)"}], [{"text": "🎬 Видеосцена (5 кр.)"}], [{"text": "💳 Баланс и оплата FRS"}, {"text": "💱 Купить FRS на STON.fi"}]], "resize_keyboard": True}

def check_ton(uid, memo):
    q = urllib.parse.urlencode({"owner_address": RECEIVER, "jetton_master": FRS_MASTER, "direction": "in", "limit": 30})
    headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
    req = urllib.request.Request(f"https://toncenter.com?{q}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return -1, 0.0
    c = sqlite3.connect("users.db")
    added, total = 0, 0.0
    for tx in data.get("jetton_transfers", []):
        h = tx.get("transaction_hash")
        if tx.get("transaction_aborted") or not h or c.execute("SELECT 1 FROM txs WHERE h=?", (h,)).fetchone():
            continue
        comment = str((tx.get("decoded_forward_payload") or {}).get("text", "")).strip()
        if comment == memo:
            amt = int(tx.get("amount", 0)) / (10 ** 9)
            cr = int(amt * CREDITS_PER_FRS)
            if cr > 0:
                c.execute("INSERT INTO txs VALUES (?, ?, ?)", (h, uid, amt))
                c.execute("UPDATE users SET cr = cr + ? WHERE uid=?", (cr, uid))
                added += cr
                total += amt
    c.commit()
    c.close()
    return added, total

def handle(upd):
    if "callback_query" in upd:
        call = upd["callback_query"]
        tg("answerCallbackQuery", {"callback_query_id": call["id"], "text": "Проверяю..."})
        if call.get("data") == "check":
            uid, cid = call["from"]["id"], call["message"]["chat"]["id"]
            _, memo = get_user(uid)
            added, amt = check_ton(uid, memo)
            if added == -1: send_msg(cid, "⚠️ Ошибка связи с TON Center. Попробуйте позже.", md=False)
            elif added > 0: send_msg(cid, f"✅ Оплата получена: **{amt} FRS**!\nНачислено: **+{added} кр.**\nБаланс: **{get_user(uid)[0]} кр.**")
            else: send_msg(cid, f"Платежей от {MIN_DEPOSIT} FRS с вашим комментарием пока нет. Подождите 20 сек.", md=False)
        return

    msg = upd.get("message")
    if not msg or "text" not in msg: return
    uid, cid, txt = msg["from"]["id"], msg["chat"]["id"], msg["text"].strip()

    if txt == "/start":
        states.pop(uid, None)
        cr, _ = get_user(uid)
        send_msg(cid, f"Привет! Я AI-студия для создания мультиков и видео.\nВаш баланс: **{cr} кр.**\nОплата принимается в токенах **FRS**.", kb=menu())
    elif txt == "💳 Баланс и оплата FRS":
        cr, memo = get_user(uid)
        link = f"https://tonkeeper.com{RECEIVER}?jetton={FRS_MASTER}&text={urllib.parse.quote(memo)}"
        kb = {"inline_keyboard": [[{"text": "💎 Оплатить в Tonkeeper (FRS)", "url": link}], [{"text": "🔄 Проверить оплату", "callback_data": "check"}], [{"text": "💱 Купить FRS", "url": STONFI_SWAP}]]}
        send_msg(cid, f"💰 **Баланс:** {cr} кр.\n📊 **Курс:** 1 000 FRS = 36 кр.\n⚠️ **Минимум:** {MIN_DEPOSIT} FRS\n\n1. Отправьте от **{MIN_DEPOSIT} FRS** на:\n`{RECEIVER}`\n2. Комментарий (Memo):\n`{memo}`\n3. Нажмите **«Проверить оплату»**.", kb=kb)
    elif txt == "💱 Купить FRS на STON.fi":
        kb = {"inline_keyboard": [[{"text": "🔄 Обменять GRAM на FRS", "url": STONFI_SWAP}], [{"text": "💧 Пул ликвидности", "url": STONFI_POOL}]]}
        send_msg(cid, f"Купить **FRS** можно на STON.fi:\nКонтракт: `{FRS_MASTER}`", kb=kb)
    elif txt == "📝 Сценарий (1 кр.)":
        if get_user(uid)[0] < 1: return send_msg(cid, "Недостаточно кредитов.", md=False)
        states[uid] = "script"
        send_msg(cid, "Опиши идею сценария:", md=False)
    elif txt == "🖼 Кадр (2 кр.)":
        if get_user(uid)[0] < 2: return send_msg(cid, "Недостаточно кредитов.", md=False)
        states[uid] = "image"
        send_msg(cid, "Опиши картинку (на английском):", md=False)
    elif txt == "🎬 Видеосцена (5 кр.)":
        if get_user(uid)[0] < 5: return send_msg(cid, "Недостаточно кредитов.", md=False)
        states[uid] = "video"
        send_msg(cid, "Опиши видеосцену (на английском):", md=False)
    else:
        st = states.pop(uid, None)
        if not st: return send_msg(cid, "Выберите кнопку в меню:", kb=menu(), md=False)
        if st == "script":
            add_cr(uid, -1)
            wid = send_msg(cid, "⏳ Пишу сценарий...", md=False)
            p = urllib.parse.quote(f"Напиши короткий сценарий из 4 сцен: {txt}. Для каждой сцены дай промпт на английском.")
            try:
                res = urllib.request.urlopen(f"https://pollinations.ai{p}", timeout=60).read().decode("utf-8")[:4000]
                tg("editMessageText", {"chat_id": cid, "message_id": wid, "text": res})
            except Exception:
                add_cr(uid, 1)
                tg("editMessageText", {"chat_id": cid, "message_id": wid, "text": "Ошибка. Кредит возвращен."})
        elif st == "image":
            add_cr(uid, -2)
            wid = send_msg(cid, "🎨 Рисую кадр...", md=False)
            try:
                img = urllib.request.urlopen(f"https://pollinations.ai{urllib.parse.quote(txt)}?width=1280&height=720&nologo=true", timeout=60).read()
                send_file(cid, "sendPhoto", "photo", img, "frame.jpg", f"Кадр: {txt}")
                tg("deleteMessage", {"chat_id": cid, "message_id": wid})
            except Exception:
                add_cr(uid, 2)
                tg("editMessageText", {"chat_id": cid, "message_id": wid, "text": "Ошибка. Кредиты возвращены."})
        elif st == "video":
            add_cr(uid, -5)
            wid = send_msg(cid, "🎬 Генерирую видео (1-2 мин)...", md=False)
            kp = f"?key={POLLINATIONS_KEY}" if POLLINATIONS_KEY else ""
            try:
                vid = urllib.request.urlopen(f"https://pollinations.ai{urllib.parse.quote(txt)}{kp}", timeout=180).read()
                send_file(cid, "sendVideo", "video", vid, "scene.mp4", f"Сцена: {txt}")
                tg("deleteMessage", {"chat_id": cid, "message_id": wid})
            except Exception:
                add_cr(uid, 5)
                tg("editMessageText", {"chat_id": cid, "message_id": wid, "text": "Сервер видео перегружен. Кредиты возвращены."})

if __name__ == "__main__":
    if "TOKEN_HERE" in BOT_TOKEN:
        logging.error("ОШИБКА: Вы не вставили токен бота от @BotFather!")
    init_db()
    logging.info("FRS AI Studio Bot started!")
    off = 0
    while True:
        res = tg("getUpdates", {"offset": off, "timeout": 25})
        if res and res.get("ok"):
            for u in res.get("result", []):
                off = u["update_id"] + 1
                handle(u)
        else:
