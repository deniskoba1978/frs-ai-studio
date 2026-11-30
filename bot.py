import asyncio, logging, os, random, sqlite3, urllib.parse, aiohttp
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

BOT_TOKEN = os.getenv("BOT_TOKEN", "9143271469:AAGhfgO2fuWPoz_DuJYLj6-td9XtWa-DsF4")
POLLINATIONS_KEY = os.getenv("POLLINATIONS_KEY", "")
TONCENTER_API_KEY = os.getenv("TONCENTER_API_KEY", "")

FRS_MASTER = "EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR"
RECEIVER = "UQAS3rYRaSgvySOkxJ-kxIsR-EZ_Sc5sm0fLukrHIw0U9QOW"
CREDITS_PER_FRS = 0.036
MIN_DEPOSIT = 30
STONFI_SWAP = "https://ston.fi" + "swap?ft=GRAM&tt=EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR&chartVisible=true&chartInterval=1w"
STONFI_POOL = "https://ston.fi" + "liquidity/provide?type=Balanced&ft=GRAM&tt=EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR&pool=EQC379TYFRAG7yg2XPh1aVVyNBfzVm6VsKt3Gm0U6btS_0Ek"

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
    c.commit()
    c.close()

def get_user(uid: int):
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

def add_cr(uid: int, delta: int):
    c = sqlite3.connect("users.db")
    c.execute("UPDATE users SET cr = cr + ? WHERE uid=?", (delta, uid))
    c.commit()
    c.close()

async def check_ton(uid: int, memo: str):
    url = "https://toncenter.com" + "/api/v3/jetton/transfers"
    params = {"owner_address": RECEIVER, "jetton_master": FRS_MASTER, "direction": "in", "limit": 30}
    headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
    async with aiohttp.ClientSession() as s:
        async with s.get(url, params=params, headers=headers) as r:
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
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📝 Сценарий (1 кр.)"), KeyboardButton(text="🖼 Кадр (2 кр.)")], [KeyboardButton(text="🎬 Видеосцена (5 кр.)")], [KeyboardButton(text="💳 Баланс и оплата FRS"), KeyboardButton(text="💱 Купить FRS на STON.fi")]], resize_keyboard=True)

@dp.message(CommandStart())
async def cmd_start(m: types.Message, state: FSMContext):
    await state.clear()
    cr, _ = get_user(m.from_user.id)
    await m.answer(f"Привет! Я AI-студия для создания мультиков, клипов и фильмов.\nВаш баланс: **{cr} кр.**\nОплата генераций принимается в токенах **FRS**.", parse_mode="Markdown", reply_markup=menu())

@dp.message(F.text == "💳 Баланс и оплата FRS")
async def billing(m: types.Message):
    cr, memo = get_user(m.from_user.id)
    link = "https://tonkeeper.com" + f"/transfer/{RECEIVER}?jetton={FRS_MASTER}&text={urllib.parse.quote(memo)}"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="💎 Оплатить в Tonkeeper (FRS)", url=link)], [InlineKeyboardButton(text="🔄 Проверить оплату", callback_data="check")], [InlineKeyboardButton(text="💱 Купить FRS", url=STONFI_SWAP)]])
    await m.answer(f"💰 **Баланс:** {cr} кр.\n📊 **Курс:** 1 000 FRS = 36 кр.\n⚠️ **Минимум:** {MIN_DEPOSIT} FRS\n\n1. Отправьте от **{MIN_DEPOSIT} FRS** на:\n`{RECEIVER}`\n2. Комментарий (Memo):\n`{memo}`\n3. Нажмите **«Проверить оплату»**.", parse_mode="Markdown", reply_markup=kb)

@dp.callback_query(F.data == "check")
async def check_cb(cb: types.CallbackQuery):
    await cb.answer("Проверяю транзакции...")
    _, memo = get_user(cb.from_user.id)
    added, amt = await check_ton(cb.from_user.id, memo)
    if added == -1: await cb.message.answer("⚠️ Ошибка связи с TON Center.")
    elif added > 0: await cb.message.answer(f"✅ Оплата получена: **{amt} FRS**!\nНачислено: **+{added} кр.**\nБаланс: **{get_user(cb.from_user.id)[0]} кр.**", parse_mode="Markdown")
    else: await cb.message.answer(f"Платежей от {MIN_DEPOSIT} FRS с вашим комментарием пока нет. Подождите 20 сек.")

@dp.message(F.text == "💱 Купить FRS на STON.fi")
async def buy_frs(m: types.Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔄 Обменять GRAM на FRS", url=STONFI_SWAP)], [InlineKeyboardButton(text="💧 Пул ликвидности", url=STONFI_POOL)]])
    await m.answer(f"Купить **FRS** можно на STON.fi:\nКонтракт: `{FRS_MASTER}`", parse_mode="Markdown", reply_markup=kb)

@dp.message(F.text == "📝 Сценарий (1 кр.)")
async def ask_scr(m: types.Message, state: FSMContext):
    if get_user(m.from_user.id)[0] < 1: return await m.answer("Недостаточно кредитов.")
    await state.set_state(GenState.script)
    await m.answer("Опиши идею мультика, клипа или фильма:")

@dp.message(F.text == "🖼 Кадр (2 кр.)")
async def ask_img(m: types.Message, state: FSMContext):
    if get_user(m.from_user.id)[0] < 2: return await m.answer("Недостаточно кредитов.")
    await state.set_state(GenState.image)
    await m.answer("Опиши картинку (на английском):")

@dp.message(F.text == "🎬 Видеосцена (5 кр.)")
async def ask_vid(m: types.Message, state: FSMContext):
    if get_user(m.from_user.id)[0] < 5: return await m.answer("Недостаточно кредитов.")
    await state.set_state(GenState.video)
    await m.answer("Опиши видеосцену (на английском):")

@dp.message(GenState.script)
async def gen_scr(m: types.Message, state: FSMContext):
    add_cr(m.from_user.id, -1)
    w = await m.answer("⏳ Пишу сценарий...")
    p = urllib.parse.quote(f"Напиши короткий сценарий из 4 сцен: {m.text}. Для каждой сцены дай промпт на английском.")
    async with aiohttp.ClientSession() as s:
        async with s.get(f"https://pollinations.ai{p}") as r:
            if r.status == 200: await w.edit_text((await r.text())[:4000])
            else:
                add_cr(m.from_user.id, 1)
                await w.edit_text("Ошибка. Кредит возвращен.")
    await state.clear()

@dp.message(GenState.image)
async def gen_img(m: types.Message, state: FSMContext):
    add_cr(m.from_user.id, -2)
    w = await m.answer("🎨 Рисую кадр...")
    url = f"https://pollinations.ai{urllib.parse.quote(m.text)}?width=1280&height=720&nologo=true"
    async with aiohttp.ClientSession() as s:
        async with s.get(url) as r:
            if r.status == 200:
                await m.answer_photo(BufferedInputFile(await r.read(), filename="frame.jpg"), caption=f"Кадр: {m.text}")
                await w.delete()
            else:
                add_cr(m.from_user.id, 2)
                await w.edit_text("Ошибка. Кредиты возвращены.")
    await state.clear()

@dp.message(GenState.video)
async def gen_vid(m: types.Message, state: FSMContext):
    add_cr(m.from_user.id, -5)
    w = await m.answer("🎬 Генерирую видео (1-2 мин)...")
    kp = f"?key={POLLINATIONS_KEY}" if POLLINATIONS_KEY else ""
    url = f"https://pollinations.ai{urllib.parse.quote(m.text)}{kp}"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180)) as s:
        async with s.get(url) as r:
            if r.status == 200:
                await m.answer_video(BufferedInputFile(await r.read(), filename="scene.mp4"), caption=f"Сцена: {m.text}")
                await w.delete()
            else:
                add_cr(m.from_user.id, 5)
                await w.edit_text("Сервер видео перегружен. Кредиты возвращены.")
    await state.clear()

async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
