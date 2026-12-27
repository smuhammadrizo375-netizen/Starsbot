import asyncio, os, re, sqlite3
import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton,
                           InlineKeyboardMarkup, InlineKeyboardButton)
from dotenv import load_dotenv

load_dotenv()
ADMIN = int(os.environ["ADMIN_ID"])
STAR_PRICE = int(os.environ["STAR_PRICE"])
PREMIUM = {m: int(os.environ[f"PREMIUM_{m}"]) for m in (3, 6, 12)}
CARD = os.environ["CARD"]
ARGO_URL = os.environ["ARGO_URL"]
ARGO_KEY = os.environ["ARGO_KEY"]

db = sqlite3.connect("bot.db")
db.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, user INTEGER, kind TEXT,
  info TEXT, price INTEGER, status TEXT DEFAULT 'new');
""")

class S(StatesGroup):
    top_sum = State(); receipt = State(); stars = State(); username = State()

dp = Dispatcher()
dp.message.filter(F.chat.type == "private")

def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in r] for r in rows])

MENU = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
    [KeyboardButton(text="⭐ Stars"), KeyboardButton(text="💎 Premium")],
    [KeyboardButton(text="📱 Raqam")],
    [KeyboardButton(text="💰 Balans"), KeyboardButton(text="➕ To‘ldirish")]])

def balance(uid):
    row = db.execute("SELECT balance FROM users WHERE id=?", (uid,)).fetchone()
    return row[0] if row else 0

def new_order(uid, kind, info, price):
    with db:
        return db.execute("INSERT INTO orders(user,kind,info,price) VALUES(?,?,?,?)",
                          (uid, kind, info, price)).lastrowid

@dp.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    with db:
        db.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (m.from_user.id,))
    await m.answer("Assalomu alaykum! Xizmatni tanlang.", reply_markup=MENU)

# Admin uchun: Argo API qaysi buyruqlarni tushunishini tekshiradi (hech narsa sotib olmaydi)
@dp.message(Command("argo"), F.from_user.id == ADMIN)
async def argo_probe(m: Message):
    out = []
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
        for action in ("balance", "services", "countries", "getBalance", "getServices", "getCountries"):
            try:
                async with s.post(ARGO_URL, data={"key": ARGO_KEY, "action": action}) as r:
                    out.append(f"{action}: {(await r.text())[:400]}")
            except Exception as e:
                out.append(f"{action}: xato {type(e).__name__}")
    await m.answer("\n\n".join(out)[:4000])

@dp.message(F.text == "💰 Balans")
async def my_balance(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(f"Balansingiz: {balance(m.from_user.id)} so‘m")

@dp.message(F.text == "➕ To‘ldirish")
async def topup(m: Message, state: FSMContext):
    await state.set_state(S.top_sum)
    await m.answer("Qancha so‘m to‘ldirasiz? Faqat raqam yozing.")

@dp.message(F.text == "⭐ Stars")
async def stars(m: Message, state: FSMContext):
    await state.set_state(S.stars)
    await m.answer(f"1 Stars = {STAR_PRICE} so‘m. Nechta kerak? (kamida 50)")

@dp.message(F.text == "💎 Premium")
async def premium(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Muddatni tanlang:", reply_markup=kb(
        *[[(f"{k} oy: {v} so‘m", f"prem:{k}")] for k, v in PREMIUM.items()]))

@dp.message(F.text == "📱 Raqam")
async def number(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Raqam sotish tez orada ishga tushadi.")

@dp.message(S.top_sum, F.text.regexp(r"^[0-9]{4,8}$"))
async def top_sum(m: Message, state: FSMContext):
    await state.update_data(sum=int(m.text))
    await state.set_state(S.receipt)
    await m.answer(f"Kartaga {m.text} so‘m o‘tkazing:\n{CARD}\nKeyin chek rasmini yuboring.")

@dp.message(S.receipt, F.photo)
async def receipt(m: Message, state: FSMContext, bot: Bot):
    amount = (await state.get_data())["sum"]
    oid = new_order(m.from_user.id, "top", "", amount)
    await state.clear()
    await bot.send_photo(ADMIN, m.photo[-1].file_id,
        caption=f"#{oid} To‘ldirish: {amount} so‘m\nID: {m.from_user.id}",
        reply_markup=kb([("✅ Tasdiqlash", f"ok:{oid}"), ("❌ Rad etish", f"no:{oid}")]))
    await m.answer("Chek adminga yuborildi.")

@dp.message(S.stars, F.text.regexp(r"^[0-9]{2,6}$"))
async def stars_count(m: Message, state: FSMContext):
    n = int(m.text)
    if n < 50:
        return await m.answer("Kamida 50 Stars.")
    await state.update_data(info=f"{n} Stars", price=n * STAR_PRICE)
    await state.set_state(S.username)
    await m.answer("Qaysi akkauntga? @username yozing.")

@dp.callback_query(F.data.startswith("prem:"))
async def prem(c: CallbackQuery, state: FSMContext):
    months = int(c.data.split(":")[1])
    await state.update_data(info=f"Premium {months} oy", price=PREMIUM[months])
    await state.set_state(S.username)
    await c.message.answer("Qaysi akkauntga? @username yozing.")
    await c.answer()

@dp.message(S.username, F.text)
async def username(m: Message, state: FSMContext, bot: Bot):
    name = m.text.strip()
    if not re.fullmatch(r"@[A-Za-z0-9_]{4,32}", name):
        return await m.answer("Username noto‘g‘ri. Masalan: @username")
    d = await state.get_data()
    await state.clear()
    with db:
        paid = db.execute("UPDATE users SET balance=balance-? WHERE id=? AND balance>=?",
                          (d["price"], m.from_user.id, d["price"])).rowcount
    if not paid:
        return await m.answer(f"Balans yetarli emas. Narxi: {d['price']} so‘m")
    oid = new_order(m.from_user.id, "buy", f"{d['info']} → {name}", d["price"])
    await bot.send_message(ADMIN, f"#{oid} {d['info']} → {name}\n{d['price']} so‘m",
        reply_markup=kb([("✅ Bajarildi", f"ok:{oid}"), ("❌ Bekor qilish", f"no:{oid}")]))
    await m.answer(f"Buyurtma #{oid} qabul qilindi.")

@dp.callback_query(F.data.regexp(r"^(ok|no):[0-9]+$"), F.from_user.id == ADMIN)
async def decide(c: CallbackQuery, bot: Bot):
    act, oid = c.data.split(":")
    ok = act == "ok"
    with db:
        changed = db.execute("UPDATE orders SET status=? WHERE id=? AND status='new'", (act, oid)).rowcount
        if not changed:
            return await c.answer("Allaqachon ko‘rib chiqilgan")
        uid, kind, price = db.execute("SELECT user,kind,price FROM orders WHERE id=?", (oid,)).fetchone()
        if (kind == "top" and ok) or (kind == "buy" and not ok):
            db.execute("UPDATE users SET balance=balance+? WHERE id=?", (price, uid))
    await c.message.edit_reply_markup(reply_markup=None)
    await c.answer("Saqlandi")
    await bot.send_message(uid, f"#{oid}: " + ("✅ bajarildi" if ok else "❌ rad etildi"))

@dp.message()
async def other(m: Message):
    await m.answer("Menyudan tanlang yoki so‘ralgan formatda yozing.", reply_markup=MENU)

async def main():
    app = web.Application()  # Render Web Service port ochilishini kutadi
    app.router.add_get("/", lambda r: web.Response(text="ok"))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "8080"))).start()
    await dp.start_polling(Bot(os.environ["BOT_TOKEN"]))

if __name__ == "__main__":
    asyncio.run(main())
