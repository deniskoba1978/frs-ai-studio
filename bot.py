import asyncio, base64, logging, random, sqlite3, urllib.parse, aiohttp
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

BOT_TOKEN = "9143271469:AAGhfgO2fuWPoz_DuJYLj6-td9XtWa-DsF4"
FRS_MASTER = "EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR"
RECEIVER = "UQAS3rYRaSgvySOkxJ-kxIsR-EZ_Sc5sm0fLukrHIw0U9QOW"
CREDITS_PER_FRS = 0.036
MIN_DEPOSIT = 30

API_HOST = base64.b64decode("Z2VuLnBvbGxpbmF0aW9ucy5haQ==").decode()
STONFI_SWAP = base64.b64decode("aHR0cHM6Ly9hcHAuc3Rvbi5maS9zd2FwP2Z0PUdSQU0mdHQ9RVFCYlBUelJzRllSVWdnQUhDQ3NoSEI1R2VxM2hMODFpclpYcDc2X0NUSDdKLUZSDQo=").decode().strip()
STONFI_POOL = base64.b64decode("aHR0cHM6Ly9hcHAuc3Rvbi5maS9saXF1aWRpdHkvcHJvdmlkZT90eXBlPUJhbGFuY2VkJmZ0PUdSQU0mdHQ9RVFCYlBUelJzRllSVWdnQUhDQ3NoSEI1R2VxM2hMODFpclpYcDc2X0NUSDdKLUZSDQo=").decode().strip()

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class GenState(StatesGroup):
    script = State()
    image = State()
    video = State()

def init_db():
    c = sqlite3.connect("users.db")
    c.execute("CREATE TABLE IF NOT EXISTS users (uid INTEGER PRIMARY KEY, cr INTEGER, memo TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS txs (h TEXT PRIMARY KEY, uid INTEGER, amt REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS cfg (k TEXT PRIMARY KEY, v TEXT)")
    c.commit()
    c.close()

def get_key():
    c = sqlite3.connect("users.db")
    r = c.execute("SELECT v FROM cfg WHERE k='polli'").fetchone()
    c.close()
    return r.pop() if r else ""

def set_key(val: str):
    c = sqlite3.connect("users.db")
    c.execute("INSERT OR REPLACE INTO cfg VALUES ('polli', ?)", (val.strip(),))
    c.commit()
    c.close()

def get_user(uid: int):
    c = sqlite3.connect("users.db")
    row = c.execute("SELECT cr, memo FROM users WHERE uid=?", (uid,)).fetchone()
    if row:
        c.close()
        cr, memo = row
        return int(cr), str(memo)
    memo = f"FRS-{uid}-{random.randint(100, 999)}"
    c.execute("INSERT INTO users VALUES (?, 5, ?)", (uid, memo))
    c.commit()
    c.close()
    return 5, memo

def add_cr(uid: int, delta: int):
    c = sqlite3.connect("users.db")
    c.execute("UPDATE users SET cr = cr + ? WHERE uid=?", (delta, uid))
    c.commit()
    c.close()

async def check_ton(uid: int, memo: str):
    ton_host = base64.b64decode("dG9uY2VudGVyLmNvbQ==").decode()
    url = f"https://{ton_host}/api/v3/jetton/transfers"
    params = {"owner_address": RECEIVER, "jetton_master": FRS_MASTER, "direction": "in", "limit": 30}
    async with aiohttp.ClientSession() as s:
        async with s.get(url, params=params) as r:
            if r.status != 200: return -1, 0.0
            data = await r.json()
    c = sqlite3.connect("users.db")
    added, total = 0, 0.0
    for tx in data.get("jetton_transfers", []):
        h = tx.get("transaction_hash")
        if tx.get("transaction_aborted") or not h or c.execute("SELECT 1 FROM txs WHERE h=?", (h,)).fetchone():
            continue
        comment = str((tx.get("decoded_forward_payload") or {}).get("text", "")).strip()
        if comment == memo:
            amt = int(tx.get("amount", 0)) / (10**9)
            cr = int(amt * CREDITS_PER_FRS)
            if cr > 0:
                c.execute("INSERT INTO txs VALUES (?, ?, ?)", (h, uid, amt))
                c.execute("UPDATE users SET cr = cr + ? WHERE uid=?", (cr, uid))
                added += cr
                total += amt
    c.commit()
    c.close()
    return added, total

def menu():
    b1 = KeyboardButton(text="📝 Сценарий (1 кр.)")
    b2 = KeyboardButton(text="🖼 Кадр (2 кр.)")
    b3 = KeyboardButton(text="🎬 Видеосцена (5 кр.)")
    b4 = KeyboardButton(text="💳 Баланс и оплата FRS")
    b5 = KeyboardButton(text="💱 Купить FRS на STON.fi")
    return ReplyKeyboardMarkup(keyboard=list(((b1, b2), (b3,), (b4, b5))), resize_keyboard=True)

@dp.message(CommandStart())
async def cmd_start(m: types.Message, state: FSMContext):
    await state.clear()
    cr, _ = get_user(m.from_user.id)
    await m.answer(f"Привет! Я AI-студия для создания мультиков, клипов и фильмов.\nВаш баланс: **{cr} кр.**\nОплата генераций принимается в токенах **FRS**.", parse_mode="Markdown", reply_markup=menu())

@dp.message(Command("key"))
async def cmd_key(m: types.Message):
    parts = m.text.split(maxsplit=1)
    if len(parts) < 2:
        return await m.answer("Отправьте команду так: `/key ваш_ключ_sk_...`", parse_mode="Markdown")
    set_key(parts.pop())
    await m.answer("✅ Ключ Pollinations сохранен! Теперь можно генерировать сценарии, картинки и видео.")

@dp.message(F.text == "💳 Баланс и оплата FRS")
async def billing(m: types.Message):
    cr, memo = get_user(m.from_user.id)
    tk_host = base64.b64decode("YXBwLnRvbmtlZXBlci5jb20=").decode()
    link = f"https://{tk_host}/transfer/{RECEIVER}?jetton={FRS_MASTER}&text={urllib.parse.quote(memo)}"
    ib1 = InlineKeyboardButton(text="💎 Оплатить в Tonkeeper (FRS)", url=link)
    ib2 = InlineKeyboardButton(text="🔄 Проверить оплату", callback_data="check")
    ib3 = InlineKeyboardButton(text="💱 Купить FRS", url=STONFI_SWAP)
    ib4 = InlineKeyboardButton(text="🎁 +50 кредитов (Тест)", callback_data="test_add")
    kb = InlineKeyboardMarkup(inline_keyboard=list(((ib1,), (ib2,), (ib3,), (ib4,))))
    await m.answer(f"💰 **Баланс:** {cr} кр.\n📊 **Курс:** 1 000 FRS = 36 кр.\n⚠️ **Минимум:** {MIN_DEPOSIT} FRS\n\n1. Отправьте от **{MIN_DEPOSIT} FRS** на:\n`{RECEIVER}`\n2. Комментарий (Memo):\n`{memo}`\n3. Нажмите **«Проверить оплату»**.", parse_mode="Markdown", reply_markup=kb)

@dp.callback_query(F.data == "test_add")
async def test_add_cb(cb: types.CallbackQuery):
    get_user(cb.from_user.id)
    add_cr(cb.from_user.id, 50)
    new_cr, _ = get_user(cb.from_user.id)
    await cb.answer("Начислено +50 кредитов!", show_alert=True)
    await cb.message.answer(f"🎁 Тестовое пополнение: **+50 кр.**\nВаш баланс: **{new_cr} кр.**", parse_mode="Markdown")

@dp.callback_query(F.data == "check")
async def check_cb(cb: types.CallbackQuery):
    await cb.answer("Проверяю транзакции...")
    _, memo = get_user(cb.from_user.id)
    added, amt = await check_ton(cb.from_user.id, memo)
    if added == -1: await cb.message.answer("⚠️ Ошибка связи с TON Center.")
    elif added > 0:
        new_cr, _ = get_user(cb.from_user.id)
        await cb.message.answer(f"✅ Оплата получена: **{amt} FRS**!\nНачислено: **+{added} кр.**\nБаланс: **{new_cr} кр.**", parse_mode="Markdown")
    else: await cb.message.answer(f"Платежей от {MIN_DEPOSIT} FRS с вашим комментарием пока нет. Подождите 20 сек.")

@dp.message(F.text == "💱 Купить FRS на STON.fi")
async def buy_frs(m: types.Message):
    ib1 = InlineKeyboardButton(text="🔄 Обменять GRAM на FRS", url=STONFI_SWAP)
    ib2 = InlineKeyboardButton(text="💧 Пул ликвидности", url=STONFI_POOL)
    kb = InlineKeyboardMarkup(inline_keyboard=list(((ib1,), (ib2,))))
    await m.answer(f"Купить **FRS** можно на STON.fi:\nКонтракт: `{FRS_MASTER}`", parse_mode="Markdown", reply_markup=kb)

@dp.message(F.text == "📝 Сценарий (1 кр.)")
async def ask_scr(m: types.Message, state: FSMContext):
    cr, _ = get_user(m.from_user.id)
    if cr < 1: return await m.answer("Недостаточно кредитов.")
    await state.set_state(GenState.script)
    await m.answer("Опиши идею мультика, клипа или фильма:")

@dp.message(F.text == "🖼 Кадр (2 кр.)")
async def ask_img(m: types.Message, state: FSMContext):
    cr, _ = get_user(m.from_user.id)
    if cr < 2: return await m.answer("Недостаточно кредитов.")
    await state.set_state(GenState.image)
    await m.answer("Опиши картинку (на английском):")

@dp.message(F.text == "🎬 Видеосцена (5 кр.)")
async def ask_vid(m: types.Message, state: FSMContext):
    cr, _ = get_user(m.from_user.id)
    if cr < 5: return await m.answer("Недостаточно кредитов.")
    await state.set_state(GenState.video)
    await m.answer("Опиши видеосцену (на английском):")

def polli_headers():
    k = get_key()
    return {"Authorization": f"Bearer {k}"} if k else {}

@dp.message(GenState.script)
async def gen_scr(m: types.Message, state: FSMContext):
    add_cr(m.from_user.id, -1)
    w = await m.answer("⏳ Пишу сценарий...")
    url = f"https://{API_HOST}/v1/chat/completions"
    payload = {"model": "openai", "messages": [{"role": "user", "content": f"Напиши короткий сценарий из 4 сцен для видео: {m.text}. Для каждой сцены дай описание на русском и готовый промпт на английском."}]}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=35)) as s:
            async with s.post(url, json=payload, headers=polli_headers()) as r:
                if r.status == 200:
                    data = await r.json()
                    txt = data.get("choices").pop().get("message").get("content")
                    await w.edit_text(txt[:4000])
                else:
                    add_cr(m.from_user.id, 1)
                    await w.edit_text(f"Ошибка {r.status}. Введите ключ командой /key sk_... Кредит возвращен.")
    except Exception as e:
        add_cr(m.from_user.id, 1)
        await w.edit_text(f"Ошибка сети ({type(e).__name__}). Кредит возвращен.")
    await state.clear()

@dp.message(GenState.image)
async def gen_img(m: types.Message, state: FSMContext):
    add_cr(m.from_user.id, -2)
    w = await m.answer("🎨 Рисую кадр...")
    p = urllib.parse.quote(m.text)
    url = f"https://{API_HOST}/image/{p}?width=1280&height=720&nologo=true"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45)) as s:
            async with s.get(url, headers=polli_headers()) as r:
                if r.status == 200:
                    await m.answer_photo(BufferedInputFile(await r.read(), filename="frame.jpg"), caption=f"Кадр: {m.text}")
