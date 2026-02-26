import sqlite3
import os
import re
import requests
import asyncio
import random
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
    CallbackQueryHandler,
)
import uuid
from datetime import datetime, timedelta

# .env konfiguratsiyasini yuklash
load_dotenv()
TOKEN = "8782358231:AAHuDY89FYqUZoZVIlnvIUXXRRWVFqJI_Qk"
APPLICATION_GROUP = "@apply_998932414008"
ADMIN_IDS = 6365371142
ADMIN_USERNAME = "@Matvafaevv"
PAYMENT_CARD = "5614 6835 8227 9246"
PAYMENT_NAME = "Matvafayev.X"

# Tasodifiy so‘zlar ro‘yxati
random_words = ["apple", "tree", "blue", "sky", "river", "stone", "cloud", "flower", "mountain", "star"]

# Valyuta kurslarini olish
def get_currency_rates():
    """O‘zbekiston Markaziy Bankidan valyuta kurslarini oladi."""
    try:
        response = requests.get("https://cbu.uz/uz/services/open_data/rates/json/")
        response.raise_for_status()
        data = response.json()
        rates = {"USD": 12400.0, "RUB": 140.0, "EUR": 13500.0}
        for currency in data:
            if currency["Ccy"] == "USD": rates["USD"] = float(currency["Rate"])
            elif currency["Ccy"] == "RUB": rates["RUB"] = float(currency["Rate"])
            elif currency["Ccy"] == "EUR": rates["EUR"] = float(currency["Rate"])
        return rates
    except: return {"USD": 12400.0, "RUB": 140.0, "EUR": 13500.0}

# Ma'lumotlar bazasini sozlash
def init_db():
    """Ma'lumotlar bazasini yaratadi va jadvallarni o'rnatadi."""
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL,
            card TEXT NOT NULL,
            balance REAL DEFAULT 0,
            trades_count INTEGER DEFAULT 0,
            is_banned INTEGER DEFAULT 0
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS trades (
            trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
            seller_id INTEGER NOT NULL,
            buyer_id INTEGER,
            product TEXT NOT NULL,
            amount REAL NOT NULL,
            currency TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'yangidek',
            created_at TIMESTAMP,
            secret_words TEXT,
            FOREIGN KEY (seller_id) REFERENCES users(user_id),
            FOREIGN KEY (buyer_id) REFERENCES users(user_id)
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS withdrawals (
            request_id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            commission REAL NOT NULL,
            net_amount REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )''')
        c.execute('''CREATE TABLE IF NOT EXISTS mandatory_channels (
            channel_username TEXT PRIMARY KEY
        )''')
        c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('bot_enabled', '1')")
        conn.commit()

# Obuna tekshiruvi
async def check_mandatory_subscription(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Foydalanuvchining majburiy kanallarga obunasini tekshiradi."""
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT channel_username FROM mandatory_channels")
        channels = c.fetchall()
    if not channels:
        return True
    for channel in channels:
        try:
            member = await context.bot.get_chat_member(chat_id=channel[0], user_id=user_id)
            if member.status not in ["member", "administrator", "creator"]:
                return False
        except:
            return False
    return True

# Bot holatini tekshirish
def get_bot_state() -> str:
    """Botning hozirgi holatini qaytaradi."""
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT value FROM settings WHERE key = 'bot_enabled'")
        state = c.fetchone()
    return state[0] if state else "1"

# Komissiya hisoblash
def calculate_commission(amount):
    """Savdo summasiga qarab komissiya hisoblaydi."""
    if amount <= 99000: return amount * 0.10
    elif 100000 <= amount <= 999000: return amount * 0.12
    else: return amount * 0.05

# Admin tekshiruvi
def is_admin(user_id, username):
    """Foydalanuvchi admin ekanligini aniqlaydi."""
    return user_id in ADMIN_IDS or username == ADMIN_USERNAME

# /start buyrug'i
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Botni boshlash va ro‘yxatdan o‘tish jarayonini boshlaydi."""
    user_id = update.effective_user.id
    username = update.effective_user.username or ""
    if get_bot_state() == "0" and not is_admin(user_id, username):
        await update.message.reply_text(f"🚫 Bot o‘chirilgan. {ADMIN_USERNAME} ga murojaat qiling.")
        return
    if not await check_mandatory_subscription(user_id, context) and not is_admin(user_id, username):
        with sqlite3.connect("trades.db") as conn:
            c = conn.cursor()
            c.execute("SELECT channel_username FROM mandatory_channels")
            channels = c.fetchall()
        keyboard = InlineKeyboardMarkup(inline_keyboard=[])
        for channel in channels:
            keyboard.inline_keyboard.append([InlineKeyboardButton(text=f"📢 {channel[0]}", url=f"https://t.me/{channel[0][1:]}")])
        keyboard.inline_keyboard.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_subscription")])
        await update.message.reply_text(f"Botdan foydalanish uchun quyidagi kanallarga obuna bo‘ling:\n", reply_markup=keyboard)
        return
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
        user_exists = c.fetchone()
        if not user_exists:
            await update.message.reply_text("🎉 Assalomu alaykum! Iltimos, ro‘yxatdan o‘ting:\n🔔 Ismingizni kiriting (raqam bo‘lmasligi kerak):")
            context.user_data["state"] = "awaiting_name"
        elif context.args and context.args[0].startswith("trade_"):
            trade_id = int(context.args[0].replace("trade_", ""))
            await handle_trade_url(update, context, trade_id)
        else:
            await main_menu(update, context)

# Obuna tekshiruvi callback
async def check_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Obunani qayta tekshiradi."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if await check_mandatory_subscription(user_id, context):
        keyboard = [[InlineKeyboardButton("📱 Davom etish", callback_data="continue_registration")]]
        await query.edit_message_text("✅ Obuna tasdiqlandi! Ro‘yxatdan o‘tishni davom ettiring:", reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await query.edit_message_text("⚠️ Iltimos, barcha kanallarga obuna bo‘ling!", reply_markup=query.message.reply_markup)

# Asosiy menyuni ko‘rsatish
async def main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Asosiy menyuni ochadi."""
    query = update.callback_query if update.callback_query else update.message
    keyboard = [
        [
            InlineKeyboardButton("💵 USD bilan savdo", callback_data="usd"),
            InlineKeyboardButton("💰 UZS bilan savdo", callback_data="uzs")
        ],
        [
            InlineKeyboardButton("🛒 Sotib olish", callback_data="buy"),
            InlineKeyboardButton("📊 Hisobim", callback_data="account")
        ],
        [InlineKeyboardButton("ℹ️ Tozavr haqida ma’lumot", callback_data="info_tozavr")]
    ]
    if update.callback_query:
        await query.edit_message_text("🔔 Asosiy menyu:", reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await query.reply_text("🔔 Asosiy menyu:", reply_markup=InlineKeyboardMarkup(keyboard))

# Foydalanuvchi xabarlarini boshqarish
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Foydalanuvchi xabarlarini qayta ishlaydi."""
    user_id = update.effective_user.id
    username = update.effective_user.username or ""
    if get_bot_state() == "0" and not is_admin(user_id, username):
        return
    state = context.user_data.get("state")
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        if state == "awaiting_name":
            if re.search(r'\d', update.message.text):
                await update.message.reply_text("⚠️ Ismingizda raqam bo‘lmasligi kerak! Qayta kiriting:")
                return
            context.user_data["name"] = update.message.text
            await update.message.reply_text("📱 Telefon raqamingizni kiriting (faqat raqamlar):", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            context.user_data["state"] = "awaiting_phone"
        elif state == "awaiting_phone":
            if not update.message.text.isdigit():
                await update.message.reply_text("⚠️ Telefon raqamida faqat raqamlar bo‘lishi kerak! Qayta kiriting:")
                return
            context.user_data["phone"] = update.message.text
            await update.message.reply_text("💳 Karta raqamingizni kiriting (faqat raqamlar yoki ikkita belgidan iborat):", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            context.user_data["state"] = "awaiting_card"
        elif state == "awaiting_card":
            if not (update.message.text.isdigit() or len(set(update.message.text) - set("0123456789")) <= 2):
                await update.message.reply_text("⚠️ Karta raqamida faqat raqamlar yoki ikkita belgiga ruxsat! Qayta kiriting:")
                return
            context.user_data["card"] = update.message.text
            c.execute("INSERT OR REPLACE INTO users (user_id, username, name, phone, card) VALUES (?, ?, ?, ?, ?)",
                      (user_id, username, context.user_data["name"], context.user_data["phone"], context.user_data["card"]))
            conn.commit()
            await main_menu(update, context)
            context.user_data["state"] = None
        elif state == "awaiting_amount":
            try:
                amount = float(update.message.text)
                context.user_data["amount"] = amount
                await update.message.reply_text("🔔 Mahsulot nomini kiriting:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
                context.user_data["state"] = "awaiting_product"
            except ValueError:
                await update.message.reply_text("⚠️ To‘g‘ri summa kiriting!")
        elif state == "awaiting_product":
            context.user_data["product"] = update.message.text
            trade_id = create_trade(user_id, context.user_data["product"], context.user_data["amount"], context.user_data["currency"])
            secret_words = f"{random.choice(random_words)} {random.choice(random_words)}"
            c.execute("UPDATE trades SET secret_words = ? WHERE trade_id = ?", (secret_words, trade_id))
            conn.commit()
            await update.message.reply_text(
                f"🎉 Savdo muvaffaqiyatli yaratildi!\n"
                f"📦 Mahsulot: {context.user_data['product']}\n"
                f"💸 Narx: {context.user_data['amount']} {context.user_data['currency']}\n"
                f"🔑 Maxfiy so‘zlar: {secret_words}\n",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]])
            )
            context.user_data["state"] = None
        elif state == "awaiting_secret_words":
            trade_id = context.user_data.get("trade_id")
            c.execute("SELECT secret_words FROM trades WHERE trade_id = ?", (trade_id,))
            secret_words = c.fetchone()[0].split()
            input_words = update.message.text.lower().split()
            if len(input_words) == 2 and all(word in secret_words for word in input_words):
                await confirm_trade(update, context, trade_id)
            else:
                await update.message.reply_text("⚠️ Noto‘g‘ri maxfiy so‘zlar! Ikkita to‘g‘ri so‘zni kiriting.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            context.user_data["state"] = None
        elif state == "awaiting_payment_amount":
            if not update.message.text.isdigit():
                await update.message.reply_text("⚠️ Faqat raqam kiriting (masalan, 10000)!")
                return
            amount = int(update.message.text)
            if amount < 10000:
                await update.message.reply_text("⚠️ Minimal to‘lov 10,000 UZS!")
                return
            context.user_data["payment_amount"] = amount
            await update.message.reply_text("📸 To‘lovni tasdiqlash uchun chek rasmini yuboring.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            context.user_data["state"] = "awaiting_payment_proof"
        elif state == "awaiting_payment_proof":
            if not update.message.photo:
                await update.message.reply_text("⚠️ Iltimos, chek rasmini yuboring!")
                return
            photo = update.message.photo[-1]
            amount = context.user_data["payment_amount"]
            username = update.effective_user.username or "Username yo‘q"
            keyboard = [[InlineKeyboardButton("🟢 Tasdiqlash", callback_data=f"approve_payment_{user_id}_{amount}"),
                         InlineKeyboardButton("🔴 Ban", callback_data=f"ban_user_{user_id}")]]
            await context.bot.send_photo(
                chat_id=APPLICATION_GROUP,
                photo=photo.file_id,
                caption=f"🔔 To‘lov arizasi:\n👤 Foydalanuvchi: @{username} (ID: {user_id})\n💰 Summa: {amount} UZS",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )
            await update.message.reply_text("⏳ To‘lovingiz adminga yuborildi, kuting!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            context.user_data["state"] = None
        elif state == "awaiting_withdrawal_amount":
            try:
                amount = float(update.message.text)
                c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
                balance = c.fetchone()[0]
                if balance >= amount:
                    commission = calculate_commission(amount)
                    net = amount - commission
                    request_id = str(uuid.uuid4())
                    c.execute("INSERT INTO withdrawals (request_id, user_id, amount, commission, net_amount, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                              (request_id, user_id, amount, commission, net, datetime.now()))
                    conn.commit()
                    await update.message.reply_text(
                        f"💸 Chiqarish arizasi yuborildi!\nMiqdor: {amount} so‘m\nKomissiya: {commission} so‘m\nTo‘lash: {net} so‘m",
                        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]])
                    )
                else:
                    await update.message.reply_text("❗ Balans yetarli emas!")
            except ValueError:
                await update.message.reply_text("⚠️ To‘g‘ri summa kiriting!")
            context.user_data["state"] = None
        elif state == "awaiting_name_edit":
            if re.search(r'\d', update.message.text):
                await update.message.reply_text("⚠️ Ismingizda raqam bo‘lmasligi kerak! Qayta kiriting:")
                return
            c.execute("UPDATE users SET name = ? WHERE user_id = ?", (update.message.text, user_id))
            conn.commit()
            await account(update, context)
            context.user_data["state"] = None
        elif state == "awaiting_mandatory_channel" and is_admin(user_id, username):
            if not update.message.text.startswith("@"):
                await update.message.reply_text("⚠️ @ bilan yuboring (masalan, @KanalNomi)!")
                return
            try:
                chat = await context.bot.get_chat(update.message.text)
                member = await context.bot.get_chat_member(chat_id=chat.id, user_id=bot.id)
                if member.status != "administrator":
                    await update.message.reply_text("⚠️ Botni kanalga admin qiling!")
                    return
                with sqlite3.connect("trades.db") as conn:
                    c = conn.cursor()
                    c.execute("INSERT OR IGNORE INTO mandatory_channels (channel_username) VALUES (?)", (update.message.text,))
                    conn.commit()
                await update.message.reply_text(f"✅ {update.message.text} majburiy kanal qo‘shildi!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="manage_mandatory")]]))
                context.user_data["state"] = None
            except:
                await update.message.reply_text("⚠️ Kanal topilmadi yoki bot admin emas!")

# Savdo yaratish
def create_trade(user_id, product, amount, currency):
    """Yangi savdo yaratadi va trade_id qaytaradi."""
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("INSERT INTO trades (seller_id, product, amount, currency, created_at) VALUES (?, ?, ?, ?, ?)",
                  (user_id, product, amount, currency, datetime.now()))
        conn.commit()
        c.execute("SELECT last_insert_rowid()")
        trade_id = c.fetchone()[0]
        c.execute("UPDATE users SET trades_count = trades_count + 1 WHERE user_id = ?", (user_id,))
        return trade_id

# Tugma bosilganda ishlaydi
async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Inline tugmalarga javob berish."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    username = query.from_user.username or ""
    if get_bot_state() == "0" and not is_admin(user_id, username):
        await query.edit_message_text("🚫 Bot o‘chirilgan. Iltimos, keyinroq urining.")
        return
    data = query.data
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        if data in ["usd", "uzs"]:
            context.user_data["currency"] = data.upper()
            await query.edit_message_text(f"🔔 {context.user_data['currency']}da summa kiriting: 💸", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            context.user_data["state"] = "awaiting_amount"
        elif data == "buy":
            context.user_data["state"] = "awaiting_trade_id"
            await query.edit_message_text("🔔 Savdo ID’sini kiriting:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
        elif data == "account":
            await account(update, context)
        elif data == "edit":
            await edit_account(update, context)
        elif data == "payout":
            await payout(update, context)
        elif data == "check_trade" and is_admin(user_id, username):
            context.user_data["state"] = "awaiting_trade_id"
            await query.edit_message_text("🔔 Savdo ID’sini kiriting:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="panel")]]))
        elif data == "stats" and is_admin(user_id, username):
            await stats(update, context)
        elif data == "manage_mandatory" and is_admin(user_id, username):
            await manage_mandatory_channels(update, context)
        elif data == "add_mandatory_channel" and is_admin(user_id, username):
            await add_mandatory_channel(update, context)
        elif data == "bot_state" and is_admin(user_id, username):
            await bot_state_settings(update, context)
        elif data == "set_bot_active" and is_admin(user_id, username):
            await set_bot_state(update, context, "1")
        elif data == "set_bot_off" and is_admin(user_id, username):
            await set_bot_state(update, context, "0")
        elif data == "top_up_balance":
            await top_up_balance(update, context)
        elif data == "payment_done":
            await process_payment_done(update, context)
        elif data == "info_tozavr":
            keyboard = [[InlineKeyboardButton("✅ Ha", callback_data="confirm_tozavr"), InlineKeyboardButton("❌ Yo‘q", callback_data="cancel_tozavr")]]
            await query.edit_message_text("ℹ️ Tozavr haqida ma’lumot olishni xohlaysizmi?", reply_markup=InlineKeyboardMarkup(keyboard))
        elif data == "confirm_tozavr":
            await query.edit_message_text(
                f"💳 To‘lov uchun kartaga pul o‘tkazing:\n"
                f"Karta raqami: {PAYMENT_CARD}\n"
                f"Karta egasi: {PAYMENT_NAME}\n"
                f"Minimal to‘lov: 10,000 UZS\n"
                f"📸 Chekni yuboring:",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]])
            )
            context.user_data["state"] = "awaiting_payment_proof_tozavr"
        elif data == "cancel_tozavr":
            await main_menu(update, context)
        elif data.startswith("confirm_trade_"):
            trade_id = data.split("_")[2]
            c.execute("SELECT seller_id, product, amount, currency, trades_count, secret_words FROM trades JOIN users ON users.user_id = trades.seller_id WHERE trade_id = ?", (trade_id,))
            trade = c.fetchone()
            if trade:
                seller_id, product, amount, currency, trades_count, secret_words = trade
                c.execute("SELECT username FROM users WHERE user_id = ?", (seller_id,))
                seller_username = c.fetchone()[0] or "Noma’lum"
                commission = calculate_commission(amount)
                context.user_data["trade_id"] = trade_id
                await query.edit_message_text(
                    f"🔔 Tasdiqlash:\n"
                    f"🎁 Mahsulot: {product}\n"
                    f"💸 Narx: {amount} {currency}\n"
                    f"💰 Komissiya: {commission} {currency}\n"
                    f"👤 Sotuvchi: {seller_username} (Savdolar: {trades_count})\n"
                    f"🔑 Maxfiy so‘zlar: {secret_words}\n"
                    f"🔔 Ikkita maxfiy so‘zni kiriting (bo‘shliq bilan):",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]])
                )
                context.user_data["state"] = "awaiting_secret_words"
        elif data.startswith("send_check_"):
            trade_id = data.split("_")[2]
            context.user_data["state"] = f"awaiting_check_{trade_id}"
            await query.edit_message_text("📷 Chekni yuboring (foto):", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
        elif data.startswith("confirm_check_"):
            trade_id = data.split("_")[2]
            c.execute("UPDATE trades SET buyer_id = ?, status = 'davom etyabdi' WHERE trade_id = ?", (user_id, trade_id))
            conn.commit()
            await query.answer("✅ Chek tasdiqlandi!", show_alert=True)
            await context.bot.send_message(
                APPLICATION_GROUP,
                f"🧾 Chek tasdiqlandi\n👤 Xaridor: {username}\n📦 Trade ID: {trade_id}",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Tovar yetkazildi", callback_data=f"confirm_delivery_{trade_id}")]])
            )
        elif data.startswith("confirm_delivery_"):
            trade_id = data.split("_")[2]
            c.execute("SELECT seller_id, amount, currency FROM trades WHERE trade_id = ?", (trade_id,))
            row = c.fetchone()
            if row:
                seller_id, amount, currency = row
                commission = calculate_commission(amount)
                net = amount - commission
                c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (net, seller_id))
                c.execute("UPDATE trades SET status = 'tugatilgan' WHERE trade_id = ?", (trade_id,))
                conn.commit()
                await query.answer("💰 Pul o‘tkazildi!", show_alert=True)
                await context.bot.send_message(user_id, "✅ Savdo yakunlandi! Tabriklayman!")
                await context.bot.send_message(seller_id, f"✅ Xaridor tovarni qabul qildi, {net} {currency} balansingizda!")
        elif data.startswith("reject_"):
            trade_id = data.split("_")[1]
            c.execute("UPDATE trades SET status = 'rad etilgan' WHERE trade_id = ?", (trade_id,))
            conn.commit()
            buyer_id = c.execute("SELECT buyer_id FROM trades WHERE trade_id = ?", (trade_id,)).fetchone()[0]
            await query.edit_message_text("❌ Savdo rad etildi.")
            if buyer_id:
                await context.bot.send_message(buyer_id, "❌ Savdo rad etildi.")
        elif data.startswith("approve_payment_"):
            parts = data.split("_")
            user_id = int(parts[2])
            amount = float(parts[3])
            c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
            conn.commit()
            await context.bot.send_message(user_id, f"✅ To‘lovingiz tasdiqlandi! Balansingiz: {amount} so‘m")
            await query.edit_message_text("🟢 To‘lov tasdiqlandi!")
        elif data.startswith("ban_user_"):
            user_id = int(data.split("_")[2])
            c.execute("UPDATE users SET is_banned = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
            await context.bot.send_message(user_id, f"⚠️ Siz ban qilindingiz! {ADMIN_USERNAME} ga murojaat qiling.")
            await query.edit_message_text("🔴 Foydalanuvchi ban qilindi!")
        elif data == "continue_registration":
            await update.message.reply_text("🔔 Ismingizni kiriting (raqam bo‘lmasligi kerak):", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            context.user_data["state"] = "awaiting_name"
        elif data == "main_menu":
            await main_menu(update, context)

# Chekni qayta ishlaydi
async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Fotosurat sifatida yuborilgan chekni qayta ishlaydi."""
    state = context.user_data.get("state")
    if state and state.startswith("awaiting_check_"):
        trade_id = state.split("_")[-1]
        photo = update.message.photo[-1]
        file_id = photo.file_id
        with sqlite3.connect("trades.db") as conn:
            c = conn.cursor()
            c.execute("SELECT seller_id, buyer_id, product, amount, currency FROM trades WHERE trade_id = ?", (trade_id,))
            trade = c.fetchone()
            if trade:
                seller_id, buyer_id, product, amount, currency = trade
                await context.bot.send_photo(
                    chat_id=APPLICATION_GROUP,
                    photo=file_id,
                    caption=f"🧾 Yangi to‘lov cheki\n👤 Xaridor: {update.effective_user.username}\n📦 Mahsulot: {product}\n💰 Narxi: {amount} {currency}",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"confirm_check_{trade_id}"),
                         InlineKeyboardButton("❌ Rad etish", callback_data=f"reject_{trade_id}")]])
                )
                context.user_data["state"] = None
    elif state == "awaiting_payment_proof_tozavr":
        photo = update.message.photo[-1]
        amount = context.user_data.get("payment_amount", 10000)
        username = update.effective_user.username or "Username yo‘q"
        keyboard = [[InlineKeyboardButton("🟢 Tasdiqlash", callback_data=f"approve_payment_{user_id}_{amount}"),
                     InlineKeyboardButton("🔴 Ban", callback_data=f"ban_user_{user_id}")]]
        await context.bot.send_photo(
            chat_id=APPLICATION_GROUP,
            photo=photo.file_id,
            caption=f"🔔 Tozavr uchun to‘lov arizasi:\n👤 Foydalanuvchi: @{username} (ID: {user_id})\n💰 Summa: {amount} UZS",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        await update.message.reply_text("⏳ To‘lovingiz adminga yuborildi, kuting!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
        context.user_data["state"] = None

# Savdo havolasini boshqarish
async def handle_trade_url(update: Update, context: ContextTypes.DEFAULT_TYPE, trade_id):
    """Savdo havolasi orqali kirilganda ishlaydi."""
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT seller_id, product, amount, currency, status, trades_count, secret_words FROM trades JOIN users ON users.user_id = trades.seller_id WHERE trade_id = ?", (trade_id,))
        trade = c.fetchone()
        if trade:
            seller_id, product, amount, currency, status, trades_count, secret_words = trade
            c.execute("SELECT username FROM users WHERE user_id = ?", (seller_id,))
            seller_username = c.fetchone()[0] or "Noma’lum"
            if status == "tugatilgan":
                await update.message.reply_text("✅ Savdo tugatilgan.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            elif status == "davom etyabdi":
                await update.message.reply_text("⏳ Jarayonda, navbatingizni kuting.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
            else:
                keyboard = [[InlineKeyboardButton("✅ Sotib olish", callback_data=f"confirm_trade_{trade_id}")]]
                await update.message.reply_text(
                    f"🔔 Savdo ma’lumotlari:\n"
                    f"🎁 Mahsulot: {product}\n"
                    f"💸 Narx: {amount} {currency}\n"
                    f"👤 Sotuvchi: {seller_username} (Savdolar: {trades_count})\n"
                    f"🔔 Tanlang:", reply_markup=InlineKeyboardMarkup(keyboard)
                )

# /info buyrug'i
async def info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Bot haqida ma’lumot beradi."""
    await update.message.reply_text(
        "ℹ️ *Bot haqida*:\n"
        "Bu xavfsiz savdo botidir. Savdolar qonuniy bo‘lishi kerak.\n"
        "👉 /start - Botni boshlash\n"
        "👉 /panel - Panelni ochish\n"
        "👉 /stoptrade - Savdoni to‘xtatish",
        parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]])
    )

# /panel buyrug'i
async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Foydalanuvchi yoki admin panelini ochadi."""
    user_id = update.effective_user.id
    username = update.effective_user.username or ""
    if not await check_mandatory_subscription(user_id, context) and not is_admin(user_id, username):
        with sqlite3.connect("trades.db") as conn:
            c = conn.cursor()
            c.execute("SELECT channel_username FROM mandatory_channels")
            channels = c.fetchall()
        keyboard = InlineKeyboardMarkup(inline_keyboard=[])
        for channel in channels:
            keyboard.inline_keyboard.append([InlineKeyboardButton(text=f"📢 {channel[0]}", url=f"https://t.me/{channel[0][1:]}")])
        keyboard.inline_keyboard.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_subscription")])
        await update.message.reply_text(f"Botdan foydalanish uchun quyidagi kanallarga obuna bo‘ling:\n", reply_markup=keyboard)
        return
    if not is_admin(user_id, username):
        keyboard = [
            [InlineKeyboardButton("📊 Hisobim", callback_data="account")],
            [InlineKeyboardButton("✏️ Taxrirlash", callback_data="edit")],
            [InlineKeyboardButton("💰 Hisobni to‘ldirish", callback_data="top_up_balance")]
        ]
        await update.message.reply_text("🔔 Foydalanuvchi paneli:", reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        keyboard = [
            [InlineKeyboardButton("🔍 Savdoni tekshirish", callback_data="check_trade")],
            [InlineKeyboardButton("📈 Statistikalar", callback_data="stats")],
            [InlineKeyboardButton("📢 Majburiy obuna kanallari", callback_data="manage_mandatory")],
            [InlineKeyboardButton("⚙️ Bot holati", callback_data="bot_state")]
        ]
        await update.message.reply_text("🔔 Admin paneli:", reply_markup=InlineKeyboardMarkup(keyboard))

# Hisobni ko‘rsatish
async def account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Foydalanuvchi hisobini ko‘rsatadi."""
    query = update.callback_query
    user_id = query.from_user.id
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT name, phone, card, balance, trades_count FROM users WHERE user_id = ?", (user_id,))
        user = c.fetchone()
        if user:
            name, phone, card, balance, trades_count = user
            keyboard = [
                [InlineKeyboardButton("💸 Pul chiqarish", callback_data="payout")],
                [InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]
            ]
            await query.edit_message_text(
                f"📊 *Hisobingiz*\n"
                f"📝 Ism: {name}\n"
                f"📱 Telefon: {phone}\n"
                f"💳 Karta: {card}\n"
                f"💰 Balans: {balance} so‘m\n"
                f"📦 Savdolar: {trades_count}",
                parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard)
            )

# Hisobni tahrirlash
async def edit_account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Hisob ma’lumotlarini tahrirlash uchun davom ettirish."""
    query = update.callback_query
    user_id = query.from_user.id
    context.user_data["state"] = "awaiting_name_edit"
    await query.edit_message_text("✏️ Yangi ismingizni kiriting:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))

# Pul chiqarish
async def payout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Pul chiqarish arizasini boshqaradi."""
    query = update.callback_query
    user_id = query.from_user.id
    context.user_data["state"] = "awaiting_withdrawal_amount"
    await query.edit_message_text("💸 Chiqarish uchun summani kiriting (so‘m):", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))

# Hisobni to‘ldirish
async def top_up_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Hisobni to‘ldirish jarayonini boshlaydi."""
    query = update.callback_query
    user_id = query.from_user.id
    keyboard = [[InlineKeyboardButton("✅ To‘lov qildim", callback_data="payment_done")]]
    await query.edit_message_text(
        f"💳 Hisobni to‘ldirish uchun kartaga pul o‘tkazing:\n"
        f"Karta raqami: {PAYMENT_CARD}\n"
        f"Karta egasi: {PAYMENT_NAME}\n"
        f"Minimal to‘lov: 10,000 UZS\n"
        f"⚠️ Soxta cheklarga ban!",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    context.user_data["state"] = "awaiting_payment_amount"

# To‘lovni tasdiqlash
async def process_payment_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """To‘lov qilganligini tasdiqlash uchun jarayon."""
    query = update.callback_query
    await query.edit_message_text("💸 To‘lov qilgan summangizni kiriting (faqat raqam, minimal 10,000 UZS):",
                                 reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
    context.user_data["state"] = "awaiting_payment_amount"

# Savdo holatini tekshirish
async def check_trade_status(update: Update, context: ContextTypes.DEFAULT_TYPE, trade_id):
    """Savdo holatini ko‘rsatadi."""
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT seller_id, product, amount, currency, status FROM trades WHERE trade_id = ?", (trade_id,))
        trade = c.fetchone()
        if trade:
            seller_id, product, amount, currency, status = trade
            c.execute("SELECT username FROM users WHERE user_id = ?", (seller_id,))
            seller_username = c.fetchone()[0] or "Noma’lum"
            await update.message.reply_text(
                f"🔔 Savdo ma’lumotlari:\n"
                f"🎁 Mahsulot: {product}\n"
                f"💸 Narx: {amount} {currency}\n"
                f"👤 Sotuvchi: {seller_username}\n"
                f"📊 Holat: {status}",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]])
            )
        else:
            await update.message.reply_text("⚠️ Savdo topilmadi!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))

# Savdo tekshirish
async def check_trade(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin uchun savdo tekshirish."""
    query = update.callback_query
    user_id = query.from_user.id
    username = query.from_user.username or ""
    if not is_admin(user_id, username):
        return
    context.user_data["state"] = "awaiting_trade_id"
    await query.edit_message_text("🔔 Savdo ID’sini kiriting:", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="panel")]]))

# Statistikani ko‘rsatish
async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin uchun statistika."""
    query = update.callback_query
    user_id = query.from_user.id
    username = query.from_user.username or ""
    if not is_admin(user_id, username):
        return
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        user_count = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM trades WHERE status = 'tugatilgan'")
        trade_count = c.fetchone()[0]
        c.execute("SELECT SUM(amount) FROM trades WHERE status = 'tugatilgan'")
        total_amount = c.fetchone()[0] or 0
        await query.edit_message_text(
            f"📊 *Statistika*\n"
            f"👥 Obunachilar: {user_count}\n"
            f"📦 Savdolar: {trade_count}\n"
            f"💰 Jami aylanma: {total_amount:,} so‘m",
            parse_mode="Markdown", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="panel")]])
        )

# Savdoni to‘xtatish
async def stop_trade(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Savdoni noqonuniy deb belgilash."""
    trade_id = context.args[0] if context.args else None
    if trade_id:
        with sqlite3.connect("trades.db") as conn:
            c = conn.cursor()
            c.execute("UPDATE trades SET status = 'noqonuniy' WHERE trade_id = ?", (trade_id,))
            conn.commit()
        user_id = update.effective_user.id
        await update.message.reply_text("⚠️ Savdo noqonuniy. Admin bilan bog‘laning: @ceo_americo", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))
        await context.bot.send_message(APPLICATION_GROUP, f"⚠️ Savdo ID: {trade_id} noqonuniy. Admin: @ceo_americo")
        c.execute("SELECT seller_id, buyer_id FROM trades WHERE trade_id = ?", (trade_id,))
        ids = c.fetchone()
        if ids:
            seller_id, buyer_id = ids
            if seller_id: await context.bot.send_message(seller_id, "⚠️ Savdo noqonuniy. Admin bilan bog‘laning: @ceo_americo")
            if buyer_id: await context.bot.send_message(buyer_id, "⚠️ Savdo noqonuniy. Admin bilan bog‘laning: @ceo_americo")

# Majburiy obuna kanallarini boshqarish
async def manage_mandatory_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin uchun majburiy obuna kanallarini boshqarish."""
    query = update.callback_query
    user_id = query.from_user.id
    if not is_admin(user_id, query.from_user.username):
        return
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT channel_username FROM mandatory_channels")
        channels = c.fetchall()
    keyboard = [
        [InlineKeyboardButton("➕ Kanal qo‘shish", callback_data="add_mandatory_channel")],
        [InlineKeyboardButton("⬅️ Ortga", callback_data="panel")]
    ]
    response = "📢 Majburiy kanallar:\n" + "\n".join([f"{ch[0]}" for ch in channels]) if channels else "⚠️ Kanallar yo‘q!"
    await query.edit_message_text(response, reply_markup=InlineKeyboardMarkup(keyboard))

async def add_mandatory_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Yangi majburiy kanal qo‘shish."""
    query = update.callback_query
    user_id = query.from_user.id
    if not is_admin(user_id, query.from_user.username):
        return
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM mandatory_channels")
        count = c.fetchone()[0]
    if count >= 5:
        await query.edit_message_text("⚠️ Maksimal 5 ta kanalga ruxsat!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="manage_mandatory")]]))
        return
    await query.edit_message_text("📢 Kanal username’ini kiriting (masalan, @KanalNomi). Botni admin qiling!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="manage_mandatory")]]))
    context.user_data["state"] = "awaiting_mandatory_channel"

# Bot holatini sozlash
async def bot_state_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Bot holatini ko‘rsatish va o‘zgartirish."""
    query = update.callback_query
    user_id = query.from_user.id
    if not is_admin(user_id, query.from_user.username):
        return
    state = get_bot_state()
    status = "🟢 Aktiv" if state == "1" else "🔴 O‘chirilgan"
    keyboard = [
        [InlineKeyboardButton("🟢 Yoqish", callback_data="set_bot_active"),
         InlineKeyboardButton("🔴 O‘chirish", callback_data="set_bot_off")],
        [InlineKeyboardButton("⬅️ Ortga", callback_data="panel")]
    ]
    await query.edit_message_text(f"⚙️ Bot holati: {status}", reply_markup=InlineKeyboardMarkup(keyboard))

async def set_bot_state(update: Update, context: ContextTypes.DEFAULT_TYPE, new_state: str):
    """Bot holatini o‘zgartirish."""
    query = update.callback_query
    user_id = query.from_user.id
    if not is_admin(user_id, query.from_user.username):
        return
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("UPDATE settings SET value = ? WHERE key = 'bot_enabled'", (new_state,))
        conn.commit()
    status = "🟢 Aktiv" if new_state == "1" else "🔴 O‘chirilgan"
    await query.edit_message_text(f"✅ Bot holati: {status}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="panel")]]))

# Savdoni tasdiqlash
async def confirm_trade(update: Update, context: ContextTypes.DEFAULT_TYPE, trade_id):
    user_id = update.effective_user.id
    with sqlite3.connect("trades.db") as conn:
        c = conn.cursor()
        c.execute("UPDATE trades SET buyer_id = ?, status = 'davom etyabdi' WHERE trade_id = ?", (user_id, trade_id))
        conn.commit()
        c.execute("SELECT seller_id, product, amount, currency FROM trades WHERE trade_id = ?", (trade_id,))
        seller_id, product, amount, currency = c.fetchone()
        await context.bot.send_message(
            APPLICATION_GROUP,
            f"🔔 Yangi xarid:\n👤 Xaridor: {update.effective_user.username} (ID: {user_id})\n📦 Mahsulot: {product}\n💸 Narx: {amount} {currency}\n📋 Trade ID: {trade_id}",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📸 Chekni tekshirish", callback_data=f"send_check_{trade_id}")]])
        )
        await update.message.reply_text("⏳ Xarid jarayonida, chekni yuboring yoki kuting!", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ortga", callback_data="main_menu")]]))

# Asosiy funksiya
def main():
    """Botni ishga tushiradi."""
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("info", info))
    app.add_handler(CommandHandler("panel", panel))
    app.add_handler(CommandHandler("stoptrade", stop_trade))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(CallbackQueryHandler(button_callback))
    app.run_polling()

if __name__ == "__main__":
    main()
