import aiosqlite
import asyncio
from datetime import datetime, timedelta
from typing import Optional, List, Tuple, Any, Dict
from config import logger


class Database:
    def __init__(self, db_name: str = 'sales.db'):
        self.db_name = db_name

    async def init_db(self) -> bool:
        """Инициализация базы данных с обработкой ошибок"""
        try:
            async with aiosqlite.connect(self.db_name) as db:
                # Включаем поддержку внешних ключей
                await db.execute("PRAGMA foreign_keys = ON")

                # Таблица продаж
                await db.execute('''
                    CREATE TABLE IF NOT EXISTS sales (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id TEXT UNIQUE NOT NULL,
                        account_info TEXT NOT NULL,
                        buyer_contact TEXT NOT NULL,
                        sale_amount REAL NOT NULL CHECK(sale_amount > 0),
                        sale_date DATETIME NOT NULL,
                        warranty_ends DATETIME NOT NULL,
                        status TEXT DEFAULT 'active' CHECK(status IN ('active', 'expired', 'refunded'))
                    )
                ''')

                # Таблица уведомлений
                await db.execute('''
                    CREATE TABLE IF NOT EXISTS warranty_alerts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id TEXT NOT NULL,
                        alert_sent BOOLEAN DEFAULT FALSE,
                        alert_time DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (order_id) REFERENCES sales(order_id) ON DELETE CASCADE
                    )
                ''')

                # Индексы для оптимизации
                await db.execute('CREATE INDEX IF NOT EXISTS idx_sales_status ON sales(status)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_sales_warranty_ends ON sales(warranty_ends)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_sales_buyer_contact ON sales(buyer_contact)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_sales_sale_date ON sales(sale_date)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_alerts_order_id ON warranty_alerts(order_id)')
                await db.execute('CREATE INDEX IF NOT EXISTS idx_alerts_alert_sent ON warranty_alerts(alert_sent)')

                await db.commit()
                logger.info("✅ База данных инициализирована успешно")
                return True

        except Exception as e:
            logger.error(f"❌ Ошибка инициализации БД: {e}", exc_info=True)
            return False

    async def add_sale(self, order_id: str, account_info: str, buyer_contact: str,
                       sale_amount: float, sale_date: datetime, warranty_ends: datetime) -> bool:
        """Добавление новой продажи с обработкой ошибок"""
        try:
            # Валидация входных данных
            if not order_id or not order_id.strip():
                logger.error("Пустой order_id")
                return False

            if not account_info or not account_info.strip():
                logger.error("Пустое описание аккаунта")
                return False

            if not buyer_contact or not buyer_contact.strip():
                logger.error("Пустой контакт покупателя")
                return False

            if sale_amount <= 0:
                logger.error(f"Некорректная сумма продажи: {sale_amount}")
                return False

            async with aiosqlite.connect(self.db_name) as db:
                await db.execute("PRAGMA foreign_keys = ON")

                await db.execute('''
                    INSERT INTO sales (order_id, account_info, buyer_contact, 
                                     sale_amount, sale_date, warranty_ends, status)
                    VALUES (?, ?, ?, ?, ?, ?, 'active')
                ''', (
                    order_id.strip(),
                    account_info.strip(),
                    buyer_contact.strip(),
                    float(sale_amount),
                    sale_date.isoformat(),
                    warranty_ends.isoformat()
                ))

                await db.commit()
                logger.info(f"✅ Продажа {order_id} добавлена в БД")
                return True

        except aiosqlite.IntegrityError as e:
            logger.error(f"❌ Целостность данных нарушена для заказа {order_id}: {e}")
            return False
        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при добавлении продажи {order_id}: {e}")
            return False
        except Exception as e:
            logger.error(f"❌ Неизвестная ошибка при добавлении продажи {order_id}: {e}", exc_info=True)
            return False

    async def get_sale_by_order_id(self, order_id: str) -> Optional[Tuple]:
        """Получение информации о продаже по order_id с обработкой ошибок"""
        try:
            if not order_id or not order_id.strip():
                logger.warning("Пустой order_id при поиске")
                return None

            async with aiosqlite.connect(self.db_name) as db:
                async with db.execute('''
                    SELECT id, order_id, account_info, buyer_contact, 
                           sale_amount, sale_date, warranty_ends, status 
                    FROM sales WHERE order_id = ?
                ''', (order_id.strip(),)) as cursor:
                    row = await cursor.fetchone()

                    if row:
                        logger.debug(f"Найден заказ: {order_id}")
                        return row
                    else:
                        logger.debug(f"Заказ {order_id} не найден")
                        return None

        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при поиске заказа {order_id}: {e}")
            return None
        except Exception as e:
            logger.error(f"❌ Неизвестная ошибка при поиске заказа {order_id}: {e}")
            return None

    async def get_sales_by_buyer(self, buyer_contact: str, limit: int = 100) -> List[Tuple]:
        """Получение всех продаж покупателя с обработкой ошибок"""
        try:
            if not buyer_contact or len(buyer_contact.strip()) < 2:
                logger.warning("Слишком короткий запрос для поиска покупателя")
                return []

            search_pattern = f"%{buyer_contact.strip()}%"

            async with aiosqlite.connect(self.db_name) as db:
                async with db.execute('''
                    SELECT id, order_id, account_info, buyer_contact, 
                           sale_amount, sale_date, warranty_ends, status
                    FROM sales 
                    WHERE buyer_contact LIKE ? 
                    ORDER BY sale_date DESC 
                    LIMIT ?
                ''', (search_pattern, limit)) as cursor:
                    rows = await cursor.fetchall()

                    logger.info(f"Найдено {len(rows)} заказов для покупателя {buyer_contact}")
                    return rows

        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при поиске покупателя {buyer_contact}: {e}")
            return []
        except Exception as e:
            logger.error(f"❌ Неизвестная ошибка при поиске покупателя {buyer_contact}: {e}")
            return []

    async def check_expired_warranties(self) -> List[Tuple[str, str]]:
        """Проверка истекших гарантий с обработкой ошибок"""
        expired_orders = []

        try:
            now = datetime.now().isoformat()

            async with aiosqlite.connect(self.db_name) as db:
                await db.execute("PRAGMA foreign_keys = ON")

                # Начинаем транзакцию
                await db.execute("BEGIN TRANSACTION")

                try:
                    # Находим активные заказы с истекшей гарантией
                    async with db.execute('''
                        SELECT order_id, buyer_contact FROM sales 
                        WHERE warranty_ends <= ? AND status = 'active'
                        ORDER BY warranty_ends ASC
                    ''', (now,)) as cursor:
                        expired = await cursor.fetchall()

                    for order_id, buyer_contact in expired:
                        try:
                            # Меняем статус
                            await db.execute('''
                                UPDATE sales SET status = 'expired' WHERE order_id = ?
                            ''', (order_id,))

                            # Записываем уведомление
                            await db.execute('''
                                INSERT INTO warranty_alerts (order_id, alert_time)
                                VALUES (?, ?)
                            ''', (order_id, datetime.now().isoformat()))

                            expired_orders.append((order_id, buyer_contact))
                            logger.info(f"✅ Гарантия истекла для заказа {order_id}")

                        except Exception as e:
                            logger.error(f"❌ Ошибка обработки заказа {order_id}: {e}")
                            continue

                    # Фиксируем транзакцию
                    await db.commit()

                    if expired_orders:
                        logger.info(f"✅ Обновлено {len(expired_orders)} заказов с истекшей гарантией")
                    else:
                        logger.debug("✅ Нет заказов с истекшей гарантией")

                except Exception as e:
                    # Откатываем транзакцию при ошибке
                    await db.rollback()
                    logger.error(f"❌ Ошибка в транзакции проверки гарантий: {e}", exc_info=True)

        except Exception as e:
            logger.error(f"❌ Критическая ошибка при проверке гарантий: {e}", exc_info=True)

        return expired_orders

    async def get_today_sales(self) -> Tuple[int, float]:
        """Получение продаж за сегодня с обработкой ошибок"""
        try:
            today = datetime.now().date().isoformat()

            async with aiosqlite.connect(self.db_name) as db:
                async with db.execute('''
                    SELECT COUNT(*), COALESCE(SUM(sale_amount), 0) FROM sales 
                    WHERE DATE(sale_date) = ?
                ''', (today,)) as cursor:
                    row = await cursor.fetchone()

                    if row and row[0] is not None:
                        count = int(row[0])
                        total = float(row[1]) if row[1] is not None else 0.0
                        return count, total
                    else:
                        return 0, 0.0

        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при получении продаж за сегодня: {e}")
            return 0, 0.0
        except Exception as e:
            logger.error(f"❌ Ошибка при получении продаж за сегодня: {e}")
            return 0, 0.0

    async def get_month_sales(self) -> Tuple[int, float]:
        """Получение продаж за текущий месяц с обработкой ошибок"""
        try:
            # Первый день текущего месяца
            today = datetime.now()
            month_start = today.replace(day=1).date().isoformat()

            async with aiosqlite.connect(self.db_name) as db:
                async with db.execute('''
                    SELECT COUNT(*), COALESCE(SUM(sale_amount), 0) FROM sales 
                    WHERE DATE(sale_date) >= ?
                ''', (month_start,)) as cursor:
                    row = await cursor.fetchone()

                    if row and row[0] is not None:
                        count = int(row[0])
                        total = float(row[1]) if row[1] is not None else 0.0
                        return count, total
                    else:
                        return 0, 0.0

        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при получении продаж за месяц: {e}")
            return 0, 0.0
        except Exception as e:
            logger.error(f"❌ Ошибка при получении продаж за месяц: {e}")
            return 0, 0.0

    async def get_active_warranties(self) -> int:
        """Получение количества активных гарантий с обработкой ошибок"""
        try:
            async with aiosqlite.connect(self.db_name) as db:
                async with db.execute('''
                    SELECT COUNT(*) FROM sales WHERE status = 'active'
                ''') as cursor:
                    row = await cursor.fetchone()

                    if row and row[0] is not None:
                        return int(row[0])
                    else:
                        return 0

        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при получении активных гарантий: {e}")
            return 0
        except Exception as e:
            logger.error(f"❌ Ошибка при получении активных гарантий: {e}")
            return 0

    async def get_total_revenue(self) -> float:
        """Получение общей выручки с обработкой ошибок"""
        try:
            async with aiosqlite.connect(self.db_name) as db:
                async with db.execute('''
                    SELECT COALESCE(SUM(sale_amount), 0) FROM sales
                ''') as cursor:
                    row = await cursor.fetchone()

                    if row and row[0] is not None:
                        return float(row[0])
                    else:
                        return 0.0

        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при получении общей выручки: {e}")
            return 0.0
        except Exception as e:
            logger.error(f"❌ Ошибка при получении общей выручки: {e}")
            return 0.0

    async def get_recent_sales(self, limit: int = 20) -> List[Tuple]:
        """Получение последних продаж с обработкой ошибок"""
        try:
            if limit <= 0 or limit > 1000:
                limit = 20  # Защита от некорректных значений

            async with aiosqlite.connect(self.db_name) as db:
                async with db.execute(f'''
                    SELECT id, order_id, account_info, buyer_contact, 
                           sale_amount, sale_date, warranty_ends, status
                    FROM sales 
                    ORDER BY sale_date DESC 
                    LIMIT ?
                ''', (limit,)) as cursor:
                    rows = await cursor.fetchall()

                    logger.debug(f"Получено {len(rows)} последних продаж")
                    return rows

        except aiosqlite.Error as e:
            logger.error(f"❌ Ошибка SQLite при получении последних продаж: {e}")
            return []
        except Exception as e:
            logger.error(f"❌ Неизвестная ошибка при получении последних продаж: {e}")
            return []

    async def get_safe_recent_sales(self, limit: int = 20) -> List[List[Any]]:
        """Безопасное получение последних продаж с валидацией данных"""
        try:
            raw_sales = await self.get_recent_sales(limit)

            validated_sales = []
            for i, sale in enumerate(raw_sales):
                try:
                    # Проверяем структуру данных
                    if not sale or len(sale) != 8:
                        logger.warning(f"Пропущена запись {i} с неверной структурой: {sale}")
                        continue

                    # Преобразуем tuple в list для удобства
                    sale_list = list(sale)

                    # Валидация типов данных
                    # id - должен быть int
                    if not isinstance(sale_list[0], int):
                        try:
                            sale_list[0] = int(sale_list[0])
                        except:
                            sale_list[0] = 0

                    # order_id - должен быть str
                    if not isinstance(sale_list[1], str):
                        sale_list[1] = str(sale_list[1]) if sale_list[1] else "N/A"

                    # account_info - должен быть str
                    if not isinstance(sale_list[2], str):
                        sale_list[2] = str(sale_list[2]) if sale_list[2] else "N/A"

                    # buyer_contact - должен быть str
                    if not isinstance(sale_list[3], str):
                        sale_list[3] = str(sale_list[3]) if sale_list[3] else "N/A"

                    # sale_amount - должен быть float
                    if not isinstance(sale_list[4], (int, float)):
                        try:
                            sale_list[4] = float(sale_list[4])
                        except:
                            sale_list[4] = 0.0

                    # sale_date - должен быть str (datetime isoformat)
                    if not isinstance(sale_list[5], str):
                        sale_list[5] = datetime.now().isoformat()

                    # warranty_ends - должен быть str (datetime isoformat)
                    if not isinstance(sale_list[6], str):
                        sale_list[6] = datetime.now().isoformat()

                    # status - должен быть str
                    if not isinstance(sale_list[7], str):
                        sale_list[7] = "unknown"

                    validated_sales.append(sale_list)

                except Exception as e:
                    logger.error(f"❌ Ошибка валидации записи {i}: {sale}, ошибка: {e}")
                    continue

            logger.info(f"✅ Валидировано {len(validated_sales)} из {len(raw_sales)} записей")
            return validated_sales

        except Exception as e:
            logger.error(f"❌ Критическая ошибка при безопасном получении продаж: {e}", exc_info=True)
            return []

    async def export_database(self) -> str:
        """Экспорт базы данных в SQL с обработкой ошибок"""
        sql_dump = []

        try:
            async with aiosqlite.connect(self.db_name) as db:
                # Получаем все таблицы
                tables = []
                async with db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name") as cursor:
                    tables = [row[0] for row in await cursor.fetchall()]

                # Заголовок дампа
                sql_dump.append(f"-- Дамп базы данных: {self.db_name}")
                sql_dump.append(f"-- Время создания: {datetime.now().isoformat()}")
                sql_dump.append(f"-- Количество таблиц: {len(tables)}")
                sql_dump.append("")

                for table in tables:
                    try:
                        # Получаем структуру таблицы
                        async with db.execute(
                                f"SELECT sql FROM sqlite_master WHERE type='table' AND name='{table}'") as cursor:
                            create_table_row = await cursor.fetchone()
                            if create_table_row and create_table_row[0]:
                                sql_dump.append(f"-- Структура таблицы: {table}")
                                sql_dump.append(f"{create_table_row[0]};")
                                sql_dump.append("")

                        # Получаем данные таблицы
                        sql_dump.append(f"-- Данные таблицы: {table}")
                        sql_dump.append(f"BEGIN TRANSACTION;")

                        async with db.execute(f"SELECT * FROM {table}") as cursor:
                            columns = [description[0] for description in cursor.description]
                            rows = await cursor.fetchall()

                            for row in rows:
                                try:
                                    values = []
                                    for value in row:
                                        if value is None:
                                            values.append('NULL')
                                        elif isinstance(value, (int, float)):
                                            values.append(str(value))
                                        elif isinstance(value, str):
                                            # Экранируем кавычки
                                            escaped_value = value.replace("'", "''")
                                            values.append(f"'{escaped_value}'")
                                        elif isinstance(value, datetime):
                                            values.append(f"'{value.isoformat()}'")
                                        elif isinstance(value, bool):
                                            values.append('1' if value else '0')
                                        else:
                                            values.append(f"'{str(value).replace("'", "''")}'")

                                    columns_str = ', '.join(columns)
                                    values_str = ', '.join(values)
                                    sql_dump.append(f"INSERT INTO {table} ({columns_str}) VALUES ({values_str});")

                                except Exception as e:
                                    logger.warning(f"Ошибка обработки строки в таблице {table}: {e}")
                                    continue

                        sql_dump.append(f"COMMIT;")
                        sql_dump.append("")

                    except Exception as e:
                        logger.error(f"❌ Ошибка экспорта таблицы {table}: {e}")
                        sql_dump.append(f"-- Ошибка экспорта таблицы {table}: {str(e)[:100]}")
                        sql_dump.append("")

                # Футер дампа
                sql_dump.append(f"-- Конец дампа базы данных")
                sql_dump.append(f"-- Всего экспортировано таблиц: {len(tables)}")

                logger.info(f"✅ База данных успешно экспортирована, таблиц: {len(tables)}")
                return '\n'.join(sql_dump)

        except Exception as e:
            logger.error(f"❌ Критическая ошибка экспорта БД: {e}", exc_info=True)
            return f"-- Ошибка экспорта базы данных: {str(e)}\n-- Время: {datetime.now().isoformat()}"

    async def export_database_safe(self) -> str:
        """Безопасный экспорт базы данных с обработкой всех ошибок"""
        try:
            return await self.export_database()
        except Exception as e:
            logger.error(f"❌ Ошибка в export_database_safe: {e}", exc_info=True)
            return f"-- Критическая ошибка экспорта: {str(e)[:200]}\n-- Время: {datetime.now().isoformat()}"

    async def get_database_stats(self) -> Dict[str, Any]:
        """Получение статистики базы данных"""
        stats = {
            'total_sales': 0,
            'total_amount': 0.0,
            'active_warranties': 0,
            'expired_warranties': 0,
            'refunded_sales': 0,
            'tables': []
        }

        try:
            async with aiosqlite.connect(self.db_name) as db:
                # Общая статистика
                async with db.execute('''
                    SELECT 
                        COUNT(*) as total_sales,
                        COALESCE(SUM(sale_amount), 0) as total_amount,
                        SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) as active_warranties,
                        SUM(CASE WHEN status = 'expired' THEN 1 ELSE 0 END) as expired_warranties,
                        SUM(CASE WHEN status = 'refunded' THEN 1 ELSE 0 END) as refunded_sales
                    FROM sales
                ''') as cursor:
                    row = await cursor.fetchone()
                    if row:
                        stats['total_sales'] = row[0] or 0
                        stats['total_amount'] = float(row[1] or 0)
                        stats['active_warranties'] = row[2] or 0
                        stats['expired_warranties'] = row[3] or 0
                        stats['refunded_sales'] = row[4] or 0

                # Информация о таблицах
                async with db.execute('''
                    SELECT name, type FROM sqlite_master 
                    WHERE type IN ('table', 'index')
                    ORDER BY type, name
                ''') as cursor:
                    tables = await cursor.fetchall()
                    stats['tables'] = tables

                # Размер базы данных
                import os
                if os.path.exists(self.db_name):
                    stats['db_size_bytes'] = os.path.getsize(self.db_name)
                    stats['db_size_mb'] = stats['db_size_bytes'] / (1024 * 1024)

                logger.info(f"✅ Статистика БД получена: {stats['total_sales']} продаж")
                return stats

        except Exception as e:
            logger.error(f"❌ Ошибка получения статистики БД: {e}")
            return stats

    async def update_sale_status(self, order_id: str, new_status: str) -> bool:
        """Обновление статуса продажи"""
        try:
            if new_status not in ('active', 'expired', 'refunded'):
                logger.error(f"Некорректный статус: {new_status}")
                return False

            async with aiosqlite.connect(self.db_name) as db:
                await db.execute("PRAGMA foreign_keys = ON")

                result = await db.execute('''
                    UPDATE sales SET status = ? WHERE order_id = ?
                ''', (new_status, order_id))

                await db.commit()

                if result.rowcount > 0:
                    logger.info(f"✅ Статус заказа {order_id} изменен на {new_status}")
                    return True
                else:
                    logger.warning(f"Заказ {order_id} не найден для обновления статуса")
                    return False

        except Exception as e:
            logger.error(f"❌ Ошибка обновления статуса заказа {order_id}: {e}")
            return False

    async def backup_database(self, backup_path: str = None) -> bool:
        """Создание резервной копии базы данных"""
        try:
            import shutil
            import os

            if backup_path is None:
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                backup_path = f"backup_sales_{timestamp}.db"

            # Закрываем все соединения перед копированием
            shutil.copy2(self.db_name, backup_path)

            logger.info(f"✅ Резервная копия создана: {backup_path}")
            return True

        except Exception as e:
            logger.error(f"❌ Ошибка создания резервной копии: {e}")
            return False

    async def validate_database(self) -> Dict[str, Any]:
        """Валидация целостности базы данных"""
        validation_result = {
            'valid': True,
            'errors': [],
            'warnings': [],
            'tables_checked': 0
        }

        try:
            async with aiosqlite.connect(self.db_name) as db:
                # Проверяем целостность базы данных
                async with db.execute("PRAGMA integrity_check") as cursor:
                    integrity_result = await cursor.fetchone()
                    if integrity_result and integrity_result[0] != "ok":
                        validation_result['valid'] = False
                        validation_result['errors'].append(f"Целостность нарушена: {integrity_result[0]}")

                # Проверяем внешние ключи
                async with db.execute("PRAGMA foreign_key_check") as cursor:
                    foreign_key_errors = await cursor.fetchall()
                    if foreign_key_errors:
                        validation_result['valid'] = False
                        for error in foreign_key_errors:
                            validation_result['errors'].append(f"Ошибка внешнего ключа: {error}")

                # Получаем список таблиц
                async with db.execute("SELECT name FROM sqlite_master WHERE type='table'") as cursor:
                    tables = [row[0] for row in await cursor.fetchall()]
                    validation_result['tables_checked'] = len(tables)

                    # Проверяем каждую таблицу
                    for table in tables:
                        try:
                            async with db.execute(f"SELECT COUNT(*) FROM {table}") as cursor:
                                count = await cursor.fetchone()
                                if count and count[0] == 0:
                                    validation_result['warnings'].append(f"Таблица {table} пуста")
                        except:
                            validation_result['warnings'].append(f"Не удалось проверить таблицу {table}")

            if validation_result['valid']:
                logger.info(f"✅ База данных валидна, проверено таблиц: {validation_result['tables_checked']}")
            else:
                logger.warning(f"⚠️ Проблемы с базой данных: {validation_result['errors']}")

            return validation_result

        except Exception as e:
            logger.error(f"❌ Ошибка валидации БД: {e}")
            validation_result['valid'] = False
            validation_result['errors'].append(f"Ошибка валидации: {str(e)}")
            return validation_result

    async def close(self):
        """Закрытие соединений (для чистого завершения)"""
        # В aiosqlite соединения закрываются автоматически в контекстном менеджере
        pass