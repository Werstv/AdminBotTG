import asyncio
import random
import re
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, FSInputFile, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, \
    ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import pytz

from config import BOT_TOKEN, ADMIN_ID, TIMEZONE, logger
from database import Database
from scheduler import WarrantyScheduler

# Инициализация
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)
db = Database()
scheduler = None

# ID последнего сообщения меню для каждого пользователя
user_last_menu = {}
# ID последнего callback для предотвращения дублирования
last_callback_data = {}


# Inline-кнопки для меню
def get_main_menu_keyboard():
    """Главное меню с инлайн-кнопками"""
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🆕 Новая продажа", callback_data="menu_new_sale"),
                InlineKeyboardButton(text="🛡️ Проверить гарантию", callback_data="menu_check_warranty")
            ],
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="menu_stats"),
                InlineKeyboardButton(text="📋 Последние продажи", callback_data="menu_recent_sales")
            ],
            [
                InlineKeyboardButton(text="🔍 Найти заказы", callback_data="menu_find_orders"),
                InlineKeyboardButton(text="📦 Экспорт БД", callback_data="menu_export_db")
            ],
            [
                InlineKeyboardButton(text="⚙️ Доп. админ", callback_data="menu_admin_tools")
            ]
        ]
    )
    return keyboard


def get_back_keyboard():
    """Клавиатура с кнопкой Назад"""
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад в меню", callback_data="menu_back")]
        ]
    )
    return keyboard


def get_admin_tools_keyboard():
    """Клавиатура для админ-инструментов"""
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📜 Правила перед покупкой",
                                  url="https://telegra.ph/Pravila-pered-pokupkoj-Akkaunta-12-02")],
            [InlineKeyboardButton(text="📝 Подтверждение прочтения", callback_data="menu_confirmation_text")],
            [InlineKeyboardButton(text="✏️ Изменить правила",
                                  url="https://telegra.ph/Pravila-pered-pokupkoj-Akkaunta-12-02")],
            [InlineKeyboardButton(text="🔙 Назад в меню", callback_data="menu_back")]
        ]
    )
    return keyboard


# Состояния для FSM
class SaleStates(StatesGroup):
    waiting_account_info = State()
    waiting_sale_amount = State()
    waiting_buyer_contact = State()


class WarrantyStates(StatesGroup):
    waiting_order_id = State()


class FindStates(StatesGroup):
    waiting_buyer_contact = State()


def generate_order_id():
    """Генерация уникального order_id"""
    date_part = datetime.now().strftime("ORD-%Y%m%d-")
    random_part = str(random.randint(1000, 9999))
    return date_part + random_part


def validate_order_id(order_id: str) -> bool:
    """Валидация формата order_id"""
    pattern = r'^ORD-\d{8}-\d{4}$'
    return bool(re.match(pattern, order_id))


async def show_main_menu_from_message(message: Message):
    """Показывает главное меню из обычного сообщения"""
    welcome_text = (
        "<b>🤖 Бот для учета продаж с отслеживанием гарантий</b>\n\n"
        "<b>📋 Основные возможности:</b>\n"
        "• 🆕 Добавление новых продаж\n"
        "• 🛡️ Автоматический контроль гарантий (12 часов)\n"
        "• 📊 Статистика и аналитика\n"
        "• 🔍 Поиск по покупателям\n"
        "• 📦 Экспорт данных\n\n"
        "<b>⏰ Гарантия:</b> 12 часов\n"
        "<b>🔄 Проверка:</b> каждые 30 минут\n\n"
        "<i>👇 Выберите действие:</i>"
    )

    try:
        # Пытаемся отредактировать последнее сообщение меню
        user_id = message.from_user.id
        if user_id in user_last_menu and user_last_menu[user_id]:
            await bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=user_last_menu[user_id],
                text=welcome_text,
                reply_markup=get_main_menu_keyboard(),
                parse_mode='HTML'
            )
        else:
            # Или отправляем новое
            msg = await message.answer(
                welcome_text,
                reply_markup=get_main_menu_keyboard(),
                parse_mode='HTML'
            )
            user_last_menu[user_id] = msg.message_id
    except Exception as e:
        # Игнорируем ошибку "message not modified"
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка при показе меню из сообщения: {e}")


async def show_main_menu(callback: CallbackQuery):
    """Показывает главное меню"""
    welcome_text = (
        "<b>🤖 Бот для учета продаж с отслеживанием гарантий</b>\n\n"
        "<b>📋 Основные возможности:</b>\n"
        "• 🆕 Добавление новых продаж\n"
        "• 🛡️ Автоматический контроль гарантий (12 часов)\n"
        "• 📊 Статистика и аналитика\n"
        "• 🔍 Поиск по покупателям\n"
        "• 📦 Экспорт данных\n\n"
        "<b>⏰ Гарантия:</b> 12 часов\n"
        "<b>🔄 Проверка:</b> каждые 30 минут\n\n"
        "<i>👇 Выберите действие:</i>"
    )

    try:
        # Проверяем, не пытаемся ли мы изменить на то же самое
        if callback.data == "menu_back":
            # Всегда показываем меню при нажатии "Назад"
            await callback.message.edit_text(
                welcome_text,
                reply_markup=get_main_menu_keyboard(),
                parse_mode='HTML'
            )
            user_last_menu[callback.from_user.id] = callback.message.message_id
        else:
            # Для других случаев пытаемся изменить только если сообщение отличается
            current_text = callback.message.text or ""
            if welcome_text not in current_text:
                await callback.message.edit_text(
                    welcome_text,
                    reply_markup=get_main_menu_keyboard(),
                    parse_mode='HTML'
                )
                user_last_menu[callback.from_user.id] = callback.message.message_id
    except Exception as e:
        # Игнорируем ошибку "message not modified"
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка при показе главного меню: {e}")


async def show_stats(callback: CallbackQuery):
    """Показывает статистику с исправлением ошибки"""
    try:
        today_sales = await db.get_today_sales()
        month_sales = await db.get_month_sales()
        active_warranties = await db.get_active_warranties()
        total_revenue = await db.get_total_revenue()

        # Исправление: active_warranties уже возвращает int, а не tuple
        today_count, today_sum = today_sales or (0, 0)
        month_count, month_sum = month_sales or (0, 0)
        active_count = active_warranties  # уже int
        revenue = total_revenue  # уже float

        response = (
            f"<b>📊 Статистика продаж</b>\n\n"
            f"<b>📅 Сегодня:</b>\n"
            f"   • Продажи: <b>{today_count}</b>\n"
            f"   • Сумма: <b>{today_sum or 0:.2f} руб.</b>\n\n"
            f"<b>📈 Этот месяц:</b>\n"
            f"   • Продажи: <b>{month_count}</b>\n"
            f"   • Сумма: <b>{month_sum or 0:.2f} руб.</b>\n\n"
            f"<b>🛡️ Активные гарантии:</b> <b>{active_count}</b>\n"
            f"<b>💰 Общая выручка:</b> <b>{revenue or 0:.2f} руб.</b>\n\n"
            f"<i>⏰ Время:</i> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔙 Назад в меню", callback_data="menu_back")],
                [InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="menu_stats")]
            ]
        )

        await callback.message.edit_text(
            response,
            reply_markup=keyboard,
            parse_mode='HTML'
        )
        user_last_menu[callback.from_user.id] = callback.message.message_id

    except Exception as e:
        logger.error(f"Ошибка при показе статистики: {e}", exc_info=True)
        await callback.message.edit_text(
            "❌ Произошла ошибка при получении статистики",
            reply_markup=get_back_keyboard()
        )


async def show_admin_tools(callback: CallbackQuery):
    """Показывает админ-инструменты с HTML разметкой"""
    text = (
        "<b>⚙️ Дополнительно для Админов</b>\n\n"
        "<b>📜 Правила перед покупкой:</b>\n"
        "https://telegra.ph/Pravila-pered-pokupkoj-Akkaunta-12-02\n\n"
        "<b>📝 Подтверждение прочтения</b>\n"
        "<i>(которое они должны прислать перед оформлением заказа):</i>\n\n"
        "«Я ознакомился и полностью согласен с правилами магазина. Претензий не имею.»\n\n"
        "<b>✏️ Для изменения Правил перед покупкой:</b>\n"
        "https://telegra.ph/Pravila-pered-pokupkoj-Akkaunta-12-02"
    )

    try:
        await callback.message.edit_text(
            text,
            reply_markup=get_admin_tools_keyboard(),
            parse_mode='HTML'
        )
        user_last_menu[callback.from_user.id] = callback.message.message_id
    except Exception as e:
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка при показе админ-инструментов: {e}")


async def show_confirmation_text(callback: CallbackQuery):
    """Показывает текст подтверждения с HTML разметкой"""
    text = (
        "<b>📝 Текст подтверждения для покупателей</b>\n\n"
        "<i>Скопируйте и отправьте покупателю:</i>\n\n"
        "<code>"
        "Перед оформлением заказа, пожалуйста, подтвердите, что вы ознакомились с правилами:\n\n"
        "«Я ознакомился и полностью согласен с правилами магазина. Претензий не имею.»"
        "</code>\n\n"
        "<b>Объяснение:</b>\n"
        "Покупатель должен прислать этот текст <i>перед</i> оформлением заказа."
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад к админ-инструментам", callback_data="menu_admin_tools")]
        ]
    )

    try:
        await callback.message.edit_text(
            text,
            reply_markup=keyboard,
            parse_mode='HTML'
        )
    except Exception as e:
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка при показе текста подтверждения: {e}")


async def start_new_sale(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс добавления новой продажи"""
    try:
        order_id = generate_order_id()
        await state.update_data(order_id=order_id)

        text = (
            f"<b>🆕 Новый заказ:</b> <code>{order_id}</code>\n\n"
            f"<b>📝 Введите описание аккаунта (или номер):</b>\n\n"
            f"<i>❌ Для отмены введите /cancel</i>"
        )

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔙 Отмена", callback_data="menu_back")]
            ]
        )

        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode='HTML')
        await state.set_state(SaleStates.waiting_account_info)

    except Exception as e:
        logger.error(f"Ошибка при начале новой продажи: {e}")


async def start_check_warranty(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс проверки гарантии"""
    text = (
        "<b>🛡️ Проверка гарантии</b>\n\n"
        "<b>🆔 Введите номер заказа (формат: ORD-YYYYMMDD-XXXX):</b>\n\n"
        "<i>❌ Для отмены введите /cancel</i>"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Отмена", callback_data="menu_back")]
        ]
    )

    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode='HTML')
    await state.set_state(WarrantyStates.waiting_order_id)


async def start_find_orders(callback: CallbackQuery, state: FSMContext):
    """Начинает процесс поиска заказов"""
    text = (
        "<b>🔍 Поиск заказов</b>\n\n"
        "<b>👤 Введите контакт покупателя для поиска:</b>\n\n"
        "<i>❌ Для отмены введите /cancel</i>"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Отмена", callback_data="menu_back")]
        ]
    )

    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode='HTML')
    await state.set_state(FindStates.waiting_buyer_contact)


async def show_recent_sales(callback: CallbackQuery):
    """Показывает последние продажи с обработкой ошибки 'message not modified'"""
    try:
        sales = await db.get_safe_recent_sales(limit=20)

        if not sales:
            text = "<b>📭 Нет данных о продажах</b>"
            keyboard = get_back_keyboard()
            await callback.message.edit_text(text, reply_markup=keyboard, parse_mode='HTML')
            return

        response = "<b>📋 Последние 20 продаж:</b>\n\n"
        response += "<pre>\n"
        response += "┌───────┬──────────────┬──────────┬──────────┬──────────────┐\n"
        response += "│ Заказ │    Дата      │  Сумма   │ Статус   │ Покупатель   │\n"
        response += "├───────┼──────────────┼──────────┼──────────┼──────────────┤\n"

        for sale in sales:
            try:
                if len(sale) < 8:
                    continue

                order_id = sale[1]
                buyer_contact = sale[3] if len(sale) > 3 else "N/A"
                sale_amount = float(sale[4]) if len(sale) > 4 else 0
                sale_date_str = sale[5] if len(sale) > 5 else ""
                status = sale[7] if len(sale) > 7 else "unknown"

                # Обработка даты
                if sale_date_str:
                    try:
                        sale_date = datetime.fromisoformat(sale_date_str)
                        sale_date_formatted = sale_date.strftime('%d.%m %H:%M')
                    except:
                        sale_date_formatted = sale_date_str[:12]
                else:
                    sale_date_formatted = "N/A"

                # Обрезаем значения
                short_order = order_id[-8:] if len(order_id) > 8 else order_id
                short_buyer = (buyer_contact[:10] + '..') if len(buyer_contact) > 10 else buyer_contact

                # Иконки статусов
                if status == 'active':
                    status_icon = "✅"
                elif status == 'expired':
                    status_icon = "❌"
                elif status == 'refunded':
                    status_icon = "↩️"
                else:
                    status_icon = "❓"

                response += f"│ {short_order:<5} │ {sale_date_formatted:<12} │ {sale_amount:>7.2f} │ {status_icon:<4} │ {short_buyer:<12} │\n"

            except Exception as e:
                logger.error(f"Ошибка обработки записи: {e}")
                continue

        response += "└───────┴──────────────┴──────────┴──────────┴──────────────┘\n"
        response += f"\n📅 Всего записей: {len(sales)}\n"
        response += "</pre>"

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔙 Назад в меню", callback_data="menu_back")],
                [InlineKeyboardButton(text="🔄 Обновить список", callback_data="menu_recent_sales")]
            ]
        )

        await callback.message.edit_text(
            response,
            reply_markup=keyboard,
            parse_mode='HTML'
        )
        user_last_menu[callback.from_user.id] = callback.message.message_id

    except Exception as e:
        # Игнорируем ошибку "message not modified"
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка при показе последних продаж: {e}", exc_info=True)
            await callback.message.edit_text(
                f"❌ Ошибка формирования таблицы: {str(e)[:100]}",
                reply_markup=get_back_keyboard()
            )


async def export_database(callback: CallbackQuery):
    """Экспортирует базу данных"""
    try:
        await callback.message.edit_text(
            "<b>📦 Экспорт базы данных...</b>\n\n⏳ Пожалуйста, подождите...",
            reply_markup=None,
            parse_mode='HTML'
        )

        sql_dump = await db.export_database_safe()

        # Сохраняем во временный файл
        filename = f"sales_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sql"
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(sql_dump)

        # Отправляем файл
        await callback.message.answer_document(
            FSInputFile(filename),
            caption=f"<b>📦 Дамп базы данных</b>\n🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            parse_mode='HTML'
        )

        # Удаляем временный файл
        import os
        os.remove(filename)

        # Возвращаемся в меню
        await show_main_menu(callback)
        logger.info("✅ База данных экспортирована")

    except Exception as e:
        logger.error(f"Ошибка экспорта БД: {e}", exc_info=True)
        await callback.message.edit_text(
            f"❌ Ошибка экспорта: {str(e)[:100]}",
            reply_markup=get_back_keyboard()
        )


# Обработчик нажатий на инлайн-кнопки
@router.callback_query(F.data.startswith("menu_"))
async def menu_callback_handler(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id

    if user_id != ADMIN_ID:
        await callback.answer("⛔ Доступ запрещен", show_alert=True)
        return

    action = callback.data

    # Проверяем, не обрабатывали ли мы этот callback уже
    callback_key = f"{user_id}_{callback.message.message_id}_{action}"
    if callback_key in last_callback_data:
        await callback.answer()
        return

    last_callback_data[callback_key] = True

    try:
        if action == "menu_main":
            await show_main_menu(callback)

        elif action == "menu_stats":
            await show_stats(callback)

        elif action == "menu_new_sale":
            await start_new_sale(callback, state)

        elif action == "menu_check_warranty":
            await start_check_warranty(callback, state)

        elif action == "menu_find_orders":
            await start_find_orders(callback, state)

        elif action == "menu_recent_sales":
            await show_recent_sales(callback)

        elif action == "menu_export_db":
            await export_database(callback)

        elif action == "menu_admin_tools":
            await show_admin_tools(callback)

        elif action == "menu_confirmation_text":
            await show_confirmation_text(callback)

        elif action == "menu_back":
            await show_main_menu(callback)

        await callback.answer()

    except Exception as e:
        # Игнорируем ошибку "message not modified"
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка в обработчике меню: {e}", exc_info=True)
            await callback.answer("❌ Произошла ошибка", show_alert=True)
        else:
            await callback.answer()

    # Очищаем через 5 секунд, чтобы предотвратить накопление
    await asyncio.sleep(5)
    if callback_key in last_callback_data:
        del last_callback_data[callback_key]


# Обработчики состояний FSM
@router.message(SaleStates.waiting_account_info)
async def process_account_info(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await show_main_menu_from_message(message)
        return

    account_info = message.text.strip()
    if not account_info:
        await message.answer("❌ Описание аккаунта не может быть пустым\nПожалуйста, введите описание:")
        return

    await state.update_data(account_info=account_info)

    text = (
        "<b>💰 Введите сумму продажи (руб.):</b>\n\n"
        "<i>❌ Для отмены введите /cancel</i>"
    )

    await message.answer(text, parse_mode='HTML')
    await state.set_state(SaleStates.waiting_sale_amount)


@router.message(SaleStates.waiting_sale_amount)
async def process_sale_amount(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await show_main_menu_from_message(message)
        return

    try:
        amount_text = message.text.strip().replace(' ', '').replace(',', '.')
        sale_amount = float(amount_text)

        if sale_amount <= 0:
            await message.answer("❌ Сумма должна быть больше 0\nВведите сумму продажи:")
            return

        await state.update_data(sale_amount=sale_amount)

        text = (
            "<b>👤 Введите контакт покупателя (TG @ или любое):</b>\n\n"
            "<i>❌ Для отмены введите /cancel</i>"
        )

        await message.answer(text, parse_mode='HTML')
        await state.set_state(SaleStates.waiting_buyer_contact)

    except ValueError:
        await message.answer("❌ Неверный формат суммы\nВведите число (например: 1500.50):")


@router.message(SaleStates.waiting_buyer_contact)
async def process_buyer_contact(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await show_main_menu_from_message(message)
        return

    buyer_contact = message.text.strip()
    if not buyer_contact:
        await message.answer("❌ Контакт не может быть пустым\nВведите контакт покупателя:")
        return

    try:
        data = await state.get_data()

        # Устанавливаем временные метки
        sale_date = datetime.now(pytz.timezone(TIMEZONE))
        warranty_ends = sale_date + timedelta(hours=12)

        # Сохраняем в БД
        success = await db.add_sale(
            order_id=data['order_id'],
            account_info=data['account_info'],
            buyer_contact=buyer_contact,
            sale_amount=data['sale_amount'],
            sale_date=sale_date,
            warranty_ends=warranty_ends
        )

        if success:
            response = (
                f"<b>✅ Заказ добавлен успешно!</b>\n\n"
                f"<b>📋 Детали заказа:</b>\n"
                f"• 🆔 Заказ: <code>{data['order_id']}</code>\n"
                f"• 📦 Аккаунт: {data['account_info']}\n"
                f"• 💰 Сумма: {data['sale_amount']:.2f} руб.\n"
                f"• 👤 Покупатель: {buyer_contact}\n"
                f"• 📅 Продажа: {sale_date.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"• 🛡️ Гарантия до: {warranty_ends.strftime('%Y-%m-%d %H:%M:%S')}"
            )
            logger.info(f"✅ Добавлена продажа: {data['order_id']}")
        else:
            response = "❌ Ошибка при сохранении заказа\nВозможно, такой заказ уже существует"

        # Отправляем сообщение о результате
        msg = await message.answer(response, parse_mode='HTML')

        # Ждем 2 секунды и показываем меню
        await asyncio.sleep(2)
        await show_main_menu_from_message(message)

        await state.clear()

    except Exception as e:
        logger.error(f"Ошибка при сохранении заказа: {e}", exc_info=True)
        await message.answer(
            f"❌ Ошибка при сохранении заказа: {str(e)[:100]}"
        )
        await state.clear()
        await show_main_menu_from_message(message)


@router.message(WarrantyStates.waiting_order_id)
async def process_warranty_check(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await show_main_menu_from_message(message)
        return

    order_id = message.text.strip()

    try:
        # Валидация формата
        if not validate_order_id(order_id):
            await message.answer(
                "❌ Неверный формат заказа\n"
                "Формат: ORD-YYYYMMDD-XXXX\n"
                "Пример: ORD-20231201-1234\n\n"
                "Введите номер заказа:"
            )
            return

        sale = await db.get_sale_by_order_id(order_id)

        if not sale:
            await message.answer(f"❌ Заказ <code>{order_id}</code> не найден", parse_mode='HTML')
            await asyncio.sleep(2)
            await show_main_menu_from_message(message)
            await state.clear()
            return

        # Безопасная распаковка
        try:
            (_, order_id, account_info, buyer_contact, sale_amount,
             sale_date_str, warranty_ends_str, status) = sale
        except ValueError:
            logger.error(f"Неверная структура данных для заказа {order_id}: {sale}")
            await message.answer("❌ Ошибка данных заказа")
            await asyncio.sleep(2)
            await show_main_menu_from_message(message)
            await state.clear()
            return

        try:
            sale_date = datetime.fromisoformat(sale_date_str)
            warranty_ends = datetime.fromisoformat(warranty_ends_str)
        except ValueError:
            try:
                sale_date = datetime.strptime(sale_date_str, '%Y-%m-%d %H:%M:%S')
                warranty_ends = datetime.strptime(warranty_ends_str, '%Y-%m-%d %H:%M:%S')
            except:
                sale_date = datetime.now()
                warranty_ends = sale_date

        now = datetime.now(pytz.timezone(TIMEZONE))

        if status == 'active' and now < warranty_ends:
            remaining = warranty_ends - now
            hours = int(remaining.total_seconds() // 3600)
            minutes = int((remaining.total_seconds() % 3600) // 60)
            seconds = int(remaining.total_seconds() % 60)

            response = (
                f"<b>🛡️ Гарантия активна!</b>\n\n"
                f"<b>📋 Детали заказа:</b>\n"
                f"• 🆔 Заказ: <code>{order_id}</code>\n"
                f"• 📦 Аккаунт: {account_info}\n"
                f"• 👤 Покупатель: {buyer_contact}\n"
                f"• 💰 Сумма: {sale_amount:.2f} руб.\n"
                f"• ⏳ <b>Осталось:</b> {hours}ч {minutes}м {seconds}с\n"
                f"• ⌛ <b>Истекает:</b> {warranty_ends.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"• ✅ Статус: Активна"
            )
        else:
            response = (
                f"<b>🛡️ Информация о гарантии</b>\n\n"
                f"<b>📋 Детали заказа:</b>\n"
                f"• 🆔 Заказ: <code>{order_id}</code>\n"
                f"• 📦 Аккаунт: {account_info}\n"
                f"• 👤 Покупатель: {buyer_contact}\n"
                f"• 💰 Сумма: {sale_amount:.2f} руб.\n"
                f"• 📅 Продажа: {sale_date.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"• ❌ <b>Гарантия истекла:</b> {warranty_ends.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"• 📊 Статус: {status}"
            )

        # Отправляем результат
        msg = await message.answer(response, parse_mode='HTML')

        # Ждем и возвращаемся в меню
        await asyncio.sleep(3)
        await show_main_menu_from_message(message)
        await state.clear()

    except Exception as e:
        logger.error(f"Ошибка при проверке гарантии: {e}", exc_info=True)
        await message.answer(f"❌ Ошибка при проверке гарантии: {str(e)[:100]}")
        await asyncio.sleep(2)
        await show_main_menu_from_message(message)
        await state.clear()


@router.message(FindStates.waiting_buyer_contact)
async def process_find_orders(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    if message.text and message.text.strip() == "/cancel":
        await state.clear()
        await show_main_menu_from_message(message)
        return

    buyer_contact = message.text.strip()

    try:
        if not buyer_contact or len(buyer_contact) < 2:
            await message.answer("❌ Слишком короткий запрос\nВведите минимум 2 символа")
            return

        sales = await db.get_sales_by_buyer(buyer_contact)

        if not sales:
            response = f"❌ Заказы для <code>{buyer_contact}</code> не найдены"
        else:
            response = f"<b>🔍 Найдено заказов: {len(sales)}</b>\n"
            response += f"<b>👤 Покупатель:</b> <code>{buyer_contact}</code>\n\n"

            for i, sale in enumerate(sales[:10], 1):
                try:
                    sale_data = list(sale)
                    if len(sale_data) < 8:
                        continue

                    order_id = sale_data[1]
                    account_info = sale_data[2] if len(sale_data) > 2 else "N/A"
                    sale_amount = float(sale_data[4]) if len(sale_data) > 4 else 0
                    sale_date_str = sale_data[5] if len(sale_data) > 5 else ""
                    status = sale_data[7] if len(sale_data) > 7 else "unknown"

                    # Форматирование даты
                    if sale_date_str:
                        try:
                            sale_date = datetime.fromisoformat(sale_date_str)
                            sale_date_formatted = sale_date.strftime('%d.%m.%Y %H:%M')
                        except:
                            sale_date_formatted = sale_date_str
                    else:
                        sale_date_formatted = "N/A"

                    # Иконка статуса
                    if status == 'active':
                        status_icon = "✅"
                    elif status == 'expired':
                        status_icon = "❌"
                    elif status == 'refunded':
                        status_icon = "↩️"
                    else:
                        status_icon = "❓"

                    response += (
                        f"{i}. <code>{order_id}</code>\n"
                        f"   📦 {account_info[:30]}{'...' if len(account_info) > 30 else ''}\n"
                        f"   💰 {sale_amount:.2f} руб. | {status_icon} {status}\n"
                        f"   📅 {sale_date_formatted}\n"
                    )

                    if i < min(len(sales), 10):
                        response += "   ──────────────\n"

                except Exception as e:
                    logger.error(f"Ошибка обработки записи при поиске: {e}")
                    continue

            if len(sales) > 10:
                response += f"\n... и еще {len(sales) - 10} заказов\n"

        # Отправляем результат
        msg = await message.answer(response, parse_mode='HTML')

        # Ждем и возвращаемся в меню
        await asyncio.sleep(3)
        await show_main_menu_from_message(message)
        await state.clear()

    except Exception as e:
        logger.error(f"Ошибка при поиске заказов: {e}", exc_info=True)
        await message.answer(f"❌ Ошибка при поиске: {str(e)[:100]}")
        await asyncio.sleep(2)
        await show_main_menu_from_message(message)
        await state.clear()


# Обработчик команды /start
@router.message(CommandStart())
async def cmd_start(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ Доступ запрещен", reply_markup=ReplyKeyboardRemove())
        return

    welcome_text = (
        "<b>🤖 Бот для учета продаж с отслеживанием гарантий</b>\n\n"
        "<b>📋 Основные возможности:</b>\n"
        "• 🆕 Добавление новых продаж\n"
        "• 🛡️ Автоматический контроль гарантий (12 часов)\n"
        "• 📊 Статистика и аналитика\n"
        "• 🔍 Поиск по покупателям\n"
        "• 📦 Экспорт данных\n\n"
        "<b>⏰ Гарантия:</b> 12 часов\n"
        "<b>🔄 Проверка:</b> каждые 30 минут\n\n"
        "<i>👇 Выберите действие:</i>"
    )

    msg = await message.answer(
        welcome_text,
        reply_markup=get_main_menu_keyboard(),
        parse_mode='HTML'
    )
    user_last_menu[message.from_user.id] = msg.message_id


# Команды для обратной совместимости
@router.message(Command("stats"))
async def cmd_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    await show_main_menu_from_message(message)


@router.message(Command("new"))
async def cmd_new(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    await show_main_menu_from_message(message)


@router.message(Command("get_table"))
async def cmd_get_table(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    await show_main_menu_from_message(message)


@router.message(Command("get_sql"))
async def cmd_get_sql(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    await show_main_menu_from_message(message)


# Обработчик команды /cancel
@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    current_state = await state.get_state()
    if current_state:
        await state.clear()
        await message.answer("❌ Действие отменено")

    await show_main_menu_from_message(message)


# Обработчик текстовых сообщений (fallback)
@router.message()
async def handle_other_messages(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    # Если пользователь просто что-то пишет, показываем меню
    if message.text and not message.text.startswith('/'):
        await show_main_menu_from_message(message)


# Основная функция запуска
async def main():
    logger.info("Запуск бота...")

    try:
        # Инициализация БД
        await db.init_db()

        # Инициализация планировщика
        global scheduler
        scheduler = WarrantyScheduler(bot, db)
        scheduler.start()

        logger.info("Бот запущен")

        # Запуск поллинга
        await dp.start_polling(bot)

    except Exception as e:
        logger.error(f"Критическая ошибка запуска: {e}", exc_info=True)
        raise


# Обработка остановки
import signal
import sys


def signal_handler(signum, frame):
    logger.info("Получен сигнал завершения...")
    if scheduler:
        scheduler.shutdown()
    sys.exit(0)


if __name__ == "__main__":
    # Регистрация обработчика сигналов
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Запуск бота
    asyncio.run(main())