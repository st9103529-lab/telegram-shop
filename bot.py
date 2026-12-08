import os
import logging
import sqlite3
import threading
from datetime import datetime
from functools import wraps

import telebot
from telebot import types
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("9188401019:AAGcTehihGEVl1h0qfZjd8z0xD_a5WeIxTw", "").strip()
PAYMENT_PROVIDER_TOKEN = os.getenv("PAYMENT_PROVIDER_TOKEN", "").strip()
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
DB_PATH = os.getenv("DB_PATH", "data/shop.sqlite3")

if not TOKEN:
    raise RuntimeError("9188401019:AAGcTehihGEVl1h0qfZjd8z0xD_a5WeIxTw")

os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)

logging.basicConfig(
    filename="data/bot.log",
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    encoding="utf-8"
)
logger = logging.getLogger("telegram_shop")
bot = telebot.TeleBot(TOKEN, parse_mode="HTML", threaded=True)
user_states = {}
state_lock = threading.Lock()

DEFAULT_PRODUCTS = [
    ("Кава мелена", "Ароматна мелена кава, упаковка 250 г.", 189.00),
    ("Чай зелений", "Листовий зелений чай, упаковка 100 г.", 129.00),
    ("Чашка керамічна", "Керамічна чашка об'ємом 350 мл.", 159.00),
]

def connect():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, description TEXT NOT NULL,
            price REAL NOT NULL CHECK(price >= 0), active INTEGER NOT NULL DEFAULT 1)""")
        db.execute("""CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, username TEXT, full_name TEXT,
            product_id INTEGER, product_name TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            total REAL NOT NULL, status TEXT NOT NULL DEFAULT 'new',
            payment_charge_id TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS feedback(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, username TEXT, message TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT,
            language TEXT DEFAULT 'uk', last_action TEXT,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        count = db.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count == 0:
            db.executemany("INSERT INTO products(name,description,price) VALUES(?,?,?)", DEFAULT_PRODUCTS)
        db.commit()

def log_action(message, action):
    u = message.from_user
    logger.info("user_id=%s username=%s action=%s", u.id, u.username, action)
    with connect() as db:
        db.execute("""INSERT INTO users(user_id,username,full_name,last_action,updated_at)
            VALUES(?,?,?,?,CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET username=excluded.username,
            full_name=excluded.full_name,last_action=excluded.last_action,
            updated_at=CURRENT_TIMESTAMP""",
            (u.id, u.username or "", u.full_name, action))
        db.commit()

def set_state(user_id, state, data=None):
    with state_lock:
        user_states[user_id] = {"state": state, "data": data or {}}

def get_state(user_id):
    with state_lock:
        return user_states.get(user_id)

def clear_state(user_id):
    with state_lock:
        user_states.pop(user_id, None)

def is_admin(user_id):
    return user_id in ADMIN_IDS

def admin_only(func):
    @wraps(func)
    def wrapper(message, *args, **kwargs):
        if not is_admin(message.from_user.id):
            bot.reply_to(message, "⛔ Ця команда доступна лише адміністратору.")
            logger.warning("admin_access_denied user_id=%s command=%s", message.from_user.id, message.text)
            return
        return func(message, *args, **kwargs)
    return wrapper

def main_keyboard(user_id):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("🛍 Каталог", "ℹ️ Інформація")
    kb.row("📦 Моє замовлення", "✍️ Відгук")
    if is_admin(user_id):
        kb.row("⚙️ Адмін-панель")
    return kb

def catalog_keyboard():
    kb = types.InlineKeyboardMarkup()
    with connect() as db:
        products = db.execute("SELECT id,name,price FROM products WHERE active=1 ORDER BY id").fetchall()
    for p in products:
        kb.add(types.InlineKeyboardButton(
            f"{p['name']} — {p['price']:.2f} грн",
            callback_data=f"product:{p['id']}"
        ))
    return kb

def admin_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.row("/add_item", "/remove_item")
    kb.row("/orders", "/catalog")
    kb.row("/start")
    return kb

def send_catalog(chat_id):
    with connect() as db:
        products = db.execute("SELECT id,name,description,price FROM products WHERE active=1 ORDER BY id").fetchall()
    if not products:
        bot.send_message(chat_id, "Каталог поки порожній.")
        return
    bot.send_message(chat_id, "🛍 <b>Наш каталог</b>\nОберіть товар:", reply_markup=catalog_keyboard())

@bot.message_handler(commands=["start"])
def start(message):
    log_action(message, "/start")
    bot.send_message(
        message.chat.id,
        f"Вітаю, {message.from_user.first_name}! 👋\n"
        "Я бот інтернет-магазину. Тут можна переглядати товари, оформлювати замовлення та залишати відгуки.\n\n"
        "Скористайтеся кнопками меню або командами /help, /catalog, /info.",
        reply_markup=main_keyboard(message.from_user.id)
    )

@bot.message_handler(commands=["help"])
def help_command(message):
    log_action(message, "/help")
    text = (
        "<b>Доступні команди:</b>\n"
        "/start — головне меню\n/help — список команд\n/info — інформація про магазин\n"
        "/catalog — переглянути каталог\n/order — оформити замовлення\n"
        "/feedback — залишити відгук\n"
    )
    if is_admin(message.from_user.id):
        text += ("\n<b>Команди адміністратора:</b>\n/admin — адмін-панель\n"
                 "/add_item — додати товар\n/remove_item — видалити товар\n/orders — список замовлень")
    bot.send_message(message.chat.id, text)

@bot.message_handler(commands=["info"])
def info(message):
    log_action(message, "/info")
    bot.send_message(message.chat.id,
        "<b>Про магазин</b>\nЦе демонстраційний Telegram-магазин.\n"
        "Бот дозволяє переглядати каталог, отримувати інформацію про товари, "
        "оформлювати замовлення та надсилати відгуки.")

@bot.message_handler(commands=["catalog"])
def catalog(message):
    log_action(message, "/catalog")
    send_catalog(message.chat.id)

@bot.message_handler(commands=["hello"])
def hello(message):
    log_action(message, "/hello")
    bot.reply_to(message, f"Привіт, {message.from_user.first_name}! Радий вас бачити 😊")

@bot.message_handler(commands=["admin"])
@admin_only
def admin(message):
    log_action(message, "/admin")
    bot.send_message(message.chat.id,
        "⚙️ <b>Панель адміністратора</b>\n"
        "/add_item — додати товар (назва | опис | ціна)\n"
        "/remove_item ID — видалити товар\n/orders — переглянути замовлення",
        reply_markup=admin_keyboard())

@bot.message_handler(commands=["add_item"])
@admin_only
def add_item(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) == 1:
        set_state(message.from_user.id, "add_item")
        bot.reply_to(message, "Надішліть товар одним повідомленням у форматі:\nНазва | Опис | Ціна\nНаприклад: Рюкзак | Міський рюкзак 20 л | 850")
        return
    parse_add_item(message, parts[1])

def parse_add_item(message, raw):
    try:
        parts = [x.strip() for x in raw.split("|")]
        if len(parts) != 3 or not parts[0] or not parts[1]:
            raise ValueError
        price = float(parts[2].replace(",", "."))
        if price <= 0 or price > 10000000:
            raise ValueError
        with connect() as db:
            cur = db.execute("INSERT INTO products(name,description,price) VALUES(?,?,?)",
                             (parts[0][:100], parts[1][:500], round(price, 2)))
            db.commit()
        clear_state(message.from_user.id)
        log_action(message, "product_added")
        bot.reply_to(message, f"✅ Товар <b>{parts[0]}</b> додано. ID: {cur.lastrowid}; ціна: {price:.2f} грн.")
    except (ValueError, TypeError):
        bot.reply_to(message, "❌ Некоректні дані. Формат: Назва | Опис | Ціна. Ціна має бути додатним числом.")

@bot.message_handler(commands=["remove_item"])
@admin_only
def remove_item(message):
    parts = message.text.split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Вкажіть ID товару: /remove_item 2")
        return
    with connect() as db:
        cur = db.execute("UPDATE products SET active=0 WHERE id=? AND active=1", (int(parts[1]),))
        db.commit()
    log_action(message, "product_removed")
    bot.reply_to(message, "✅ Товар видалено з каталогу." if cur.rowcount else "Товар із таким ID не знайдено.")

@bot.message_handler(commands=["orders"])
@admin_only
def orders(message):
    with connect() as db:
        rows = db.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 30").fetchall()
    if not rows:
        bot.send_message(message.chat.id, "Замовлень поки немає.")
        return
    for o in rows:
        bot.send_message(message.chat.id,
            f"📦 <b>Замовлення №{o['id']}</b>\nТовар: {o['product_name']}\n"
            f"Кількість: {o['quantity']}\nСума: {o['total']:.2f} грн\n"
            f"Користувач: {o['full_name']} (@{o['username'] or 'немає'})\n"
            f"User ID: <code>{o['user_id']}</code>\nСтатус: {o['status']}")

@bot.message_handler(commands=["feedback"])
def feedback(message):
    log_action(message, "/feedback")
    set_state(message.from_user.id, "feedback")
    bot.reply_to(message, "Напишіть ваш відгук одним повідомленням. Він буде надісланий адміністраторам.")

@bot.message_handler(commands=["order"])
def order_command(message):
    log_action(message, "/order")
    send_catalog(message.chat.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("product:"))
def product_details(call):
    try:
        product_id = int(call.data.split(":")[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Некоректний товар.")
        return
    with connect() as db:
        p = db.execute("SELECT * FROM products WHERE id=? AND active=1", (product_id,)).fetchone()
    if not p:
        bot.answer_callback_query(call.id, "Товар недоступний.")
        return
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("✅ Замовити", callback_data=f"buy:{product_id}"))
    bot.send_message(call.message.chat.id,
        f"🛍 <b>{p['name']}</b>\n{p['description']}\nЦіна: <b>{p['price']:.2f} грн</b>",
        reply_markup=kb)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("buy:"))
def confirm_order(call):
    product_id = int(call.data.split(":")[1])
    with connect() as db:
        p = db.execute("SELECT * FROM products WHERE id=? AND active=1", (product_id,)).fetchone()
    if not p:
        bot.answer_callback_query(call.id, "Товар уже недоступний.", show_alert=True)
        return
    kb = types.InlineKeyboardMarkup()
    kb.row(
        types.InlineKeyboardButton("Підтвердити", callback_data=f"confirm:{product_id}"),
        types.InlineKeyboardButton("Скасувати", callback_data="cancel_order")
    )
    bot.send_message(call.message.chat.id,
        f"Підтвердіть замовлення:\n{p['name']} — {p['price']:.2f} грн",
        reply_markup=kb)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith("confirm:"))
def create_order(call):
    product_id = int(call.data.split(":")[1])
    with connect() as db:
        p = db.execute("SELECT * FROM products WHERE id=? AND active=1", (product_id,)).fetchone()
        if not p:
            bot.answer_callback_query(call.id, "Товар недоступний.", show_alert=True)
            return
        u = call.from_user
        cur = db.execute("""INSERT INTO orders(user_id,username,full_name,product_id,product_name,
            quantity,total,status) VALUES(?,?,?,?,?,?,?,?)""",
            (u.id, u.username or "", u.full_name, p["id"], p["name"], 1, p["price"], "new"))
        order_id = cur.lastrowid
        db.commit()
    logger.info("order_created order_id=%s user_id=%s product_id=%s", order_id, u.id, product_id)
    bot.send_message(call.message.chat.id,
        f"✅ Дякуємо! Замовлення №{order_id} прийнято. Адміністратор зв'яжеться з вами.")
    notify_admins(
        f"📦 <b>Нове замовлення №{order_id}</b>\n{p['name']} — {p['price']:.2f} грн\n"
        f"Користувач: {u.full_name} (@{u.username or 'немає'}), ID: <code>{u.id}</code>"
    )
    bot.answer_callback_query(call.id, "Замовлення створено.")

@bot.callback_query_handler(func=lambda call: call.data == "cancel_order")
def cancel_order(call):
    bot.send_message(call.message.chat.id, "Замовлення скасовано.")
    bot.answer_callback_query(call.id)

def notify_admins(text):
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(admin_id, text)
        except Exception:
            logger.exception("cannot_notify_admin admin_id=%s", admin_id)

@bot.message_handler(content_types=["successful_payment"])
def successful_payment(message):
    payment = message.successful_payment
    payload = payment.invoice_payload
    try:
        order_id = int(payload.split(":")[1])
    except (ValueError, IndexError):
        bot.reply_to(message, "Платіж отримано, але номер замовлення не розпізнано. Зверніться до адміністратора.")
        return
    with connect() as db:
        order = db.execute("SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, message.from_user.id)).fetchone()
        if not order:
            bot.reply_to(message, "Замовлення не знайдено.")
            return
        db.execute("UPDATE orders SET status='paid',payment_charge_id=? WHERE id=?",
                   (payment.telegram_payment_charge_id, order_id))
        db.commit()
    bot.reply_to(message, f"Оплату за замовлення №{order_id} успішно підтверджено. Дякуємо!")
    notify_admins(f"💳 Оплачено замовлення №{order_id}. Сума: {payment.total_amount/100:.2f} {payment.currency}")

@bot.message_handler(func=lambda m: m.text == "🛍 Каталог")
def menu_catalog(message):
    log_action(message, "menu_catalog")
    send_catalog(message.chat.id)

@bot.message_handler(func=lambda m: m.text == "ℹ️ Інформація")
def menu_info(message):
    info(message)

@bot.message_handler(func=lambda m: m.text == "📦 Моє замовлення")
def my_orders(message):
    with connect() as db:
        rows = db.execute("SELECT id,product_name,total,status,created_at FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10",
                          (message.from_user.id,)).fetchall()
    if not rows:
        bot.send_message(message.chat.id, "У вас поки немає замовлень.")
    else:
        bot.send_message(message.chat.id, "\n\n".join(
            f"№{r['id']} — {r['product_name']}\n{r['total']:.2f} грн · {r['status']} · {r['created_at']}" for r in rows))

@bot.message_handler(func=lambda m: m.text == "✍️ Відгук")
def menu_feedback(message):
    feedback(message)

@bot.message_handler(func=lambda m: m.text == "⚙️ Адмін-панель")
def menu_admin(message):
    admin(message)

@bot.message_handler(content_types=["text"])
def text_router(message):
    state = get_state(message.from_user.id)
    if state:
        if state["state"] == "add_item":
            if not is_admin(message.from_user.id):
                clear_state(message.from_user.id)
                return
            parse_add_item(message, message.text)
            return
        if state["state"] == "feedback":
            text = message.text.strip()
            if len(text) < 3 or len(text) > 2000:
                bot.reply_to(message, "Відгук має містити від 3 до 2000 символів. Спробуйте ще раз.")
                return
            with connect() as db:
                db.execute("INSERT INTO feedback(user_id,username,message) VALUES(?,?,?)",
                           (message.from_user.id, message.from_user.username or "", text))
                db.commit()
            clear_state(message.from_user.id)
            bot.reply_to(message, "Дякуємо за відгук! ❤️")
            notify_admins(f"✍️ <b>Новий відгук</b>\nВід {message.from_user.full_name} "
                          f"(@{message.from_user.username or 'немає'}), ID {message.from_user.id}:\n{text}")
            log_action(message, "feedback_submitted")
            return
    low = message.text.lower()
    if any(x in low for x in ["які товари", "що є в каталозі", "які товари доступні"]):
        send_catalog(message.chat.id)
    elif any(x in low for x in ["як зробити замовлення", "як замовити"]):
        bot.send_message(message.chat.id, "Відкрийте «Каталог», оберіть товар, натисніть «Замовити» та підтвердіть замовлення.")
    elif low in ["привіт", "добрий день", "доброго дня"]:
        bot.reply_to(message, "Вітаю! 😊 Перегляньте наш каталог командою /catalog.")
    else:
        bot.reply_to(message, "Не зовсім зрозумів запит. Натисніть /help, щоб побачити доступні команди.")

@bot.message_handler(content_types=["photo"])
def photo_handler(message):
    log_action(message, "photo_received")
    bot.reply_to(message, "Дякую! Фото отримано. Якщо маєте питання щодо товару, напишіть його текстом.")

@bot.message_handler(commands=["pay"])
def pay_command(message):
    if not PAYMENT_PROVIDER_TOKEN:
        bot.reply_to(message, "Оплата ще не налаштована. Адміністратор має додати PAYMENT_PROVIDER_TOKEN у .env.")
        return
    parts = message.text.split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Формат: /pay НОМЕР_ЗАМОВЛЕННЯ")
        return
    order_id = int(parts[1])
    with connect() as db:
        order = db.execute("SELECT * FROM orders WHERE id=? AND user_id=? AND status='new'",
                           (order_id, message.from_user.id)).fetchone()
    if not order:
        bot.reply_to(message, "Не знайдено неоплачене замовлення з таким номером.")
        return
    amount = int(round(order["total"] * 100))
    prices = [types.LabeledPrice(label=order["product_name"], amount=amount)]
    bot.send_invoice(
        message.chat.id, title=f"Замовлення №{order_id}",
        description=f"Оплата товару: {order['product_name']}",
        invoice_payload=f"order:{order_id}", provider_token=PAYMENT_PROVIDER_TOKEN,
        currency="UAH", prices=prices,
        start_parameter=f"order-{order_id}"
    )

@bot.pre_checkout_query_handler(func=lambda q: True)
def pre_checkout(pre_checkout_query):
    try:
        parts = pre_checkout_query.invoice_payload.split(":")
        order_id = int(parts[1])
        with connect() as db:
            order = db.execute("SELECT * FROM orders WHERE id=? AND user_id=? AND status='new'",
                               (order_id, pre_checkout_query.from_user.id)).fetchone()
        valid = bool(order and pre_checkout_query.currency == "UAH"
                     and pre_checkout_query.total_amount == int(round(order["total"]*100)))
        bot.answer_pre_checkout_query(pre_checkout_query.id, ok=valid,
            error_message=None if valid else "Дані замовлення не збігаються.")
    except Exception:
        logger.exception("pre_checkout_error")
        bot.answer_pre_checkout_query(pre_checkout_query.id, ok=False, error_message="Не вдалося перевірити платіж.")

def main():
    init_db()
    logger.info("bot_started")
    print("Бот запущено. Для зупинки натисніть Ctrl+C.")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)

if __name__ == "__main__":
    main()
