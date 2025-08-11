import os
import json
import asyncio
import random
import sys
from typing import List, Dict, Any
from dotenv import load_dotenv
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
    ConversationHandler,
    CallbackQueryHandler,
)
from loguru import logger
from apify_client import ApifyClientAsync
from google.generativeai import configure, GenerativeModel

logger.add(sys.stdout, format="{time} {level} {message}", level="DEBUG")

# Load environment variables
load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
APIFY_TOKEN = os.getenv("APIFY_TOKEN")
GOOGLE_GEMINI_API_KEY = os.getenv("GOOGLE_GEMINI_API_KEY")

# Configure Google Gemini API
configure(api_key=GOOGLE_GEMINI_API_KEY)
gemini_model = GenerativeModel("gemini-1.5-flash")

# Files
DATA_FILE = "data.json"
USERS_FILE = "users.json"

# Channel ID
CHANNEL_ID = -1002563323780

# States for ConversationHandler
CATEGORY, CITY, AMOUNT = range(3)
CHANGE_INPUT = 0

# Default template
DEFAULT_TEMPLATE = ""

# List of categories and cities for /auto command
DEFAULT_CATEGORIES = [
    "Салон красоты",
    "Барбершоп",
    "Маникюрный салон",
    "Студия бровей",
    "Йога-студия",
    "Фотостудия",
    "Видеосъёмка",
    "Психолог",
    "Логопед",
    "Медицинский массаж",
    "Остеопат",
    "Цветочный магазин",
    "Языковая школа",
    "Репетитор",
    "Школа танцев",
    "Ивент-агентство (организация праздников)",
    "Квест-комната",
    "Ведущий мероприятий",
    "Частный преподаватель",
    "Визажист",
    "Стилист",
    "Гостиница",
    "Гостевой дом",
    "Хостел",
    "Частный сантехник",
    "Частный электрик",
    "Шаурма",
    "Стрит-фуд",
    "Студия дизайна интерьеров",
    "Тату-салон"
]
DEFAULT_CITIES = [
    "Москва", "Санкт-Петербург", "Новосибирск", "Екатеринбург", "Казань",
    "Нижний Новгород", "Челябинск", "Самара", "Омск", "Ростов-на-Дону",
    "Уфа", "Красноярск", "Воронеж", "Пермь", "Волгоград"
]

# Test accounts
TEST_ACCOUNTS = ['nofumezz', 'romankr430']

# Admin ID for test mode
ADMIN_ID = 1008385559

# Initialize files
def init_files():
    if not os.path.exists(DATA_FILE):
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump([], f)
    if not os.path.exists(USERS_FILE):
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump({}, f)

# Load users data
def load_users() -> Dict:
    try:
        with open(USERS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

# Save users data
def save_users(users: Dict):
    with open(USERS_FILE, "w", encoding="utf-8") as f:
        json.dump(users, f, ensure_ascii=False, indent=2)

# Get user data
def get_user_data(user_id: int) -> Dict:
    users = load_users()
    default = {
        'sessionid': None,
        'template': DEFAULT_TEMPLATE,
        'categories': DEFAULT_CATEGORIES.copy(),
        'cities': DEFAULT_CITIES.copy()
    }
    if user_id == ADMIN_ID:
        default['test_mode'] = False
    user_str = str(user_id)
    if user_str not in users:
        users[user_str] = default.copy()
        save_users(users)
        return users[user_str]
    else:
        user_data = users[user_str]
        changed = False
        for k, v in default.items():
            if k not in user_data:
                user_data[k] = v
                changed = True
        if changed:
            save_users(users)
        if user_id != ADMIN_ID and 'test_mode' in user_data:
            del user_data['test_mode']
            changed = True
        if changed:
            save_users(users)
        return user_data

# Save user data
def save_user_data(user_id: int, key: str, value: Any):
    users = load_users()
    user_str = str(user_id)
    if user_str not in users:
        users[user_str] = {}
    users[user_str][key] = value
    save_users(users)

# Read sent usernames
def read_sent_usernames() -> set:
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {entry["username"].lower() for entry in data}
    except (FileNotFoundError, json.JSONDecodeError):
        return set()

# Append to data file
async def append_to_data_file(username: str, message: str):
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = []

    data.append({"username": username, "message": message})
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# Check subscription
async def is_subscribed(bot, user_id):
    try:
        member = await bot.get_chat_member(CHANNEL_ID, user_id)
        return member.status in ('member', 'administrator', 'creator')
    except Exception as e:
        logger.error(f"Error checking subscription for user {user_id}: {e}")
        return False

# Run Apify Instagram Scraper
async def run_instagram_scraper(search_query: str, max_results: int) -> List[Dict]:
    logger.debug(f"Running Instagram scraper for query: {search_query}, max_results: {max_results}")
    client = ApifyClientAsync(APIFY_TOKEN)
    run_input = {
        "search": search_query,
        "searchType": "user",
        "searchLimit": max_results,
        "resultsType": "details"
    }
    try:
        run = await client.actor("apify/instagram-scraper").call(run_input=run_input)
        profiles = []
        async for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            profiles.append(item)
        for profile in profiles:
            if "username" in profile:
                profile["url"] = f"https://www.instagram.com/{profile['username']}/"
        logger.info(f"Found {len(profiles)} profiles")
        return profiles
    except Exception as e:
        logger.error(f"Error in Instagram Scraper: {e}")
        return []

# Send Instagram DM using Apify
async def send_instagram_dm(recipient: str, message: str, sessionid: str):
    logger.debug(f"Sending DM to {recipient}")
    client = ApifyClientAsync(APIFY_TOKEN)
    run_input = {
        "sessionid": sessionid,
        "target_usernames": [recipient],
        "message": message,
        "delay_between_messages": 5,
        "proxy": {
            "useApifyProxy": True,
            "apifyProxyGroups": ["RESIDENTIAL"]
        },
        "max_users": 0
    }
    try:
        await client.actor("deepanshusharm/instagram-dms-automation").call(run_input=run_input)
        logger.info(f"DM sent to {recipient}")
        return True
    except Exception as e:
        logger.error(f"Error sending Instagram DM to {recipient}: {e}")
        return False

# Generate personalized messages
async def generate_personalized_messages(profiles: List[Dict], theme: str, user_template: str) -> tuple[
    List[str], List[Dict]]:
    logger.debug(f"Generating personalized messages for {len(profiles)} profiles, theme: {theme}")
    messages = []
    suitable_profiles = []
    for profile in profiles:
        prompt_template = f"""
ПЕРСОНАЛИЗИРУЙ ЭТО ПРИВЕТСТВЕННОЕ СООБЩЕНИЕ ДЛЯ аккаунта НО СИЛЬНО НЕ МЕНЯЙ, меняй только в тех местах где написано в скобочках - (тут можешь написать для какого бизнеса в зависимости от того что у человека написано в аккаунте)
каждое сообщение обрамляй линией -------------------------------.
Проверяй чтобы аккаунты подходили под тематику {theme}
(Игнорируй над  пись /send и цифру). если аккаунт не подошел под тематику, просто не пиши ему запрос, не пиши в ответе то что он не подходит а просто полностью проигнорируй, твой ответ должен содержать сообщения по шаблону разделенные линией ----------- и больше ничего, вообще никаких символов, это ОЧЕНЬ ВАЖНО!!! ТОЛЬКО СООБЩЕНИЯ И РАЗДЕЛИТЕЛЬНЫЕ ЛИНИИ, вот так: 
-------------------------------
(сообщение аккаунту)
-------------------------------
Нужно, чтобы сообщение было персонализировано по делу, без лишнего, НО В ЦЕЛОМ ШАБЛОН ДОЛЖЕН БЫТЬ ТАКОЙ:
"{user_template}"

Итоговые текста можешь писать через /n.
вот нужная информация для обработки:
==================== [Account] ====================

Username: {profile.get('username', 'N/A').replace('_', '\\_')}
Full Name: {profile.get('fullName', 'N/A').replace('_', '\\_')}
Biography: {profile.get('biography', 'N/A')}
URL: {profile.get('url', 'N/A')}
Followers: {profile.get('followersCount', 0)}
Follows: {profile.get('followsCount', 0)}
Posts Count: {profile.get('postsCount', 0)}
Verified: {profile.get('verified', False)}
Business Account: {profile.get('isBusinessAccount', False)}
Business Category: {profile.get('businessCategoryName', 'N/A')}
Business Address: {profile.get('businessAddress', 'N/A')}
Recently Joined: {profile.get('joinedRecently', False)}
"""
        try:
            response = gemini_model.generate_content(prompt_template)
            msgs = response.text.strip().split("-------------------------------")
            msg = [m.strip() for m in msgs if m.strip()]
            if msg:
                messages.append(msg[0])
                suitable_profiles.append(profile)
        except Exception as e:
            logger.error(f"Error in Gemini API for profile {profile.get('username')}: {e}")
    logger.info(f"Generated {len(messages)} messages")
    return messages, suitable_profiles

# Analyze profiles
async def analyze_profiles(profiles: List[Dict], theme: str, user_template: str) -> List[str]:
    logger.debug(f"Analyzing {len(profiles)} profiles, theme: {theme}")
    prompt_template = f"""
Ты — помощник, анализирующий Instagram-аккаунты.
Твоя задача — оценить, подходит ли каждый аккаунт под тематику {theme} на основе следующего шаблона сообщения для персонализации:
"{user_template}"
Если аккаунт подходит — верни ✅ Подходит: YES и объясни почему. Если нет — ❌Подходит: NO с краткой причиной.
Добавь краткий анализ, основываясь на полученной информации.
Также добавь персонализированное предложение для начала переписки, если подходит.
Используй строго этот шаблон и ничего лишнего не пиши:

-------------------------------
✅ Подходит: YES / NO

👤 Имя: [Full Name]
🔗 Instagram: https://instagram.com/[username]
🏷️ Категория: [businessCategoryName]

🧠 Причина: [пояснение]
📊 Анализ: [анализ]

💬 Диалог-начало (если подходит):
"[Текст]"
-------------------------------
вот нужная информация для обработки:
{''.join([f"""
==================== [Account {i + 1}] ====================

Username: {profile.get('username', 'N/A').replace('_', '\\_')}
Full Name: {profile.get('fullName', 'N/A').replace('_', '\\_')}
Biography: {profile.get('biography', 'N/A')}
URL: {profile.get('url', 'N/A')}
Followers: {profile.get('followersCount', 0)}
Follows: {profile.get('followsCount', 0)}
Posts Count: {profile.get('postsCount', 0)}
Verified: {profile.get('verified', False)}
Business Account: {profile.get('isBusinessAccount', False)}
Business Category: {profile.get('businessCategoryName', 'N/A')}
Business Address: {profile.get('businessAddress', 'N/A')}
Recently Joined: {profile.get('joinedRecently', False)}
""" for i, profile in enumerate(profiles)])}
"""
    try:
        response = gemini_model.generate_content(prompt_template)
        analyses = response.text.strip().split("-------------------------------")
        ans = [analysis.strip() for analysis in analyses if analysis.strip()]
        logger.info(f"Analyzed {len(ans)} profiles")
        return ans
    except Exception as e:
        logger.error(f"Error in Gemini API: {e}")
        return []

# Generate random params
async def generate_random_params(user_data: Dict) -> Dict[str, str]:
    logger.debug("Generating random params")
    category = random.choice(user_data['categories'])
    city = random.choice(user_data['cities'])
    amount = str(random.randint(1, 9))
    logger.info(f"Generated params: {category}, {city}, {amount}")
    return {"category": category, "city": city, "amount": amount}

def escape_md(text: str) -> str:
    special_chars = r"_*[]()~`>#+-=|{}.!"
    for char in special_chars:
        text = text.replace(char, f"\\{char}")
    return text

# Process search
async def process_search(category: str, city: str, amount: int, update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.debug(f"Processing search: {category} {city} {amount}")
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"🌟 *Тип бизнеса и город:* {escape_md(category)} {escape_md(city)}\n📊 *Количество:* {amount}\n\nНачинаем поиск\\.\\.\\. 🔎",
        parse_mode="MarkdownV2"
    )
    await asyncio.sleep(10)
    search_query = f"{category} {city}"
    profiles = await run_instagram_scraper(search_query, amount)
    if not profiles:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="🚫 *Нет найденных ссылок на Instagram\\.*",
            parse_mode="MarkdownV2"
        )
        return [], []

    usernames = [p.get("username", "") for p in profiles]
    urls = [p.get("url", "") for p in profiles]

    sent_usernames = read_sent_usernames()
    new_profiles = [p for p in profiles if p.get("username", "").lower() not in sent_usernames]
    skipped_due_to_base = [p.get("username", "") for p in profiles if p.get("username", "").lower() in sent_usernames]

    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=f"👀 *Аккаунтов найдено \\- {len(urls)}:*\n\n" + "\n".join(
            [f"• {escape_md(url)}" for url in urls if url]) + "\n\n📊 *Начинаю анализ\\.\\.\\.*",
        parse_mode="MarkdownV2"
    )

    return new_profiles, skipped_due_to_base

# Keyboard
main_keyboard = ReplyKeyboardMarkup([
    [KeyboardButton('⚙️Настройки'), KeyboardButton('⁉️Помощь')]
], resize_keyboard=True)

# Start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    logger.info(f"User {user_id} started the bot")
    if await is_subscribed(context.bot, user_id):
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="*🚀 Добро пожаловать в Insta Parser\\!* \n\n"
                 "Используйте команды:\n"
                 "🔍 /find \\- найти аккаунты\n"
                 "✉️ /send \\- отправить сообщения\n"
                 "🎲 /auto \\- случайный поиск и отправка\n\n"
                 "Настройте бота через кнопки ниже 👇",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
    else:
        text = "Вы не являетесь участником закрытого канала\\. Пожалуйста, оплатите подписку по кнопке ниже\\."
        inline_keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("Оплатить подписку", url="https://t.me/tribute/app?startapp=ep_8y4EvIA5tds8KcWbE8DWFCCou6TqWlJ9CG1uomODqhJ9EnRMNh")],
            [InlineKeyboardButton("Проверить подписку", callback_data='check_subscription')]
        ])
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=text,
            parse_mode="MarkdownV2",
            reply_markup=inline_keyboard
        )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id
    logger.debug(f"User {user_id} sent message: {text}")
    if text == '⁉️Помощь':
        await help_command(update, context)
    elif text == '⚙️Настройки':
        await settings(update, context)
    else:
        await update.message.reply_text(
            "Пожалуйста, используйте команды или кнопки для взаимодействия с ботом\\.",
            reply_markup=main_keyboard
        )

# Help
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_subscribed(context.bot, user_id):
        await update.message.reply_text("Доступ запрещен\\. Нажмите /start для проверки подписки\\.", parse_mode="MarkdownV2")
        return
    logger.debug(f"User {user_id} requested help")
    await update.message.reply_text(
        "*❓ Помощь*\n\n"
        "📞В случае проблем обращайтесь к *\\@CasaSupport* \n\n"
        "*Полезные советы:*\n"
        "\\- Убедитесь, что ваш *SessionID* актуален \\(проверьте в настройках\\)\\.\n"
        "\\- Используйте *тестовый режим* для проверки отправки сообщений\\.\n"
        "\\- Если бот не отвечает, попробуйте команду /start\\.",
        parse_mode="MarkdownV2",
        reply_markup=main_keyboard
    )

# Settings
async def settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_subscribed(context.bot, user_id):
        await update.message.reply_text("Доступ запрещен\\. Нажмите /start для проверки подписки\\.", parse_mode="MarkdownV2")
        return
    logger.debug(f"User {user_id} opened settings")
    buttons = [
        [InlineKeyboardButton("📝 Шаблон сообщения", callback_data='template')],
        [InlineKeyboardButton("🔑 SessionID", callback_data='sessionid')],
        [InlineKeyboardButton("🏷️ Категории", callback_data='categories')],
        [InlineKeyboardButton("🏙️ Города", callback_data='cities')]
    ]
    if user_id == ADMIN_ID:
        buttons.append([InlineKeyboardButton("🧪 Тестовый режим", callback_data='test_mode')])
    inline_keyboard = InlineKeyboardMarkup(buttons)
    await update.message.reply_text(
        "*⚙️ Настройки*\n\nВыберите опцию для просмотра или изменения:",
        parse_mode="MarkdownV2",
        reply_markup=inline_keyboard
    )

# Callback for inline buttons
async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data
    logger.debug(f"User {user_id} clicked callback: {data}")
    if data == 'check_subscription':
        if await is_subscribed(context.bot, user_id):
            await query.edit_message_text("*Подписка оплачена\\! Доступ открыт\\!*", parse_mode="MarkdownV2")
            await context.bot.send_message(
                chat_id=query.message.chat_id,
                text="*🚀 Добро пожаловать в Insta Parser\\!* \n\n"
                     "Используйте команды:\n"
                     "🔍 /find \\- найти аккаунты\n"
                     "✉️ /send \\- отправить сообщения\n"
                     "🎲 /auto \\- случайный поиск и отправка\n\n"
                     "Настройте бота через кнопки ниже 👇",
                parse_mode="MarkdownV2",
                reply_markup=main_keyboard
            )
        else:
            await query.edit_message_text("*Подписка не оплачена\\. Нажмите /start для повторной проверки\\.*", parse_mode="MarkdownV2")
        return
    user_data = get_user_data(user_id)
    try:
        if data == 'template':
            current = user_data['template'] or "Не установлен"
            change_keyboard = ReplyKeyboardMarkup([[KeyboardButton('Изменить Шаблон')]], resize_keyboard=True)
            await query.message.reply_text(
                f"*📝 Текущий шаблон сообщения:*\n```\n{escape_md(current)}\n```\n\n"
                f"Нажмите кнопку ниже, чтобы изменить\\.",
                parse_mode="MarkdownV2",
                reply_markup=change_keyboard
            )
        elif data == 'sessionid':
            current = user_data['sessionid'] or "Не установлен"
            change_keyboard = ReplyKeyboardMarkup([[KeyboardButton('Изменить SessionID')]], resize_keyboard=True)
            await query.message.reply_text(
                f"*🔑 Текущий SessionID:*\n`{escape_md(current)}`\n\n"
                f"Нажмите кнопку ниже, чтобы изменить\\.",
                parse_mode="MarkdownV2",
                reply_markup=change_keyboard
            )
        elif data == 'categories':
            current = ", ".join(user_data['categories']) or "Не установлены"
            change_keyboard = ReplyKeyboardMarkup([[KeyboardButton('Изменить Категории')]], resize_keyboard=True)
            await query.message.reply_text(
                f"*🏷️ Текущие категории:*\n{escape_md(current)}\n\n"
                f"Нажмите кнопку ниже, чтобы изменить \\(введите через запятую\\)\\.",
                parse_mode="MarkdownV2",
                reply_markup=change_keyboard
            )
        elif data == 'cities':
            current = ", ".join(user_data['cities']) or "Не установлены"
            change_keyboard = ReplyKeyboardMarkup([[KeyboardButton('Изменить Города')]], resize_keyboard=True)
            await query.message.reply_text(
                f"*🏙️ Текущие города:*\n{escape_md(current)}\n\n"
                f"Нажмите кнопку ниже, чтобы изменить \\(введите через запятую\\)\\.",
                parse_mode="MarkdownV2",
                reply_markup=change_keyboard
            )
        elif data == 'test_mode' and user_id == ADMIN_ID:
            current = user_data['test_mode']
            new_mode = not current
            save_user_data(user_id, 'test_mode', new_mode)
            status = "включен 🟢" if new_mode else "выключен 🔴"
            await query.message.reply_text(
                f"*🧪 Тестовый режим: {status}*\n\n"
                f"В тестовом режиме сообщения отправляются только на @nofumezz и @romankr430 для проверки\\.",
                parse_mode="MarkdownV2"
            )
    except Exception as e:
        logger.error(f"Error in button_callback for {data}: {e}")
        await query.message.reply_text(
            "*❌ Произошла ошибка в настройках\\. Попробуйте снова или обратитесь к @CasaSupport*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )

# Change entry
async def change_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    parts = text.split(' ')
    if len(parts) < 2:
        return
    key_str = parts[1].lower()
    if key_str == 'шаблон':
        key = 'template'
    elif key_str == 'sessionid':
        key = 'sessionid'
    elif key_str == 'категории':
        key = 'categories'
    elif key_str == 'города':
        key = 'cities'
    else:
        return
    context.user_data['change_key'] = key
    logger.debug(f"User {update.effective_user.id} starting to change {key}")
    display_key = 'Шаблон' if key == 'template' else 'SessionID' if key == 'sessionid' else 'Категории' if key == 'categories' else 'Города' if key == 'cities' else key.capitalize()
    await update.message.reply_text(
        f"Введите новый *{display_key}*:",
        parse_mode="MarkdownV2",
        reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
    )
    return CHANGE_INPUT

# Change input
async def change_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text == 'Отмена':
        await update.message.reply_text(
            "*🚫 Изменение отменено*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return ConversationHandler.END
    value = text
    key = context.user_data.get('change_key')
    user_id = update.effective_user.id
    if key in ['categories', 'cities']:
        value = [item.strip() for item in value.split(',') if item.strip()]
    save_user_data(user_id, key, value)
    logger.info(f"User {user_id} updated {key}")
    await update.message.reply_text(
        f"*{escape_md(key.capitalize())} успешно обновлен\\!* ✅",
        parse_mode="MarkdownV2",
        reply_markup=main_keyboard
    )
    return ConversationHandler.END

# Find conversation
async def find_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_subscribed(context.bot, user_id):
        await update.message.reply_text("*Доступ запрещен\\. Нажмите /start для проверки подписки\\.*", parse_mode="MarkdownV2")
        return
    logger.info(f"User {user_id} started /find")
    user_data = get_user_data(user_id)
    template = user_data['template']
    if len(context.args) >= 3:
        category = " ".join(context.args[:-2])
        city = context.args[-2]
        try:
            amount = int(context.args[-1])
            if amount < 1 or amount > 9:
                raise ValueError
        except ValueError:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="*❌ Количество должно быть числом от 1 до 9*",
                parse_mode="MarkdownV2"
            )
            return
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="*✅ Режим Find активирован*",
            parse_mode="MarkdownV2"
        )
        new_profiles, skipped_due_to_base = await process_search(category, city, amount, update, context)
        if not new_profiles:
            return
        analyses = await analyze_profiles(new_profiles, category, template)
        for analysis in analyses:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text=analysis,
                parse_mode="HTML"
            )
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="*Закончили\\!* 🎉",
            parse_mode="MarkdownV2"
        )
    else:
        await update.message.reply_text(
            "*🔍 Введите категорию для поиска:*",
            parse_mode="MarkdownV2",
            reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
        )
        return CATEGORY

async def find_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text == 'Отмена':
        await update.message.reply_text(
            "*🚫 Операция отменена*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return ConversationHandler.END
    context.user_data['category'] = text
    logger.debug(f"User {update.effective_user.id} entered category: {text}")
    await update.message.reply_text(
        "*🏙️ Введите город для поиска:*",
        parse_mode="MarkdownV2",
        reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
    )
    return CITY

async def find_city(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text == 'Отмена':
        await update.message.reply_text(
            "*🚫 Операция отменена*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return ConversationHandler.END
    context.user_data['city'] = text
    logger.debug(f"User {update.effective_user.id} entered city: {text}")
    await update.message.reply_text(
        "*🔢 Введите количество для поиска \\(1\\-9\\):*",
        parse_mode="MarkdownV2",
        reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
    )
    return AMOUNT

async def find_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text == 'Отмена':
        await update.message.reply_text(
            "*🚫 Операция отменена*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return ConversationHandler.END
    try:
        amount = int(text)
        if not 1 <= amount <= 9:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "*❌ Количество должно быть числом от 1 до 9*",
            parse_mode="MarkdownV2",
            reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
        )
        return AMOUNT
    category = context.user_data['category']
    city = context.user_data['city']
    logger.debug(f"User {update.effective_user.id} entered amount: {amount}")
    user_data = get_user_data(update.effective_user.id)
    template = user_data['template']
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*✅ Режим Find активирован*",
        parse_mode="MarkdownV2"
    )
    new_profiles, skipped_due_to_base = await process_search(category, city, amount, update, context)
    if not new_profiles:
        return ConversationHandler.END
    analyses = await analyze_profiles(new_profiles, category, template)
    for analysis in analyses:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=analysis,
            parse_mode="HTML"
        )
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*Закончили\\!* 🎉",
        parse_mode="MarkdownV2"
    )
    return ConversationHandler.END

# Send conversation
async def send_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_subscribed(context.bot, user_id):
        await update.message.reply_text("*Доступ запрещен\\. Нажмите /start для проверки подписки\\.*", parse_mode="MarkdownV2")
        return
    logger.info(f"User {user_id} started /send")
    if len(context.args) >= 3:
        category = " ".join(context.args[:-2])
        city = context.args[-2]
        try:
            amount = int(context.args[-1])
            if amount < 1 or amount > 9:
                raise ValueError
        except ValueError:
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text="*❌ Количество должно быть числом от 1 до 9*",
                parse_mode="MarkdownV2"
            )
            return
        await send_with_args(update, context, category, city, amount)
    else:
        await update.message.reply_text(
            "*🔍 Введите категорию для поиска:*",
            parse_mode="MarkdownV2",
            reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
        )
        return CATEGORY

async def send_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text == 'Отмена':
        await update.message.reply_text(
            "*🚫 Операция отменена*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return ConversationHandler.END
    context.user_data['category'] = text
    logger.debug(f"User {update.effective_user.id} entered category: {text}")
    await update.message.reply_text(
        "*🏙️ Введите город для поиска:*",
        parse_mode="MarkdownV2",
        reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
    )
    return CITY

async def send_city(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text == 'Отмена':
        await update.message.reply_text(
            "*🚫 Операция отменена*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return ConversationHandler.END
    context.user_data['city'] = text
    logger.debug(f"User {update.effective_user.id} entered city: {text}")
    await update.message.reply_text(
        "*🔢 Введите количество для поиска \\(1\\-9\\):*",
        parse_mode="MarkdownV2",
        reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
    )
    return AMOUNT

async def send_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text == 'Отмена':
        await update.message.reply_text(
            "*🚫 Операция отменена*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return ConversationHandler.END
    try:
        amount = int(text)
        if not 1 <= amount <= 9:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "*❌ Количество должно быть числом от 1 до 9*",
            parse_mode="MarkdownV2",
            reply_markup=ReplyKeyboardMarkup([[KeyboardButton('Отмена')]], resize_keyboard=True)
        )
        return AMOUNT
    category = context.user_data['category']
    city = context.user_data['city']
    logger.debug(f"User {update.effective_user.id} entered amount: {amount}")
    await send_with_args(update, context, category, city, amount)
    return ConversationHandler.END

async def send_with_args(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str, city: str, amount: int):
    user_id = update.effective_user.id
    user_data = get_user_data(user_id)
    sessionid = user_data['sessionid']
    template = user_data['template']
    test_mode = user_data.get('test_mode', False) if user_id == ADMIN_ID else False
    if not sessionid:
        await update.message.reply_text(
            "*🚫 Пожалуйста, настройте SessionID в настройках ⚙️*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*✅ Режим Send активирован*",
        parse_mode="MarkdownV2"
    )
    new_profiles, skipped_due_to_base = await process_search(category, city, amount, update, context)
    if not new_profiles and not test_mode:
        return
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*✍️ Готовлю рассылку\\.\\.\\.*",
        parse_mode="MarkdownV2"
    )
    messages, suitable_profiles = await generate_personalized_messages(new_profiles, category, template) if not test_mode else ([template] * min(amount, len(TEST_ACCOUNTS)), [])
    skipped_due_to_nn = [p.get("username", "") for p in new_profiles if p not in suitable_profiles]
    usernames = [p.get("username") for p in suitable_profiles] if not test_mode else TEST_ACCOUNTS[:len(messages)]
    if skipped_due_to_base:
        base_text = "\n".join([f"@{escape_md(u)} - уже есть в базе отписанных аккаунтов" for u in skipped_due_to_base if u])
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"*Отсеяны аккаунты:*\n{base_text}",
            parse_mode="MarkdownV2"
        )
    if skipped_due_to_nn:
        nn_text = "\n".join([f"@{escape_md(u)} - нейросеть посчитала что аккаунт не подходит для ваших задач основываясь на вашем шаблоне" for u in skipped_due_to_nn if u])
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"*Отсеяны аккаунты:*\n{nn_text}",
            parse_mode="MarkdownV2"
        )
    if test_mode:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="*🧪 Тестовый режим: отправка на @nofumezz и @romankr430*",
            parse_mode="MarkdownV2"
        )
    for i, message in enumerate(messages):
        username = usernames[i]
        success = await send_instagram_dm(username, message, sessionid)
        if not test_mode:
            await append_to_data_file(username, message)
        status = "*✅ Сообщение выслано\\!*" if success else "*❌ Ошибка при отправке*"
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"{status} \\(\\@{escape_md(username)}\\)",
            parse_mode="MarkdownV2"
        )
        await asyncio.sleep(1)
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*Закончили\\!* 🎉",
        parse_mode="MarkdownV2"
    )

# Auto
async def auto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_subscribed(context.bot, user_id):
        await update.message.reply_text("*Доступ запрещен\\. Нажмите /start для проверки подписки\\.*", parse_mode="MarkdownV2")
        return
    logger.info(f"User {user_id} started /auto")
    user_data = get_user_data(user_id)
    sessionid = user_data['sessionid']
    template = user_data['template']
    test_mode = user_data.get('test_mode', False) if user_id == ADMIN_ID else False
    if not sessionid:
        await update.message.reply_text(
            "*🚫 Пожалуйста, настройте SessionID в настройках ⚙️*",
            parse_mode="MarkdownV2",
            reply_markup=main_keyboard
        )
        return
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*✅ Режим Auto активирован* 🎲",
        parse_mode="MarkdownV2"
    )
    params = await generate_random_params(user_data)
    category, city, amount = params["category"], params["city"], int(params["amount"])
    new_profiles, skipped_due_to_base = await process_search(category, city, amount, update, context)
    if not new_profiles and not test_mode:
        return
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*✍️ Готовлю рассылку\\.\\.\\.*",
        parse_mode="MarkdownV2"
    )
    messages, suitable_profiles = await generate_personalized_messages(new_profiles, category, template) if not test_mode else ([template] * min(amount, len(TEST_ACCOUNTS)), [])
    skipped_due_to_nn = [p.get("username", "") for p in new_profiles if p not in suitable_profiles]
    usernames = [p.get("username") for p in suitable_profiles] if not test_mode else TEST_ACCOUNTS[:len(messages)]
    if skipped_due_to_base:
        base_text = "\n".join([f"@{escape_md(u)} - уже есть в базе отписанных аккаунтов" for u in skipped_due_to_base if u])
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"*Отсеяны аккаунты:*\n{base_text}",
            parse_mode="MarkdownV2"
        )
    if skipped_due_to_nn:
        nn_text = "\n".join([f"@{escape_md(u)} - нейросеть посчитала что аккаунт не подходит для ваших задач основываясь на вашем шаблоне" for u in skipped_due_to_nn if u])
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"*Отсеяны аккаунты:*\n{nn_text}",
            parse_mode="MarkdownV2"
        )
    if test_mode:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="*🧪 Тестовый режим: отправка на @nofumezz и @romankr430*",
            parse_mode="MarkdownV2"
        )
    for i, message in enumerate(messages):
        username = usernames[i]
        success = await send_instagram_dm(username, message, sessionid)
        if not test_mode:
            await append_to_data_file(username, message)
        status = "*✅ Сообщение выслано\\!*" if success else "*❌ Ошибка при отправке*"
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"{status} \\(\\@{escape_md(username)}\\)",
            parse_mode="MarkdownV2"
        )
        await asyncio.sleep(1)
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*Закончили\\!* 🎉",
        parse_mode="MarkdownV2"
    )

# Cancel
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.info(f"User {update.effective_user.id} canceled operation")
    await update.message.reply_text(
        "*🚫 Операция отменена*",
        parse_mode="MarkdownV2",
        reply_markup=main_keyboard
    )
    return ConversationHandler.END

# Error handler
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Error occurred: {context.error}")
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="*❌ Произошла ошибка\\. Попробуйте снова или обратитесь к @CasaSupport*",
        parse_mode="MarkdownV2",
        reply_markup=main_keyboard
    )

def main():
    init_files()
    application = Application.builder().token(TELEGRAM_TOKEN).build()

    # Command handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("settings", settings))

    # Change conversation
    change_conv = ConversationHandler(
        entry_points=[MessageHandler(filters.Regex('^Изменить'), change_entry)],
        states={
            CHANGE_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, change_input)],
        },
        fallbacks=[CommandHandler("cancel", cancel), MessageHandler(filters.COMMAND, cancel)],
        allow_reentry=True
    )
    application.add_handler(change_conv)

    # Find conversation
    find_conv = ConversationHandler(
        entry_points=[CommandHandler("find", find_entry)],
        states={
            CATEGORY: [MessageHandler(filters.TEXT & ~filters.COMMAND, find_category)],
            CITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, find_city)],
            AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, find_amount)],
        },
        fallbacks=[CommandHandler("cancel", cancel), MessageHandler(filters.COMMAND, cancel)]
    )
    application.add_handler(find_conv)

    # Send conversation
    send_conv = ConversationHandler(
        entry_points=[CommandHandler("send", send_entry)],
        states={
            CATEGORY: [MessageHandler(filters.TEXT & ~filters.COMMAND, send_category)],
            CITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, send_city)],
            AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, send_amount)],
        },
        fallbacks=[CommandHandler("cancel", cancel), MessageHandler(filters.COMMAND, cancel)]
    )
    application.add_handler(send_conv)

    # Auto
    application.add_handler(CommandHandler("auto", auto))

    # Callback query
    application.add_handler(CallbackQueryHandler(button_callback))

    # Handle text messages (for buttons)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Error handler
    application.add_error_handler(error_handler)

    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()