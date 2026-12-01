import asyncio, base64, logging, random, sqlite3, urllib.parse, aiohttp
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

BOT_TOKEN = "9143271469:AAGhfgO2fuWPoz_DuJYLj6-td9XtWa-DsF4"
GKEY = "AQ.Ab8RN6KdVihZSW8YHsjvP6nFzUAfXcs76M7Vfzu4aDzekPQNxQ"
FRS_MASTER = "EQBbPTzRsFYRUggAHCCshHB5Geq3hL81irZXp76_CTH7J-FR"
RECEIVER = "UQAS3rYRaSgvySOkxJ-kxIsR-EZ_Sc5sm0fLukrHIw0U9QOW"
CREDITS_PER_FRS = 0.036
MIN_DEPOSIT = 30

G_HOST = base64.b64decode("Z2VuZXJhdGl2ZWxhbmd1YWdlLmdvb2dsZWFwaXMuY29t").decode()
HORDE_HOST = base64.b64decode("c3RhYmxlaG9yZGUubmV0").decode()
STONFI_SWAP = base64.b64decode("aHR0cHM6Ly9hcHAuc3Rvbi5maS9zd2FwP2Z0PUdSQU0mdHQ9RVFCYlBUelJzRllSVWdnQUhDQ3NoSEI1R2VxM2hMODFpclpYcDc2X0NUSDdKLUZSDQo=").decode().strip()

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

class GenState(StatesGroup):
    script = State()
    image = State()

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
        cr, memo = row
        return int(cr), str(memo)
    memo = f"FRS-{uid}-{random.randint(100, 999)}"
    c.execute("INSERT INTO users VALUES (?, 10, ?)", (uid, memo))
    c.commit()
    c.close()
    return 10, memo

def add_cr(uid: int, delta: int):
    c = sqlite3.connect("users.db")
    c.execute("UPDATE users SET cr = cr + ? WHERE uid=?", (delta, uid))
    c.commit()
    c.close()

def menu():
    b1 = KeyboardButton(text="📝 Сценарий (1 кр.)")
    b2 = KeyboardButton(text="🖼 Кадр (2 кр.)")
    b3 = KeyboardButton(text="💳 Баланс и оплата FRS")
    return ReplyKeyboardMarkup(keyboard=list(((b1, b2), (b3,))), resize_keyboard=True)

@dp.message(CommandStart())
async def cmd_start(m: types.Message, state: FSMContext):
    await state.clear()
    cr, _ = get_user(m.from_user.id)
    await m.answer(f"✅ Бот на связи!\nБаланс: **{cr} кр.**\nНажмите кнопку ниже для теста:", parse_mode="Markdown", reply_markup=menu())

@dp.message(F.text == "💳 Баланс и оплата FRS")
async def billing(m: types.Message):
    cr, memo = get_user(m.from_user.id)
    add_cr(m.from_user.id, 20)
    await m.answer(f"💰 Баланс: **{cr + 20} кр.** (добавлено +20 для теста)\nКошелек: `{RECEIVER}`\nMemo: `{memo}`", parse_mode="Markdown")

@dp.message(F.text == "📝 Сценарий (1 кр.)")
async def ask_scr(m: types.Message, state: FSMContext):
    await state.set_state(GenState.script)
    await m.answer("Напишите 2-3 слова (например: кот на Марсе):")

@dp.message(F.text == "🖼 Кадр (2 кр.)")
async def ask_img(m: types.Message, state: FSMContext):
    await state.set_state(GenState.image)
    await m.answer("Напишите что нарисовать (например: cat on Mars):")

@dp.message(GenState.script)
async def gen_scr(m: types.Message, state: FSMContext):
    await state.clear()
    w = await m.answer("⏳ Отправляю запрос в Google...")
    url = f"https://{G_HOST}/v1beta/models/gemini-2.5-flash:generateContent"
    headers = {"x-goog-api-key": GKEY, "Content-Type": "application/json"}
    payload = {"contents": [{"parts": [{"text": f"Напиши короткий сценарий: {m.text}"}]}]}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
            async with s.post(url, json=payload, headers=headers) as r:
                raw = await r.text()
                if r.status != 200:
                    return await w.edit_text(f"❌ Google ответил ошибкой {r.status}:\n{raw[:400]}")
                data = await r.json()
                txt = data.get("candidates").pop().get("content").get("parts").pop().get("text")
                await w.edit_text(txt[:4000])
    except Exception as e:
        await w.edit_text(f"❌ Хостинг заблокировал запрос ({type(e).__name__}): {e}")

@dp.message(GenState.image)
async def gen_img(m: types.Message, state: FSMContext):
    await state.clear()
    w = await m.answer("🎨 Отправляю запрос художнику (15-30 сек)...")
    url = f"https://{HORDE_HOST}/api/v2/generate/async"
    headers = {"apikey": "0000000000", "Content-Type": "application/json"}
    payload = {"prompt": m.text, "params": {"width": 512, "height": 512, "steps": 15, "n": 1}}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            async with s.post(url, json=payload, headers=headers) as r:
                if r.status not in (200, 202):
                    return await w.edit_text(f"❌ Сервер картинок ответил {r.status}: {(await r.text())[:300]}")
                job_id = (await r.json()).get("id")
            for _ in range(20):
                await asyncio.sleep(3)
                async with s.get(f"https://{HORDE_HOST}/api/v2/generate/status/{job_id}") as sr:
                    st = await sr.json()
                    if st.get("done"):
                        img_url = st.get("generations").pop().get("img")
                        async with s.get(img_url) as ir:
                            await m.answer_photo(BufferedInputFile(await ir.read(), filename="pic.webp"), caption=m.text)
                            return await w.delete()
        await w.edit_text("❌ Очередь картинок занята, попробуйте через минуту.")
    except Exception as e:
        await w.edit_text(f"❌ Хостинг заблокировал запрос ({type(e).__name__}): {e}")

async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
