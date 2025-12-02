from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from datetime import datetime
import pytz
from config import ADMIN_ID, TIMEZONE, logger
from database import Database


class WarrantyScheduler:
    def __init__(self, bot, db: Database):
        self.bot = bot
        self.db = db
        self._init_scheduler()

    def _init_scheduler(self):
        """Инициализация планировщика с обработкой ошибок"""
        try:
            timezone = pytz.timezone(TIMEZONE) if TIMEZONE else pytz.UTC
            self.scheduler = AsyncIOScheduler(timezone=timezone)
            logger.info(f"Планировщик инициализирован с часовым поясом: {timezone.zone}")
        except pytz.exceptions.UnknownTimeZoneError:
            logger.warning(f"Часовой пояс '{TIMEZONE}' не найден, используем UTC")
            self.scheduler = AsyncIOScheduler(timezone=pytz.UTC)
        except Exception as e:
            logger.error(f"Ошибка инициализации планировщика: {e}")
            self.scheduler = AsyncIOScheduler()  # Без часового пояса

    async def check_warranties(self):
        """Проверка истекших гарантий с обработкой ошибок"""
        try:
            logger.info("Начало проверки гарантий...")
            expired_orders = await self.db.check_expired_warranties()

            if expired_orders:
                logger.info(f"Найдено {len(expired_orders)} истекших гарантий")

                for order_id, buyer_contact in expired_orders:
                    try:
                        message = (
                            f"⚠️ *Гарантия истекла!*\n\n"
                            f"🆔 Заказ: `{order_id}`\n"
                            f"👤 Покупатель: {buyer_contact}\n"
                            f"🕒 Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                            f"Статус изменен на 'expired'"
                        )

                        await self.bot.send_message(
                            ADMIN_ID,
                            message,
                            parse_mode='Markdown'
                        )
                        logger.info(f"Отправлено уведомление для заказа {order_id}")

                    except Exception as e:
                        logger.error(f"Ошибка отправки уведомления для {order_id}: {e}")
            else:
                logger.debug("Истекших гарантий не найдено")

        except Exception as e:
            logger.error(f"Критическая ошибка при проверке гарантий: {e}", exc_info=True)
            try:
                # Пытаемся отправить сообщение об ошибке
                error_msg = (
                    f"❌ *Ошибка проверки гарантий!*\n\n"
                    f"🕒 Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                    f"📝 Ошибка: {str(e)[:200]}"
                )
                await self.bot.send_message(ADMIN_ID, error_msg, parse_mode='Markdown')
            except:
                pass

    def start(self):
        """Запуск планировщика"""
        try:
            # Немедленная проверка при запуске
            self.scheduler.add_job(
                self.check_warranties,
                trigger='date',
                run_date=datetime.now(),
                id='initial_check'
            )

            # Периодическая проверка каждые 30 минут
            self.scheduler.add_job(
                self.check_warranties,
                IntervalTrigger(minutes=30),
                id='warranty_check',
                replace_existing=True,
                max_instances=1
            )

            self.scheduler.start()
            logger.info("✅ Планировщик запущен. Проверка гарантий каждые 30 минут.")

        except Exception as e:
            logger.error(f"❌ Ошибка запуска планировщика: {e}", exc_info=True)

    def shutdown(self):
        """Остановка планировщика"""
        try:
            if hasattr(self, 'scheduler') and self.scheduler.running:
                self.scheduler.shutdown(wait=False)
                logger.info("Планировщик остановлен")
        except Exception as e:
            logger.error(f"Ошибка остановки планировщика: {e}")