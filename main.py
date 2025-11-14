import asyncio
from datetime import datetime, timedelta
import aiosqlite
import uuid
from aiogram.filters import CommandObject
import random
import string
import time
from typing import Any, Optional
from aiogram.types import BufferedInputFile
from PIL import Image, ImageDraw, ImageFont
import os
import io
from datetime import datetime
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.types import InputMediaPhoto
from aiosqlite import Connection
import atexit
import pickle
import os
from functools import wraps
from aiogram.enums import ChatType
from contextlib import asynccontextmanager
import requests
import json
import signal
import sys
from aiogram.types import FSInputFile
import logging
from contextlib import AsyncExitStack
from aiogram import BaseMiddleware, types
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardButton, InlineKeyboardMarkup
)

# === Конфигурация ===
API_TOKEN = "8363954331:AAG_rcuhptZThNpM91iUjP0inw1UI_xpzNM"  # токен бота
ADMIN_ID = 7709387528 # id админа
ALLOWED_CHAT_ID = [
    -5047685815,  # Основной чат 1
    -5063230499,  # Основной чат 2
    -5082790681,  # Основной чат 3
    # Добавь сюда нужные ID чатов
]
DB_PATH = "casino.db"  # бд
urlchat = "https://t.me/+fsN_YxCjUCsyYjhl"  # ссылка на чат в котором работает бот
CRYPTOBOT_API_TOKEN = "485532:AABoWs5cVjP5LWNiA9u0JSJYWM3doxHkQVZ"  # токен приложения кб
CRYPTOBOT_API_URL = "https://pay.crypt.bot/api/"  # неизменный адрес для апи  кб

WITHDRAWAL_CHAT_ID = -5063230499  # ID чата для заявок на вывод
SUPPORT_CHAT_ID = -5082790681  # ID для заявок в поддержку
ADMIN_CHAT_ID = -5063230499      # ID админ-чата (опционально)

MAIN_MENU_PHOTO_PATH = "images/main.png"  # картинки
PROFILE_PHOTO_PATH = "images/profile.png"
DEPOSIT_PHOTO_PATH = "images/deposit.png"
WITHDRAW_PHOTO_PATH = "images/withdraw.png"
STATS_PHOTO_PATH = "images/stats.png"
TRANSFER_PHOTO_PATH = "images/transfer.png"
PROMO_PHOTO_PATH = "images/promo.png"
GAMES_PHOTO_PATH = "images/games.png"
INFO_PHOTO_PATH = "images/info.png"
SUPPORT_PHOTO_PATH = "images/support.png"

# Добавьте эти константы в раздел конфигурации
CAPTCHA_FOLDER = "captchas"
CAPTCHA_LENGTH = 5
CAPTCHA_WIDTH = 200
CAPTCHA_HEIGHT = 80

os.makedirs(CAPTCHA_FOLDER, exist_ok=True)

bot = Bot(token=API_TOKEN)
dp = Dispatcher()

active_games = {}
admin_reply_tracking = {}     # Добавь эту строку - для отслеживания ответов админа
player_active_game = {}  # {user_id: game_uuid}
active_support_requests = {}  # {user_id: True}
pending_dice_rolls = {}  # {game_uuid: {"creator_rolled": bool, "opponent_rolled": bool, "last_activity": datetime}}
# глобальные переменные для бэкапа
ACTIVE_GAMES_FILE = "active_games_backup.pkl"
PLAYER_ACTIVE_GAME_FILE = "player_active_game_backup.pkl"

_db_connection: Connection = None

balance_lock = asyncio.Lock()


# Добавь эту функцию перед всеми обработчиками
async def check_chat_access(handler, event, data):
    """Проверяет разрешен ли доступ боту в этот чат"""

    # Если ALLOWED_CHAT_IDS не указан, разрешаем везде
    if ALLOWED_CHAT_ID is None:
        return await handler(event, data)

    # Получаем ID чата из события
    chat_id = None
    if hasattr(event, 'chat') and event.chat:
        chat_id = event.chat.id
    elif hasattr(event, 'message') and event.message:
        chat_id = event.message.chat.id
    elif hasattr(event, 'callback_query') and event.callback_query:
        chat_id = event.callback_query.message.chat.id

    # Разрешаем личные сообщения с ботом
    if chat_id and chat_id > 0:  # Личные сообщения (положительные ID)
        return await handler(event, data)

    # Проверяем разрешенные чаты
    if chat_id in ALLOWED_CHAT_ID:
        return await handler(event, data)
    else:
        # Если чат не разрешен, просто игнорируем сообщение без ответа
        return  # Прерываем обработку


# Регистрируем мидлварь
dp.update.outer_middleware(check_chat_access)



# Добавьте в начало файла после импортов
class SimpleCache:
    """Простой кэш с TTL (временем жизни)"""

    def __init__(self):
        self._cache = {}

    def get(self, key: str) -> Optional[Any]:
        """Получить значение из кэша"""
        if key in self._cache:
            data, expiry = self._cache[key]
            if time.time() < expiry:
                return data
            else:
                # Удаляем просроченный кэш
                del self._cache[key]
        return None

    def set(self, key: str, value: Any, ttl: int = 300):
        """Установить значение в кэш (TTL в секундах)"""
        expiry = time.time() + ttl
        self._cache[key] = (value, expiry)

    def delete(self, key: str):
        """Удалить значение из кэша"""
        if key in self._cache:
            del self._cache[key]

    def clear(self):
        """Очистить весь кэш"""
        self._cache.clear()

# Создаем глобальный экземпляр кэша
cache = SimpleCache()


def cached(ttl: int = 300, key_prefix: str = ""):
    """
    Декоратор для кэширования результатов функций
    Использование: @cached(ttl=60) или @cached(ttl=300, key_prefix="users")
    """

    def decorator(func):
        async def wrapper(*args, **kwargs):
            # Улучшенное создание ключа кэша
            func_name = func.__name__

            # Обрабатываем аргументы (игнорируем self для методов)
            args_for_key = []
            for arg in args:
                if hasattr(arg, '__class__') and not isinstance(arg, (int, float, str, bool)):
                    # Пропускаем сложные объекты (кроме базовых типов)
                    continue
                args_for_key.append(str(arg))

            # Создаем ключ кэша
            cache_key_parts = []
            if key_prefix:
                cache_key_parts.append(key_prefix)
            cache_key_parts.append(func_name)

            if args_for_key:
                cache_key_parts.extend(args_for_key)

            if kwargs:
                # Добавляем только простые kwargs
                for k, v in kwargs.items():
                    if isinstance(v, (int, float, str, bool)):
                        cache_key_parts.append(f"{k}={v}")

            cache_key = ":".join(cache_key_parts)

            # Убедимся, что ключ не слишком длинный
            if len(cache_key) > 200:
                cache_key = cache_key[:200]

            # Пробуем получить из кэша
            cached_result = cache.get(cache_key)
            if cached_result is not None:
                print(f"✅ Кэш попадание: {cache_key}")
                return cached_result

            # Если нет в кэше - выполняем функцию
            print(f"❌ Кэш промах: {cache_key}")
            result = await func(*args, **kwargs)

            # Сохраняем в кэш
            cache.set(cache_key, result, ttl)
            return result

        return wrapper

    return decorator

class GracefulShutdown:
    def __init__(self, bot, dp):
        self.bot = bot
        self.dp = dp
        self._shutting_down = False

    async def shutdown(self, signum=None):
        if self._shutting_down:
            return
        self._shutting_down = True

        print(f"\n🔄 Получен сигнал завершения ({signum}). Завершаем работу gracefully...")

        try:
            # 1. Возвращаем средства из активных игр
            await self.refund_active_games()

            # 2. Останавливаем polling
            await self.dp.stop_polling()

            # 3. Закрываем соединение с БД
            await close_db_connection()

            # 4. Закрываем сессию бота
            await self.bot.session.close()

            print("✅ Бот завершил работу корректно")

        except Exception as e:
            print(f"❌ Ошибка при завершении: {e}")
        finally:
            sys.exit(0)

    async def refund_active_games(self):
        """Возвращает средства из всех активных игр, кроме удаленных"""
        print("🔄 Возвращаем средства из активных игр...")
        print(f"🔍 Всего активных игр: {len(active_games)}")

        refund_count = 0

        # Создаем копию для безопасной итерации
        games_to_process = list(active_games.items())

        for game_uuid, game in games_to_process:
            print(f"🔍 Проверяем игру {game_uuid}: completed={game.get('completed')}, deleted={game.get('deleted')}")

            # Пропускаем удаленные и завершенные игры
            if game.get("deleted"):
                print(f"⚠️ Пропускаем УДАЛЕННУЮ игру {game_uuid}")
                continue

            if game.get("completed") or game.get("completing"):
                print(f"⚠️ Пропускаем завершенную игру {game_uuid}")
                continue

            bet = game.get("bet", 0)
            print(f"🔄 Обрабатываем активную игру {game_uuid}, ставка: {bet}")

            # Возвращаем создателю (ВСЕГДА)
            creator_id = game.get("creator_id")
            if creator_id:
                creator = await get_user_safe(creator_id, "")
                if creator:
                    current_balance = creator[2]
                    new_balance = current_balance + bet
                    await update_balance(creator_id, new_balance)
                    await add_transaction(creator[1], "pvp_shutdown_refund", bet, "System", f"Game {game_uuid}")
                    refund_count += 1
                    print(f"✅ Возвращено {bet} создателю {creator_id}")

            # Возвращаем оппоненту ТОЛЬКО если игра началась (есть opponent_id и started=True)
            opponent_id = game.get("opponent_id")
            game_started = game.get("started", False)

            if opponent_id and game_started:
                opponent = await get_user_safe(opponent_id, "")
                if opponent:
                    current_balance = opponent[2]
                    new_balance = current_balance + bet
                    await update_balance(opponent_id, new_balance)
                    await add_transaction(opponent[1], "pvp_shutdown_refund", bet, "System", f"Game {game_uuid}")
                    refund_count += 1
                    print(f"✅ Возвращено {bet} оппоненту {opponent_id}")
            elif opponent_id and not game_started:
                print(f"ℹ️ Оппонент {opponent_id} есть, но игра не началась - возврат не требуется")

            # Помечаем игру как завершенную
            game["completed"] = True

        # Очищаем словари активных игр
        active_games.clear()
        player_active_game.clear()

        print(f"✅ Возвращено средств из {refund_count} транзакций")
#
async def get_withdrawal_chat_id():
    """Получает ID чата для заявок на вывод"""
    return WITHDRAWAL_CHAT_ID if WITHDRAWAL_CHAT_ID else ADMIN_ID

async def get_support_chat_id():
    """Получает ID чата для обращений в поддержку"""
    return SUPPORT_CHAT_ID if SUPPORT_CHAT_ID else ADMIN_ID

async def get_admin_chat_id():
    """Получает ID админ-чата"""
    return ADMIN_CHAT_ID if ADMIN_CHAT_ID else ADMIN_ID
#
async def create_profit_stats_table():
    """Создает таблицу для статистики прибыли если её нет"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS game_profit_stats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date DATE NOT NULL UNIQUE,
                total_bets DECIMAL(15, 2) DEFAULT 0,
                total_wins DECIMAL(15, 2) DEFAULT 0,
                total_commission DECIMAL(15, 2) DEFAULT 0,
                net_profit DECIMAL(15, 2) DEFAULT 0,
                games_count INTEGER DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()
        print("✅ Таблица game_profit_stats создана/проверена")
#
async def backup_active_games_sync():
    """Синхронный бэкап активных игр (работает при экстренном завершении)"""
    try:
        # Бэкап active_games
        with open(ACTIVE_GAMES_FILE, 'wb') as f:
            pickle.dump(dict(active_games), f)

        # Бэкап player_active_game
        with open(PLAYER_ACTIVE_GAME_FILE, 'wb') as f:
            pickle.dump(dict(player_active_game), f)

        print("💾 Экстренный бэкап активных игр выполнен")
    except Exception as e:
        print(f"❌ Ошибка экстренного бэкапа: {e}")


async def restore_active_games_from_backup():
    """Восстанавливает игры из бэкапа при запуске"""
    try:
        print("🔄 Восстановление игр из бэкапа...")

        async with db_connection() as db:
            async with db.execute("SELECT game_uuid, game_data FROM active_games_backup") as c:
                games = await c.fetchall()

            restored_count = 0
            for game_uuid, game_data in games:
                try:
                    game = json.loads(game_data)

                    # Восстанавливаем только НЕ завершенные и НЕ возвращенные игры
                    if game.get("completed") or game.get("refunded") or game.get("deleted"):
                        print(f"⚠️ Игра {game_uuid} завершена/возвращена/удалена, пропускаем")
                        continue

                    # Восстанавливаем игру
                    active_games[game_uuid] = game

                    # Восстанавливаем ссылки пользователей
                    creator_id = game.get("creator_id")
                    if creator_id:
                        player_active_game[creator_id] = game_uuid
                        print(f"🔗 Создатель {creator_id} → игра {game_uuid}")

                    opponent_id = game.get("opponent_id")
                    if opponent_id:
                        player_active_game[opponent_id] = game_uuid
                        print(f"🔗 Оппонент {opponent_id} → игра {game_uuid}")

                    restored_count += 1

                    # Детальная информация об игре
                    bet = game.get("bet", 0)
                    has_opponent = bool(opponent_id)
                    results = game.get("results", {})

                    print(
                        f"✅ Восстановлена игра {game_uuid}: ставка {bet} ₽, оппонент: {'да' if has_opponent else 'нет'}, броски: {len(results)}")

                except Exception as e:
                    print(f"⚠️ Ошибка восстановления игры {game_uuid}: {e}")

            print(f"✅ Восстановлено {restored_count} активных игр из бэкапа")

    except Exception as e:
        print(f"⚠️ Ошибка при восстановлении игр: {e}")


async def debug_game_info(game_uuid: str, game: dict):
    """Детальная отладочная информация об игре"""
    creator_id = game.get("creator_id")
    opponent_id = game.get("opponent_id")
    bet = game.get("bet", 0)
    results = game.get("results", {})

    print(f"🔍 ДЕТАЛИ ИГРЫ {game_uuid}:")
    print(f"   • Создатель: {creator_id}")
    print(f"   • Оппонент: {opponent_id}")
    print(f"   • Ставка: {bet} ₽")
    print(f"   • Броски: {results}")
    print(f"   • Завершена: {game.get('completed', False)}")
    print(f"   • Удалена: {game.get('deleted', False)}")

    # Проверяем балансы пользователей
    if creator_id:
        creator = await get_user_safe(creator_id, "")
        if creator:
            print(f"   • Баланс создателя: {creator[2]} ₽")

    if opponent_id:
        opponent = await get_user_safe(opponent_id, "")
        if opponent:
            print(f"   • Баланс оппонента: {opponent[2]} ₽")

# Добавьте функцию для проверки и возврата средств при запуске
async def refund_incomplete_games_on_startup():
    """Возвращает средства из незавершенных игр при запуске бота"""
    try:
        print("🔄 Проверка незавершенных игр для возврата средств...")

        # Восстанавливаем игры из бэкапа
        await restore_active_games_from_backup()

        refund_count = 0
        total_refunded = 0
        games_to_refund = []

        print(f"🔍 Анализируем {len(active_games)} активных игр...")

        # Анализируем каждую игру для определения статуса
        for game_uuid, game in list(active_games.items()):
            print(f"🔍 Проверяем игру {game_uuid}...")
            await debug_game_info(game_uuid, game)

            if await should_refund_game(game_uuid, game):
                print(f"🎯 Игра {game_uuid} помечена для возврата")
                games_to_refund.append((game_uuid, game))
            else:
                print(f"❌ Игра {game_uuid} НЕ подлежит возврату")

        print(f"🎯 Найдено {len(games_to_refund)} игр для возврата")

        # Обрабатываем возвраты
        for game_uuid, game in games_to_refund:
            print(f"💸 Обрабатываем возврат для игры {game_uuid}...")
            if await process_game_refund(game_uuid, game):
                refund_count += 1
                bet = game.get("bet", 0)
                refund_amount = bet * (2 if game.get("opponent_id") else 1)
                total_refunded += refund_amount
                print(f"✅ Возврат для игры {game_uuid} успешен: {refund_amount} ₽")
            else:
                print(f"❌ Ошибка возврата для игры {game_uuid}")

        # Очищаем обработанные игры
        await cleanup_refunded_games()

        print(f"✅ Возврат завершен. Обработано игр: {refund_count}, Возвращено: {total_refunded} ₽")

    except Exception as e:
        print(f"❌ Ошибка при возврате средств: {e}")


async def should_refund_game(game_uuid: str, game: dict) -> bool:
    """Определяет, нужно ли возвращать средства за игру"""

    # 1. Пропускаем уже завершенные игры
    if game.get("completed") or game.get("completing"):
        print(f"⚠️ Игра {game_uuid} уже завершена, пропускаем")
        return False

    # 2. Пропускаем удаленные игры
    if game.get("deleted"):
        print(f"⚠️ Игра {game_uuid} удалена, пропускаем")
        return False

    # 3. Пропускаем игры, которые система уже обработала
    if await is_game_processed_by_system(game_uuid):
        print(f"⚠️ Игра {game_uuid} обработана системой, пропускаем")
        return False

    # 4. Проверяем статус игры для возврата
    return await check_game_refund_status(game_uuid, game)


async def check_game_refund_status(game_uuid: str, game: dict) -> bool:
    """Проверяет статус игры для определения необходимости возврата"""

    has_opponent = bool(game.get("opponent_id"))
    results = game.get("results", {})
    creator_id = game.get("creator_id")
    opponent_id = game.get("opponent_id")

    # Случай 1: Оппонент не присоединился - возвращаем ТОЛЬКО создателю
    if not has_opponent:
        print(f"🎯 Игра {game_uuid}: оппонент не присоединился - ВОЗВРАТ создателю")
        return True

    # Случай 2: Оба игрока сделали броски - игра должна быть завершена системой
    if creator_id in results and opponent_id in results:
        print(f"⚠️ Игра {game_uuid}: оба игрока бросили, но игра не завершена")
        # Помечаем для завершения системой, а не возврата
        await mark_game_for_completion(game_uuid)
        return False

    # Случай 3: Только один игрок сделал бросок - возвращаем ОБОИМ
    if (creator_id in results) != (opponent_id in results):
        print(f"🎯 Игра {game_uuid}: только один игрок бросил - ВОЗВРАТ ОБОИМ")
        return True

    # Случай 4: Никто не сделал бросков (игра началась, но бросков нет) - возвращаем ОБОИМ
    if has_opponent and not results:
        print(f"🎯 Игра {game_uuid}: игра началась, но бросков нет - ВОЗВРАТ ОБОИМ")
        return True

    # Случай 5: Любая другая незавершенная игра - возвращаем ОБОИМ
    print(f"🎯 Игра {game_uuid}: незавершенная игра - ВОЗВРАТ ОБОИМ")
    return True


async def process_game_refund(game_uuid: str, game: dict) -> bool:
    """Обрабатывает возврат средств за игру"""
    try:
        bet = game.get("bet", 0)
        creator_id = game.get("creator_id")
        opponent_id = game.get("opponent_id")
        has_opponent = bool(opponent_id)

        print(f"🔄 Возвращаем средства из игры {game_uuid}, ставка: {bet} ₽")
        print(f"   • Создатель: {creator_id}")
        print(f"   • Оппонент: {opponent_id}")
        print(f"   • Оппонент присоединился: {has_opponent}")

        refunded_to = []

        # ВОЗВРАТ СОЗДАТЕЛЮ (всегда)
        if creator_id:
            creator = await get_user_safe(creator_id, "")
            if creator:
                current_balance = creator[2]
                new_balance = current_balance + bet
                await update_balance(creator_id, new_balance)
                await add_transaction(
                    creator[1],
                    "pvp_startup_refund",
                    bet,
                    "System",
                    f"Незавершенная игра: {game_uuid}"
                )
                refunded_to.append(f"создатель {creator_id}")
                print(f"✅ Возвращено {bet} ₽ создателю {creator_id} (баланс: {current_balance} → {new_balance})")
            else:
                print(f"❌ Создатель {creator_id} не найден в базе")

        # ВОЗВРАТ ОППОНЕНТУ (только если он присоединился)
        if opponent_id and has_opponent:
            opponent = await get_user_safe(opponent_id, "")
            if opponent:
                current_balance = opponent[2]
                new_balance = current_balance + bet
                await update_balance(opponent_id, new_balance)
                await add_transaction(
                    opponent[1],
                    "pvp_startup_refund",
                    bet,
                    "System",
                    f"Незавершенная игра: {game_uuid}"
                )
                refunded_to.append(f"оппонент {opponent_id}")
                print(f"✅ Возвращено {bet} ₽ оппоненту {opponent_id} (баланс: {current_balance} → {new_balance})")
            else:
                print(f"❌ Оппонент {opponent_id} не найден в базе")
        elif opponent_id and not has_opponent:
            print(f"ℹ️ Оппонент {opponent_id} есть, но игра не началась - возврат не требуется")

        print(f"📋 Игра {game_uuid}: возвращено {', '.join(refunded_to)}")

        # Помечаем игру как возвращенную
        game["refunded"] = True
        game["completed"] = True

        return True

    except Exception as e:
        print(f"❌ Ошибка возврата средств для игры {game_uuid}: {e}")
        return False


@dp.message(Command("debug_refund"))
async def debug_refund_cmd(msg: Message):
    """Принудительная проверка возвратов (только для админа)"""
    user = await get_user_safe(msg.from_user.id, msg.from_user.username)
    if user[5] != 1:
        return await msg.answer("❌ Нет доступа.")

    await msg.answer("🔄 Запуск детальной проверки возвратов...")
    await refund_incomplete_games_on_startup()
    await msg.answer("✅ Проверка завершена")

async def is_game_processed_by_system(game_uuid: str) -> bool:
    """Проверяет, была ли игра обработана системой"""
    try:
        # Проверяем в транзакциях наличие записей о завершении игры
        async with db_connection() as db:
            async with db.execute(
                    "SELECT COUNT(*) FROM transactions WHERE result LIKE ? AND type IN ('pvp_game', 'pvp_game_refund')",
                    (f"%{game_uuid}%",)
            ) as c:
                result = await c.fetchone()
                return result[0] > 0 if result else False
    except Exception as e:
        print(f"⚠️ Ошибка проверки обработки игры {game_uuid}: {e}")
        return False


async def mark_game_for_completion(game_uuid: str):
    """Помечает игру для завершения системой"""
    try:
        game = active_games.get(game_uuid)
        if game:
            game["needs_completion"] = True
            print(f"📝 Игра {game_uuid} помечена для завершения системой")
    except Exception as e:
        print(f"❌ Ошибка пометки игры для завершения: {e}")


async def get_refund_summary():
    """Показывает статистику по возвратам"""
    try:
        total_games = len(active_games)
        refund_candidates = 0
        completion_candidates = 0

        for game_uuid, game in active_games.items():
            if await should_refund_game(game_uuid, game):
                refund_candidates += 1
            elif game.get("needs_completion"):
                completion_candidates += 1

        print(f"📊 Статистика возвратов:")
        print(f"• Всего игр: {total_games}")
        print(f"• К возврату: {refund_candidates}")
        print(f"• К завершению: {completion_candidates}")

    except Exception as e:
        print(f"❌ Ошибка получения статистики: {e}")


# Можно вызвать эту функцию для отладки
# await get_refund_summary()

async def cleanup_refunded_games():
    """Очищает возвращенные игры из памяти и БД"""
    try:
        games_to_remove = []

        for game_uuid, game in list(active_games.items()):
            if game.get("refunded") or game.get("completed"):
                games_to_remove.append(game_uuid)

        for game_uuid in games_to_remove:
            # Удаляем из активных игр
            if game_uuid in active_games:
                del active_games[game_uuid]

            # Удаляем ссылки игроков
            game = active_games.get(game_uuid, {})
            creator_id = game.get("creator_id")
            opponent_id = game.get("opponent_id")

            if creator_id and creator_id in player_active_game:
                del player_active_game[creator_id]
            if opponent_id and opponent_id in player_active_game:
                del player_active_game[opponent_id]

            # Удаляем из бэкапа
            await remove_game_from_backup(game_uuid)

        print(f"🧹 Очищено {len(games_to_remove)} возвращенных игр")

    except Exception as e:
        print(f"❌ Ошибка очистки игр: {e}")


async def remove_game_from_backup(game_uuid: str):
    """Удаляет игру из бэкапа"""
    try:
        async with db_connection() as db:
            await db.execute("DELETE FROM active_games_backup WHERE game_uuid = ?", (game_uuid,))
            await db.commit()
    except Exception as e:
        print(f"⚠️ Ошибка удаления игры {game_uuid} из бэкапа: {e}")


async def complete_pending_games():
    """Завершает игры, где оба игрока сделали броски"""
    try:
        completion_count = 0

        for game_uuid, game in list(active_games.items()):
            if game.get("needs_completion") and not game.get("completed"):
                print(f"🎮 Завершаем игру {game_uuid} с бросками обоих игроков")
                await check_and_complete_game(game_uuid)
                completion_count += 1

        if completion_count > 0:
            print(f"✅ Завершено {completion_count} игр с бросками")

    except Exception as e:
        print(f"❌ Ошибка завершения ожидающих игр: {e}")


# Обновленная функция запуска
async def startup_processing():
    """Обработка при запуске бота"""
    try:
        print("🚀 Запуск обработки незавершенных игр...")

        # 1. Восстанавливаем игры из бэкапа
        await restore_active_games_from_backup()

        # 2. Возвращаем средства за незавершенные игры
        await refund_incomplete_games_on_startup()

        # 3. Завершаем игры, где оба игрока бросили
        await complete_pending_games()

        # 4. Очищаем бэкап
        await clear_backup_games()

        print("✅ Обработка при запуске завершена")

    except Exception as e:
        print(f"❌ Ошибка при запуске: {e}")
#

#
async def force_clear_backup():
    """Гарантированно очищает бэкап игр"""
    try:
        async with db_connection() as db:
            await db.execute("DELETE FROM active_games_backup")
            await db.execute("DELETE FROM game_transactions WHERE creator_refunded = 0 OR opponent_refunded = 0")
            await db.commit()
            print("✅ Бэкап игр гарантированно очищен")
    except Exception as e:
        print(f"⚠️ Ошибка при очистке бэкапа: {e}")


#
async def get_backup_games_count():
    """Возвращает количество игр в бэкапе"""
    try:
        async with db_connection() as db:
            async with db.execute("SELECT COUNT(*) FROM active_games_backup") as c:
                result = await c.fetchone()
                return result[0] if result else 0
    except Exception as e:
        print(f"⚠️ Ошибка при проверке бэкапа: {e}")
        return 0


#
async def restore_all_unfinished_games():
    """Восстанавливает ВСЕ незавершенные игры из бэкапа, кроме удаленных"""
    try:
        async with db_connection() as db:
            async with db.execute("SELECT game_uuid, game_data FROM active_games_backup") as c:
                games = await c.fetchall()

            restored_count = 0

            for game_uuid, game_data in games:
                try:
                    game = json.loads(game_data)

                    # ВАЖНОЕ ИЗМЕНЕНИЕ: Восстанавливаем ТОЛЬКО незавершенные и НЕудаленные игры
                    if game.get("completed") or game.get("deleted"):
                        print(f"⚠️ Игра {game_uuid} завершена или удалена, пропускаем восстановление")
                        continue

                    # Восстанавливаем игру
                    active_games[game_uuid] = game

                    # Восстанавливаем ссылки пользователей
                    creator_id = game.get("creator_id")
                    if creator_id:
                        player_active_game[creator_id] = game_uuid

                    opponent_id = game.get("opponent_id")
                    if opponent_id:
                        player_active_game[opponent_id] = game_uuid

                    restored_count += 1
                    print(f"✅ Восстановлена незавершенная игра {game_uuid}")

                except Exception as e:
                    print(f"⚠️ Ошибка восстановления игры {game_uuid}: {e}")

            print(f"✅ Восстановлено {restored_count} незавершенных игр из бэкапа")

    except Exception as e:
        print(f"⚠️ Ошибка при восстановлении игр: {e}")


#
async def restore_recent_active_games():
    """Восстанавливает только свежие активные игры из бэкапа (последние 30 минут)"""
    try:
        async with db_connection() as db:
            async with db.execute("SELECT game_uuid, game_data FROM active_games_backup") as c:
                games = await c.fetchall()

            restored_count = 0
            current_time = datetime.now()

            for game_uuid, game_data in games:
                try:
                    game = json.loads(game_data)

                    # Пропускаем завершенные игры
                    if game.get("completed") or game.get("completing"):
                        print(f"⚠️ Игра {game_uuid} завершена, пропускаем восстановление")
                        continue

                    # Проверяем время создания игры
                    created_at_str = game.get('created_at', current_time.isoformat())
                    created_at = datetime.fromisoformat(created_at_str)

                    # Восстанавливаем только игры, созданные в последние 30 минут
                    if (current_time - created_at).total_seconds() > 1800:  # 30 минут
                        print(
                            f"⚠️ Игра {game_uuid} устарела ({((current_time - created_at).total_seconds() / 60):.0f} мин), пропускаем")
                        continue

                    # Восстанавливаем игру
                    active_games[game_uuid] = game

                    # Восстанавливаем ссылки пользователей
                    creator_id = game.get("creator_id")
                    if creator_id:
                        player_active_game[creator_id] = game_uuid

                    opponent_id = game.get("opponent_id")
                    if opponent_id:
                        player_active_game[opponent_id] = game_uuid

                    restored_count += 1
                    print(
                        f"✅ Восстановлена активная игра {game_uuid} (возраст: {((current_time - created_at).total_seconds() / 60):.0f} мин)")

                except Exception as e:
                    print(f"⚠️ Ошибка восстановления игры {game_uuid}: {e}")

            # Очищаем бэкап после восстановления
            await db.execute("DELETE FROM active_games_backup")
            await db.commit()

            print(f"✅ Восстановлено {restored_count} свежих активных игр из бэкапа")

    except Exception as e:
        print(f"⚠️ Ошибка при восстановлении игр: {e}")
        # Если таблицы нет - это нормально, просто продолжаем
        if "no such table" not in str(e):
            raise e


#
async def clear_backup_games():
    """Очищает все игры из бэкапа при запуске"""
    try:
        async with db_connection() as db:
            await db.execute("DELETE FROM active_games_backup")
            await db.execute("DELETE FROM game_transactions WHERE creator_refunded = 0 OR opponent_refunded = 0")
            await db.commit()
            print("✅ Бэкап игр и незавершенные транзакции очищены")
    except Exception as e:
        print(f"⚠️ Ошибка при очистке бэкапа: {e}")


# Добавьте эту функцию для инициализации обработчиков сигналов
async def setup_graceful_shutdown(bot, dp):
    shutdown_handler = GracefulShutdown(bot, dp)

    # Регистрируем обработчики сигналов
    for sig in [signal.SIGINT, signal.SIGTERM]:
        signal.signal(sig, lambda s, f: asyncio.create_task(shutdown_handler.shutdown(s)))

    return shutdown_handler


# Также добавьте функцию для периодического бэкапа активных игр
async def backup_active_games():
    """Периодически сохраняет активные игры в бэкап"""
    while True:
        await asyncio.sleep(300)  # Каждые 5 минут

        try:
            async with db_connection() as db:
                # Очищаем старый бэкап
                await db.execute("DELETE FROM active_games_backup")

                backup_count = 0
                # Сохраняем только НЕзавершенные и НЕудаленные активные игры
                for game_uuid, game in active_games.items():
                    if not game.get("completed") and not game.get("deleted") and not game.get("completing"):
                        # Убедимся, что все важные поля сохранены
                        backup_game = {
                            "id": game_uuid,
                            "type": game.get("type"),
                            "creator_id": game.get("creator_id"),
                            "creator_name": game.get("creator_name"),
                            "bet": game.get("bet"),
                            "opponent_id": game.get("opponent_id"),  # ВАЖНО: сохраняем оппонента
                            "opponent_name": game.get("opponent_name"),
                            "started": game.get("started"),
                            "results": game.get("results", {}),
                            "created_at": game.get("created_at"),
                            "last_activity": game.get("last_activity")
                        }

                        await db.execute("""
                                         INSERT INTO active_games_backup
                                             (game_uuid, game_data, created_at)
                                         VALUES (?, ?, ?)
                                         """, (game_uuid, json.dumps(backup_game), datetime.now().isoformat()))
                        backup_count += 1

                await db.commit()
                if backup_count > 0:
                    print(f"💾 Бэкап сохранен. Игр в бэкапе: {backup_count}")
                else:
                    print("💾 Бэкап пуст (нет активных игр)")

        except Exception as e:
            print(f"⚠️ Ошибка при бэкапе игр: {e}")


async def graceful_shutdown_handler():
    """Обработчик graceful shutdown - сохраняет игры"""
    print("🔄 Начало graceful shutdown...")

    try:
        # 1. Сохраняем все активные игры в бэкап
        await backup_active_games_sync()

        # 2. НЕ возвращаем средства здесь - это будет сделано при следующем запуске
        print("💾 Игры сохранены в бэкап для обработки при следующем запуске")

        # 3. Останавливаем бота
        await dp.stop_polling()
        await close_db_connection()

        print("✅ Graceful shutdown завершен")

    except Exception as e:
        print(f"❌ Ошибка при graceful shutdown: {e}")


# Добавьте таблицу для бэкапа в функцию init_db()
async def init_db():
    async with db_connection() as db:
        # Таблица для настроек комиссии
        # Таблица для учета комиссионных доходов
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS commission_earnings
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             user_id
                             INTEGER,
                             username
                             TEXT,
                             game_type
                             TEXT,
                             bet_amount
                             REAL,
                             commission_amount
                             REAL,
                             created_at
                             TEXT
                         )
                         """)
        #
        await db.execute("""
                        CREATE TABLE IF NOT EXISTS game_profit_stats
                        (
                            id
                            INTEGER
                            PRIMARY
                            KEY
                            AUTOINCREMENT,
                            date
                            DATE
                            NOT
                            NULL,
                            total_bets
                            DECIMAL(15, 2)
                            DEFAULT
                            0,
                            total_wins
                            DECIMAL(15, 2)
                            DEFAULT
                            0,
                            total_commission
                            DECIMAL(15, 2)
                            DEFAULT
                            0,
                            net_profit
                            DECIMAL(15, 2)
                            DEFAULT
                            0,
                            games_count
                            INTEGER
                            DEFAULT
                            0,
                            created_at
                            DATETIME
                            DEFAULT
                            CURRENT_TIMESTAMP
                        )
                        """)
        #
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS users
                         (
                             user_id
                             INTEGER
                             PRIMARY
                             KEY,
                             username
                             TEXT,
                             balance
                             REAL
                             DEFAULT
                             5.0,
                             wins
                             INTEGER
                             DEFAULT
                             0,
                             losses
                             INTEGER
                             DEFAULT
                             0,
                             admin
                             INTEGER
                             DEFAULT
                             0,
                             wagering_requirement
                             REAL
                             DEFAULT
                             0.0,
                             total_deposits
                             REAL
                             DEFAULT
                             0.0,
                             new_user_flag
                             INTEGER
                             DEFAULT
                             1
                         )
                         """)
        #
        # Таблица для настроек комиссии (ДОБАВЬТЕ ЭТО)
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS game_commission
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             CHECK
                         (
                             id =
                             1
                         ),
                             commission_rate REAL DEFAULT 0.15,
                             updated_at TEXT
                             )
                         """)

        # Инициализируем значение по умолчанию
        await db.execute("INSERT OR IGNORE INTO game_commission (id, commission_rate, updated_at) VALUES (1, 0.15, ?)",
                         (datetime.now().isoformat(),))

        await db.commit()
        # Таблица для бэкапа активных игр (ДОБАВЬТЕ ЭТО)
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS active_games_backup
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             game_uuid
                             TEXT
                             UNIQUE,
                             game_data
                             TEXT,
                             created_at
                             TEXT
                         )
                         """)
        # Таблица для отслеживания активных игр и их статуса
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS game_transactions
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             game_uuid
                             TEXT
                             UNIQUE,
                             creator_id
                             INTEGER,
                             opponent_id
                             INTEGER,
                             bet_amount
                             REAL,
                             creator_refunded
                             INTEGER
                             DEFAULT
                             0,
                             opponent_refunded
                             INTEGER
                             DEFAULT
                             0,
                             game_created
                             TEXT,
                             last_updated
                             TEXT
                         )
                         """)

        await db.commit()
        # Таблица для бэкапа активных игр
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS active_games_backup
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             game_uuid
                             TEXT
                             UNIQUE,
                             game_data
                             TEXT,
                             created_at
                             TEXT
                         )
                         """)

        await db.commit()


#
async def get_commission_stats():
    """Получает статистику комиссионных доходов"""
    now = datetime.now()
    day_ago = now - timedelta(hours=24)
    month_ago = now - timedelta(days=30)

    async with db_connection() as db:
        # За последние 24 часа
        async with db.execute(
                "SELECT SUM(commission_amount) FROM commission_earnings WHERE created_at > ?",
                (day_ago.isoformat(),)
        ) as c:
            daily_result = await c.fetchone()
            daily_commission = daily_result[0] or 0.0

        # За последние 30 дней
        async with db.execute(
                "SELECT SUM(commission_amount) FROM commission_earnings WHERE created_at > ?",
                (month_ago.isoformat(),)
        ) as c:
            monthly_result = await c.fetchone()
            monthly_commission = monthly_result[0] or 0.0

        # За все время
        async with db.execute("SELECT SUM(commission_amount) FROM commission_earnings") as c:
            total_result = await c.fetchone()
            total_commission = total_result[0] or 0.0

    return {
        'daily': daily_commission,
        'monthly': monthly_commission,
        'total': total_commission
    }


#
async def record_commission_earning(user_id: int, username: str, game_type: str, bet_amount: float,
                                    commission_amount: float):
    """Записывает комиссионный доход от игры"""
    async with db_connection() as db:
        await db.execute("""
                         INSERT INTO commission_earnings (user_id, username, game_type, bet_amount, commission_amount,
                                                          created_at)
                         VALUES (?, ?, ?, ?, ?, ?)
                         """, (user_id, username, game_type, bet_amount, commission_amount, datetime.now().isoformat()))
        await db.commit()


async def clear_user_cache(user_id: int):
    """Очистить кэш для конкретного пользователя"""
    # Удаляем все ключи, связанные с пользователем
    cache_keys_to_delete = []
    for key in cache._cache.keys():
        if f"user_id={user_id}" in key or f":{user_id}:" in key:
            cache_keys_to_delete.append(key)

    for key in cache_keys_to_delete:
        cache.delete(key)

    print(f"🧹 Очищен кэш для пользователя {user_id}")


async def clear_promo_cache():
    """Очистить кэш промокодов"""
    cache_keys_to_delete = []
    for key in cache._cache.keys():
        if "promo:" in key:
            cache_keys_to_delete.append(key)

    for key in cache_keys_to_delete:
        cache.delete(key)

    print("🧹 Очищен кэш промокодов")


async def get_cache_stats():
    """Получить статистику кэша"""
    total_items = len(cache._cache)
    valid_items = 0

    for key, (value, expiry) in cache._cache.items():
        if time.time() < expiry:
            valid_items += 1

    return {
        "total_items": total_items,
        "valid_items": valid_items,
        "expired_items": total_items - valid_items
    }
#
async def complete_pvp_game(game_id: str, winner_id: int = None):
    """Завершает PvP игру и очищает из памяти"""
    # Обновляем статус в БД
    async with aiosqlite.connect(DB_PATH) as db:
        if winner_id:
            await db.execute(
                "UPDATE pvp_games SET status = 'completed', winner_id = ? WHERE id = ?",
                (winner_id, game_id)
            )
        else:
            await db.execute(
                "UPDATE pvp_games SET status = 'cancelled' WHERE id = ?",
                (game_id,)
            )
        await db.commit()

    # Очищаем из памяти
    if game_id in active_games:
        del active_games[game_id]
    if game_id in game_creation_times:
        del game_creation_times[game_id]

    print(f"🎯 Игра {game_id} завершена и очищена из памяти")


async def cancel_expired_game(game_id: str):
    """Отменяет просроченную игру"""
    # Возвращаем ставку создателю
    if game_id in active_games:
        game_data = active_games[game_id]
        creator_id = game_data["creator_id"]
        bet = game_data["bet"]

        # Возвращаем средства
        user = await get_user_safe(creator_id, "")
        if user:
            new_balance = user[2] + bet
            await update_balance(creator_id, new_balance)
            await add_transaction(user[1], "game_refund", bet, "PvP", "Игра отменена (таймаут)")

    # Завершаем игру
    await complete_pvp_game(game_id)
#
async def get_game_commission():
    """Получает текущую комиссию за игры"""
    try:
        async with db_connection() as db:
            async with db.execute("SELECT commission_rate FROM game_commission WHERE id = 1") as c:
                result = await c.fetchone()
                if result:
                    return result[0]
                else:
                    # Если записи нет, создаем ее
                    await db.execute(
                        "INSERT INTO game_commission (id, commission_rate, updated_at) VALUES (1, 0.15, ?)",
                        (datetime.now().isoformat(),)
                    )
                    await db.commit()
                    return 0.15  # 15% по умолчанию
    except Exception as e:
        print(f"❌ Ошибка при получении комиссии: {e}")
        return 0.15  # Возвращаем значение по умолчанию при ошибке


#
async def update_game_commission(commission_rate: float):
    """Обновляет комиссию за игры"""
    try:
        async with db_connection() as db:
            await db.execute(
                "UPDATE game_commission SET commission_rate = ?, updated_at = ? WHERE id = 1",
                (commission_rate, datetime.now().isoformat())
            )
            await db.commit()
            print(f"✅ Комиссия обновлена: {commission_rate * 100}%")
    except Exception as e:
        print(f"❌ Ошибка при обновлении комиссии: {e}")


#
async def record_game_transaction(game_uuid: str, creator_id: int, bet_amount: float, opponent_id: int = None):
    """Записывает информацию о списанных средствах в игре"""
    async with db_connection() as db:
        await db.execute("""
            INSERT OR REPLACE INTO game_transactions 
            (game_uuid, creator_id, opponent_id, bet_amount, game_created, last_updated)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (game_uuid, creator_id, opponent_id, bet_amount,
              datetime.now().isoformat(), datetime.now().isoformat()))
        await db.commit()


# Функция для обновления статуса оппонента
async def update_opponent_in_transaction(game_uuid: str, opponent_id: int):
    """Обновляет информацию об оппоненте в транзакции"""
    async with db_connection() as db:
        await db.execute("""
                         UPDATE game_transactions
                         SET opponent_id  = ?,
                             last_updated = ?
                         WHERE game_uuid = ?
                         """, (opponent_id, datetime.now().isoformat(), game_uuid))
        await db.commit()


#
async def mark_refund_completed(game_uuid: str, user_type: str):
    """Помечает, что средства были возвращены"""
    async with db_connection() as db:
        if user_type == "creator":
            await db.execute("UPDATE game_transactions SET creator_refunded = 1 WHERE game_uuid = ?", (game_uuid,))
        elif user_type == "opponent":
            await db.execute("UPDATE game_transactions SET opponent_refunded = 1 WHERE game_uuid = ?", (game_uuid,))
        await db.commit()


#
async def update_balance_safe(user_id: int, new_balance: float):
    """Безопасное обновление баланса с блокировкой"""
    async with balance_lock:
        await update_balance(user_id, new_balance)


async def get_game_status(game_uuid):
    """Получает статус игры из БД"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT status FROM pvp_games WHERE id = ?", (game_uuid,)) as c:
                result = await c.fetchone()
                return result[0] if result else "active"
    except Exception as e:
        print(f"❌ Ошибка получения статуса игры: {e}")
        return "active"


async def mark_game_completed(game_uuid):
    """Помечает игру как завершенную в БД"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE pvp_games SET status = 'completed' WHERE id = ?", (game_uuid,))
            await db.commit()
    except Exception as e:
        print(f"❌ Ошибка пометки игры как завершенной: {e}")
#
@dp.message(Command("force_refund"))
async def force_refund_cmd(msg: Message):
    """Принудительная проверка зависших игр (только для админа)"""
    user = await get_user_safe(msg.from_user.id, msg.from_user.username)
    if user[5] != 1:
        return await msg.answer("❌ Нет доступа.")

    await msg.answer("🔄 Запуск принудительной проверки зависших игр...")
    await refund_stuck_games()
    await msg.answer("✅ Проверка завершена")


#
async def is_creator_refunded(game_uuid: str) -> bool:
    """Проверяет, возвращены ли средства создателю"""
    async with db_connection() as db:
        async with db.execute("SELECT creator_refunded FROM game_transactions WHERE game_uuid = ?", (game_uuid,)) as c:
            result = await c.fetchone()
            return result and result[0] == 1 if result else False


async def is_opponent_refunded(game_uuid: str) -> bool:
    """Проверяет, возвращены ли средства оппоненту"""
    async with db_connection() as db:
        async with db.execute("SELECT opponent_refunded FROM game_transactions WHERE game_uuid = ?", (game_uuid,)) as c:
            result = await c.fetchone()
            return result and result[0] == 1 if result else False


# Добавьте функцию восстановления игр при запуске
async def restore_active_games():
    """Восстанавливает активные игры из бэкапа при запуске"""
    try:
        async with db_connection() as db:
            async with db.execute("SELECT game_uuid, game_data FROM active_games_backup") as c:
                games = await c.fetchall()

            restored_count = 0
            for game_uuid, game_data in games:
                try:
                    game = json.loads(game_data)

                    # ИГНОРИРУЕМ игры, которые уже были завершены системой
                    if game.get("completed") or game.get("completing"):
                        print(f"⚠️ Игра {game_uuid} уже завершена, пропускаем")
                        continue

                    # Проверяем, не устарела ли игра (больше 1 часа)
                    game_time = datetime.fromisoformat(game.get('created_at', datetime.now().isoformat()))
                    if (datetime.now() - game_time).total_seconds() > 3600:
                        print(f"⚠️ Игра {game_uuid} устарела, пропускаем")
                        continue

                    # Восстанавливаем игру
                    active_games[game_uuid] = game

                    # Восстанавливаем ссылки пользователей
                    creator_id = game.get("creator_id")
                    if creator_id:
                        player_active_game[creator_id] = game_uuid

                    opponent_id = game.get("opponent_id")
                    if opponent_id:
                        player_active_game[opponent_id] = game_uuid

                    restored_count += 1
                    print(f"✅ Восстановлена активная игра {game_uuid}")

                except Exception as e:
                    print(f"⚠️ Ошибка восстановления игры {game_uuid}: {e}")

            # Очищаем бэкап после восстановления
            await db.execute("DELETE FROM active_games_backup")
            await db.commit()

            print(f"✅ Восстановлено {restored_count} активных игр из бэкапа")

    except Exception as e:
        print(f"⚠️ Ошибка при восстановлении игр: {e}")


def get_display_name(user):
    """
    Возвращает имя пользователя в формате:
    - @username, если есть
    - Иначе имя (first_name)
    """
    if getattr(user, "username", None):
        return f"@{user.username}"
    if getattr(user, "first_name", None):
        return user.first_name
    return "Игрок"


@asynccontextmanager
async def db_connection():
    """Асинхронный контекстный менеджер для работы с БД"""
    connection = await aiosqlite.connect(DB_PATH)
    try:
        # Включаем оптимизации для параллельной работы
        await connection.execute("PRAGMA journal_mode=WAL")
        await connection.execute("PRAGMA synchronous=NORMAL")
        await connection.execute("PRAGMA busy_timeout=5000")
        yield connection
    finally:
        await connection.commit()
        await connection.close()


def normalize_emoji(emoji):
    """Нормализует эмодзи для сравнения"""
    return emoji.replace('\ufe0f', '').strip()


def with_db_connection(func):
    """Декоратор для автоматического управления соединением с БД"""

    @wraps(func)
    async def wrapper(*args, **kwargs):
        # Используем глобальное соединение вместо создания нового
        db = await get_db_connection()
        try:
            result = await func(db, *args, **kwargs)
            await db.commit()
            return result
        except Exception as e:
            await db.rollback()
            raise e
        # НЕ закрываем соединение - используем глобальное

    return wrapper


async def update_balance_with_retry(user_id: int, new_balance: float):
    """Обновление баланса с повторными попытками"""
    return await safe_db_operation(update_balance, user_id, new_balance)


async def get_user_safe_with_retry(user_id: int, username: str = ""):
    """Получение пользователя с повторными попытками"""
    return await safe_db_operation(get_user_safe, user_id, username)


async def get_db_connection() -> Connection:
    """Получает глобальное соединение с БД"""
    global _db_connection
    if _db_connection is None:
        _db_connection = await aiosqlite.connect(DB_PATH)
        # Включаем WAL mode для лучшей параллельной работы
        await _db_connection.execute("PRAGMA journal_mode=WAL")
        await _db_connection.execute("PRAGMA synchronous=NORMAL")
        await _db_connection.execute("PRAGMA busy_timeout=5000")  # 5 секунд timeout
    return _db_connection


async def close_db_connection():
    """Закрывает соединение с БД"""
    global _db_connection
    if _db_connection:
        await _db_connection.close()
        _db_connection = None


# Добавьте функцию для автоматического броска
async def auto_roll_dice_for_player(game_uuid: str, player_id: int, player_type: str):
    """Автоматически бросает кубик за игрока в PvP игре"""
    try:
        game = active_games.get(game_uuid)
        if not game or game.get("completed"):
            return

        # Проверяем, не бросил ли уже игрок
        if game.get("results", {}).get(player_id) is not None:
            return

        # Генерируем случайный результат для кубика
        game_type = game["type"]
        if game_type == "cub":  # 🎲 Кубик
            dice_value = random.randint(1, 6)
        elif game_type == "dar":  # 🎯 Дартс
            dice_value = random.randint(1, 6)
        elif game_type == "boul":  # 🎳 Боулинг
            dice_value = random.randint(1, 6)
        elif game_type == "bas":  # 🏀 Баскетбол
            dice_value = random.randint(1, 5)
        elif game_type == "foot":  # ⚽ Футбол
            dice_value = random.randint(1, 5)
        else:
            dice_value = random.randint(1, 6)  # По умолчанию

        # Сохраняем результат
        if "results" not in game:
            game["results"] = {}
        game["results"][player_id] = dice_value

        # ОБНОВЛЯЕМ АКТИВНОСТЬ ИГРЫ
        await update_game_activity(game_uuid)

        player_name = game["creator_name"] if player_type == "creator" else game["opponent_name"]

        # Уведомляем в чате
        await bot.send_message(
            ALLOWED_CHAT_ID,
            f"⏰ <b>Система бросила за {player_name}</b>\n"
            f"🎯 Результат: {dice_value}",
            parse_mode="HTML"
        )

        print(f"✅ Автоматический бросок за {player_name} в игре {game_uuid}: {dice_value}")

    except Exception as e:
        print(f"❌ Ошибка при автоматическом броске: {e}")


async def update_game_activity(game_uuid: str):
    """Обновляет время последней активности игры"""
    if game_uuid in active_games:
        active_games[game_uuid]['last_activity'] = datetime.now().isoformat()
        print(f"🔄 Обновлена активность игры {game_uuid}")


async def check_pending_dice_rolls():
    """Проверяет незавершенные игры и автоматически бросает кубики"""
    while True:
        await asyncio.sleep(60)  # Проверяем каждую минуту

        current_time = datetime.now()
        games_to_process = []

        # Проверяем все активные игры
        for game_uuid, game in list(active_games.items()):
            if game.get("completed") or game.get("completing"):
                continue

            # Проверяем, началась ли игра (есть оба игрока)
            if not game.get("opponent_id"):
                continue

            # Проверяем, есть ли незавершенные броски
            results = game.get("results", {})
            creator_id = game.get("creator_id")
            opponent_id = game.get("opponent_id")

            # Если кто-то не бросил
            if (creator_id and creator_id not in results) or (opponent_id and opponent_id not in results):
                # Используем last_activity если есть, иначе created_at
                last_activity_str = game.get('last_activity', game.get('created_at', datetime.now().isoformat()))
                last_activity = datetime.fromisoformat(last_activity_str)

                # ИЗМЕНЕНИЕ: проверяем, прошла ли 1 минута (было 5 минут)
                if (current_time - last_activity).total_seconds() > 300:  # 1 минута вместо 300
                    games_to_process.append(game_uuid)

        # Обрабатываем игры, где прошла 1 минута
        for game_uuid in games_to_process:
            await process_auto_dice_rolls(game_uuid)


async def process_auto_dice_rolls(game_uuid: str):
    """Обрабатывает автоматические броски для игры с защитой"""
    try:
        game = active_games.get(game_uuid)
        if not game or game.get("completed"):
            if game_uuid in pending_dice_rolls:
                del pending_dice_rolls[game_uuid]
            return

        # ПРОВЕРЯЕМ, НЕ ЗАВЕРШАЕТСЯ ЛИ УЖЕ ИГРА
        if game.get("completing"):
            return

        game["completing"] = True

        # Проверяем, кто не сделал бросок
        results = game.get("results", {})
        creator_id = game.get("creator_id")
        opponent_id = game.get("opponent_id")

        # Автоматически бросаем за создателя, если он не бросил
        if creator_id and creator_id not in results:
            await auto_roll_dice_for_player(game_uuid, creator_id, "creator")
            await asyncio.sleep(1)  # Небольшая пауза между бросками

        # Автоматически бросаем за оппонента, если он не бросил
        if opponent_id and opponent_id not in results:
            await auto_roll_dice_for_player(game_uuid, opponent_id, "opponent")
            await asyncio.sleep(1)

        # Проверяем, можно ли завершить игру
        results = game.get("results", {})
        if len(results) >= 2:
            # Оба игрока бросили - завершаем игру
            await check_and_complete_game(game_uuid)
        else:
            print(f"⚠️ Игра {game_uuid} все еще ожидает бросков: {results}")

    except Exception as e:
        print(f"❌ Ошибка при обработке автоматических бросков: {e}")
    finally:
        if game and 'completing' in game:
            del game['completing']


# === Команды для отдельных игр ===
@dp.message(F.text.startswith("/cub"))
async def cub_game(msg: Message):
    """Команда /cub - только в чатах"""
    if msg.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
        await msg.answer(
            "❌ Команда /cub работает только в групповых чатах!\n\nДля игр с ботом используйте кнопку '🎮 Игры' в личных сообщениях.")
        return

    parts = msg.text.split()
    if len(parts) < 2:
        return await msg.answer("🎲 Использование: /cub [ставка]\n\nПример: /cub 100")
    try:
        bet = float(parts[1])
    except ValueError:
        return await msg.answer("❌ Введите число для ставки.\n\nПример: /cub 100")

    # Вызываем основную функцию создания игры
    success = await create_pvp_game(msg)
    if not success:
        return


@dp.message(F.text.startswith("/dar"))
async def dart_game(msg: Message):
    """Команда /dar - только в чатах"""
    if msg.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
        await msg.answer(
            "❌ Команда /dar работает только в групповых чатах!\n\nДля игр с ботом используйте кнопку '🎮 Игры' в личных сообщениях.")
        return

    parts = msg.text.split()
    if len(parts) < 2:
        return await msg.answer("🎯 Использование: /dar [ставка]\n\nПример: /dar 100")
    try:
        bet = float(parts[1])
    except ValueError:
        return await msg.answer("❌ Введите число для ставки.\n\nПример: /dar 100")

    # Вызываем основную функцию создания игры
    success = await create_pvp_game(msg)
    if not success:
        return


@dp.message(F.text.startswith("/boul"))
async def bowl_game(msg: Message):
    """Команда /boul - только в чатах"""
    if msg.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
        await msg.answer(
            "❌ Команда /boul работает только в групповых чатах!\n\nДля игр с ботом используйте кнопку '🎮 Игры' в личных сообщениях.")
        return

    parts = msg.text.split()
    if len(parts) < 2:
        return await msg.answer("🎳 Использование: /boul [ставка]\n\nПример: /boul 100")
    try:
        bet = float(parts[1])
    except ValueError:
        return await msg.answer("❌ Введите число для ставки.\n\nПример: /boul 100")

    # Вызываем основную функцию создания игры
    success = await create_pvp_game(msg)
    if not success:
        return


@dp.message(F.text.startswith("/bas"))
async def basket_game(msg: Message):
    """Команда /bas - только в чатах"""
    if msg.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
        await msg.answer(
            "❌ Команда /bas работает только в групповых чатах!\n\nДля игр с ботом используйте кнопку '🎮 Игры' в личных сообщениях.")
        return

    parts = msg.text.split()
    if len(parts) < 2:
        return await msg.answer("🏀 Использование: /bas [ставка]\n\nПример: /bas 100")
    try:
        bet = float(parts[1])
    except ValueError:
        return await msg.answer("❌ Введите число для ставки.\n\nПример: /bas 100")

    # Вызываем основную функцию создания игры
    success = await create_pvp_game(msg)
    if not success:
        return


@dp.message(F.text.startswith("/foot"))
async def foot_game(msg: Message):
    """Команда /foot - только в чатах"""
    if msg.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
        await msg.answer(
            "❌ Команда /foot работает только в групповых чатах!\n\nДля игр с ботом используйте кнопку '🎮 Игры' в личных сообщениях.")
        return

    parts = msg.text.split()
    if len(parts) < 2:
        return await msg.answer("⚽️ Использование: /foot [ставка]\n\nПример: /foot 100")
    try:
        bet = float(parts[1])
    except ValueError:
        return await msg.answer("❌ Введите число для ставки.\n\nПример: /foot 100")

    # Вызываем основную функцию создания игры
    success = await create_pvp_game(msg)
    if not success:
        return


@dp.message(F.dice)
async def handle_dice_roll(message: Message):
    try:
        user_id = message.from_user.id
        dice = message.dice
        emoji = dice.emoji

        # Проверяем, участвует ли игрок в игре
        if user_id not in player_active_game:
            return

        game_uuid = player_active_game[user_id]
        game = active_games.get(game_uuid)

        if not game or not game.get("started") or game.get("completed"):
            if user_id in player_active_game:
                del player_active_game[user_id]
            return

        expected_emoji = GAME_TYPES[game["type"]]

        # Нормализация эмодзи для сравнения
        if normalize_emoji(emoji) != normalize_emoji(expected_emoji):
            await message.reply(f"⚠️ Нужно бросить {expected_emoji}!")
            return

        # Если игрок уже бросал — не даём повторить
        if "results" not in game:
            game["results"] = {}

        if user_id in game["results"]:
            await message.reply("🚫 Ты уже бросал! Повторный бросок невозможен.")
            return

        # Сохраняем результат броска
        game["results"][user_id] = dice.value

        # ОБНОВЛЯЕМ ИНФОРМАЦИЮ О БРОСКЕ В ОТСЛЕЖИВАНИИ
        if game_uuid in pending_dice_rolls:
            if user_id == game["creator_id"]:
                pending_dice_rolls[game_uuid]["creator_rolled"] = True
            else:
                pending_dice_rolls[game_uuid]["opponent_rolled"] = True
            pending_dice_rolls[game_uuid]["last_activity"] = datetime.now().isoformat()

        # ЖДЕМ 5 СЕКУНД ПЕРЕД УВЕДОМЛЕНИЕМ О БРОСКЕ
        await asyncio.sleep(0)

        player_name = get_display_name(message.from_user)

        # Отправляем сообщение о броске и сохраняем его ID
        roll_message = await message.reply(f"🎯 {player_name} сделал бросок!")

        # Сохраняем ID сообщения о броске для последующего удаления
        if "roll_messages" not in game:
            game["roll_messages"] = []
        game["roll_messages"].append(roll_message.message_id)

        # Проверяем, можно ли завершить игру

        # Проверяем, оба ли бросили
        if len(game["results"]) < 2:
            # Ждем второго игрока
            remaining_player_id = game["creator_id"] if user_id == game["opponent_id"] else game["opponent_id"]
            remaining_player_name = game["creator_name"] if user_id == game["opponent_id"] else game["opponent_name"]

            # Отправляем сообщение "Ожидаем бросок" и сохраняем его ID
            wait_message = await message.answer(f"⏳ Ожидаем бросок {remaining_player_name}...")

            # Сохраняем ID сообщения "Ожидаем бросок" для удаления
            if "wait_messages" not in game:
                game["wait_messages"] = []
            game["wait_messages"].append(wait_message.message_id)

            return

        # Помечаем игру как обрабатываемую
        if game.get("processing"):
            return  # Уже обрабатывается другим игроком
        game["processing"] = True

        # === Когда оба бросили — определяем результат ===
        await asyncio.sleep(2)  # небольшая задержка для драматизма

        c_id, o_id = game["creator_id"], game["opponent_id"]
        c_val, o_val = game["results"][c_id], game["results"][o_id]

        if c_val > o_val:
            winner, loser = c_id, o_id
            winner_name, loser_name = game["creator_name"], game["opponent_name"]
        elif o_val > c_val:
            winner, loser = o_id, c_id
            winner_name, loser_name = game["opponent_name"], game["creator_name"]
        else:
            winner = loser = None  # ничья

        bet = game["bet"]

        # Получаем текущие балансы
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT balance FROM users WHERE user_id = ?", (c_id,)) as cur:
                c_balance = (await cur.fetchone())[0]
            async with db.execute("SELECT balance FROM users WHERE user_id = ?", (o_id,)) as cur:
                o_balance = (await cur.fetchone())[0]

            if winner and loser:
                commission_rate = await get_game_commission()
                win_amount = round(bet * 2 * (1 - commission_rate), 2)
                commission_amount = bet * 2 * commission_rate

                # Обновляем баланс победителя
                if winner == c_id:
                    await update_balance(winner, c_balance + win_amount)
                else:
                    await update_balance(winner, o_balance + win_amount)

                # Записываем комиссию
                await record_commission_earning(winner, winner_name, game["type"], bet, commission_amount)

                # ОТЫГРЫШ: для обоих игроков засчитываем СТАВКУ
                await update_wagering_requirement(winner, bet)
                await update_wagering_requirement(loser, bet)

                text = (
                    f"🏷️ ID игры #{game_uuid}\n\n"
                    f"🏆 <b>Победитель: {winner_name}!</b>\n"
                    f"💰 <b>Выигрыш: +{win_amount:.2f} ₽</b>\n"
                    f"\n"
                    f"🎲 Результат: {c_val} vs {o_val}\n"
                    f"\n"
                    f"❌ {loser_name} теряет ставку ({bet:.2f} ₽)"
                )
            else:
                # Ничья - возвращаем ставки
                await update_balance(c_id, c_balance + bet)
                await update_balance(o_id, o_balance + bet)

                # ОТЫГРЫШ: при ничье оба игрока получают отыгрыш за СТАВКУ
                await update_wagering_requirement(c_id, bet)
                await update_wagering_requirement(o_id, bet)

                creator_name = game["creator_name"]
                opponent_name = game["opponent_name"]

                text = (
                    f"🏷️ ID игры #{game_uuid}\n\n"
                    f"🤝 <b>Ничья!</b>\n\n"
                    f"👤 Игроки: {creator_name} vs {opponent_name}\n"
                    f"🎲 Результат: {c_val} vs {o_val}\n\n"
                    f"💰 Ставки возвращены игрокам (+{bet:.2f} ₽)\n"
                )

        # Отправляем сообщение с результатом игры
        result_message = await message.answer(text, parse_mode="HTML")

        # Сохраняем ID сообщения с результатом
        game["result_message_id"] = result_message.message_id

        # УДАЛЯЕМ СООБЩЕНИЯ О БРОСКАХ И "ОЖИДАЕМ БРОСОК"
        await delete_game_messages(game)

        # Помечаем игру как завершенную
        game["completed"] = True

        # После успешного завершения игры - ПОМЕЧАЕМ ТРАНЗАКЦИЮ КАК ВЫПОЛНЕННУЮ
        if c_id in player_active_game:
            del player_active_game[c_id]
            await mark_refund_completed(game_uuid, "creator")
        if o_id in player_active_game:
            del player_active_game[o_id]
            await mark_refund_completed(game_uuid, "opponent")
        if game_uuid in active_games:
            del active_games[game_uuid]

    except Exception as e:
        print(f"❌ Ошибка в PvP игре: {e}")
        # При ошибке ВОЗВРАЩАЕМ СРЕДСТВА
        try:
            user_id = message.from_user.id
            if user_id in player_active_game:
                game_uuid = player_active_game[user_id]
                # Снимаем флаг обработки при ошибке
                game = active_games.get(game_uuid)
                if game:
                    game["processing"] = False
                await refund_stuck_games()  # Запускаем немедленный возврат
        except Exception as refund_error:
            print(f"❌ Ошибка при возврате средств: {refund_error}")


async def delete_game_messages(game: dict):
    """Удаляет все временные сообщения игры (броски, ожидания, начало игры)"""
    try:
        # Удаляем сообщение о начале игры
        if "game_message_id" in game:
            try:
                await bot.delete_message(ALLOWED_CHAT_ID, game["game_message_id"])
                print(f"🗑️ Удалено сообщение о начале игры: {game['game_message_id']}")
            except Exception as e:
                print(f"⚠️ Не удалось удалить сообщение о начале игры {game['game_message_id']}: {e}")

        # Удаляем сообщения о бросках
        if "roll_messages" in game:
            for message_id in game["roll_messages"]:
                try:
                    await bot.delete_message(ALLOWED_CHAT_ID, message_id)
                    print(f"🗑️ Удалено сообщение о броске: {message_id}")
                except Exception as e:
                    print(f"⚠️ Не удалось удалить сообщение о броске {message_id}: {e}")

        # Удаляем сообщения "Ожидаем бросок"
        if "wait_messages" in game:
            for message_id in game["wait_messages"]:
                try:
                    await bot.delete_message(ALLOWED_CHAT_ID, message_id)
                    print(f"🗑️ Удалено сообщение 'Ожидаем бросок': {message_id}")
                except Exception as e:
                    print(f"⚠️ Не удалось удалить сообщение 'Ожидаем бросок' {message_id}: {e}")

    except Exception as e:
        print(f"❌ Ошибка при удалении сообщений игры: {e}")

async def check_and_complete_game(game_uuid: str):
    """Проверяет и завершает игру если оба игрока бросили - АТОМАРНО"""
    # Блокировка для этой конкретной игры
    if hasattr(check_and_complete_game, '_processing'):
        if game_uuid in check_and_complete_game._processing:
            return
        check_and_complete_game._processing.add(game_uuid)
    else:
        check_and_complete_game._processing = {game_uuid}

    try:
        game = active_games.get(game_uuid)
        if not game or game.get("completed"):
            return

        # ПОМЕЧАЕМ ИГРУ КАК ЗАВЕРШАЕМУЮ ПЕРЕД ОБРАБОТКОЙ
        game["completing"] = True

        # Проверяем, бросили ли оба игрока
        results = game.get("results", {})
        if len(results) < 2:
            return

        c_id, o_id = game["creator_id"], game["opponent_id"]
        if c_id not in results or o_id not in results:
            return

        # ОСНОВНАЯ ЛОГИКА ЗАВЕРШЕНИЯ ИГРЫ
        creator_score = results[c_id]
        opponent_score = results[o_id]
        bet = game["bet"]
        game_type = game["type"]

        # Определяем победителя
        if creator_score > opponent_score:
            winner_id = c_id
            winner_name = game["creator_name"]
            loser_id = o_id
            loser_name = game["opponent_name"]
        elif creator_score < opponent_score:
            winner_id = o_id
            winner_name = game["opponent_name"]
            loser_id = c_id
            loser_name = game["creator_name"]
        else:
            # Ничья - возвращаем средства обоим
            winner_id = None

        commission_rate = await get_game_commission()

        # ПОСЛЕ УСПЕШНОГО ЗАВЕРШЕНИЯ ЯВНО ПОМЕЧАЕМ КАК ЗАВЕРШЕННУЮ
        game["completed"] = True
        game["completing"] = False

        # УДАЛЯЕМ СООБЩЕНИЕ О НАЧАЛЕ ИГРЫ
        try:
            if "game_message_id" in game:
                await bot.delete_message(ALLOWED_CHAT_ID, game["game_message_id"])
                print(f"🗑️ Удалено сообщение игры {game_uuid}")
        except Exception as e:
            print(f"⚠️ Не удалось удалить сообщение игры {game_uuid}: {e}")

        # УДАЛЯЕМ СООБЩЕНИЯ О БРОСКАХ И "ОЖИДАЕМ БРОСОК"
        await delete_game_messages(game)

        if winner_id:
            # Есть победитель - он получает выигрыш за вычетом комиссии
            win_amount = round(bet * 2 * (1 - commission_rate), 2)
            commission_amount = bet * 2 * commission_rate

            # Зачисляем выигрыш победителю
            winner_user = await get_user_safe(winner_id, "")
            if winner_user:
                winner_balance = winner_user[2]
                await update_balance(winner_id, winner_balance + win_amount)
                await update_user(winner_id, "wins", winner_user[3] + 1)

                # Записываем комиссию
                await record_commission_earning(
                    winner_id,
                    winner_user[1],
                    game_type,
                    bet * 2,
                    commission_amount
                )

            # Обновляем статистику проигравшего
            loser_user = await get_user_safe(loser_id, "")
            if loser_user:
                await update_user(loser_id, "losses", loser_user[4] + 1)

            # Отыгрыш для обоих игроков
            await update_wagering_requirement(winner_id, bet)
            await update_wagering_requirement(loser_id, bet)

            result_text = (
                f"🎮 <b>Игра завершена системой!</b>\n\n"
                f"🏆 <b>Победитель:</b> {winner_name}\n"
                f"💰 <b>Выигрыш:</b> {win_amount:.2f} ₽\n\n"
                f"🎯 Результаты:\n"
                f"• {game['creator_name']}: {creator_score}\n"
                f"• {game['opponent_name']}: {opponent_score}"
            )
        else:
            # Ничья - возвращаем ставки
            creator_user = await get_user_safe(c_id, "")
            opponent_user = await get_user_safe(o_id, "")

            if creator_user:
                creator_balance = creator_user[2]
                await update_balance(c_id, creator_balance + bet)

            if opponent_user:
                opponent_balance = opponent_user[2]
                await update_balance(o_id, opponent_balance + bet)

            # Отыгрыш для обоих игроков
            await update_wagering_requirement(c_id, bet)
            await update_wagering_requirement(o_id, bet)

            result_text = (
                f"🎮 <b>Игра завершена - ничья!</b>\n\n"
                f"🤝 Оба игрока получают свои ставки обратно\n\n"
                f"🎯 Результаты:\n"
                f"• {game['creator_name']}: {creator_score}\n"
                f"• {game['opponent_name']}: {opponent_score}"
            )

        # Отправляем результат в чат
        await bot.send_message(
            ALLOWED_CHAT_ID,
            result_text,
            parse_mode="HTML"
        )

        # Логируем транзакции
        if winner_id:
            await add_transaction(game["creator_name"], "pvp_game", bet, game_type, f"Результат: {creator_score}")
            await add_transaction(game["opponent_name"], "pvp_game", bet, game_type, f"Результат: {opponent_score}")
        else:
            await add_transaction(game["creator_name"], "pvp_game_refund", bet, game_type, "Ничья")
            await add_transaction(game["opponent_name"], "pvp_game_refund", bet, game_type, "Ничья")

        # После успешного завершения игры ОБНОВЛЯЕМ БЭКАП И ТРАНЗАКЦИИ
        try:
            async with db_connection() as db:
                # Удаляем игру из бэкапа, т.к. она завершена
                await db.execute("DELETE FROM active_games_backup WHERE game_uuid = ?", (game_uuid,))

                # ПОМЕЧАЕМ ТРАНЗАКЦИЮ КАК ЗАВЕРШЕННУЮ, ЧТОБЫ НЕ ВОЗВРАЩАЛИ СРЕДСТВА
                await db.execute("""
                                 UPDATE game_transactions
                                 SET creator_refunded  = 1,
                                     opponent_refunded = 1
                                 WHERE game_uuid = ?
                                 """, (game_uuid,))

                await db.commit()
                print(f"✅ Игра {game_uuid} удалена из бэкапа и помечена как завершенная")
        except Exception as e:
            print(f"⚠️ Ошибка при обновлении статуса игры {game_uuid}: {e}")

        # Очищаем игру из активных
        if game_uuid in active_games:
            del active_games[game_uuid]

        # Очищаем ссылки игроков
        if c_id in player_active_game:
            del player_active_game[c_id]
        if o_id in player_active_game:
            del player_active_game[o_id]

        print(f"✅ Игра {game_uuid} завершена")

    except Exception as e:
        print(f"❌ Ошибка при завершении игры {game_uuid}: {e}")
        # В случае ошибки возвращаем средства
        try:
            game = active_games.get(game_uuid)
            if game:
                bet = game.get("bet", 0)
                c_id = game.get("creator_id")
                o_id = game.get("opponent_id")

                if c_id:
                    creator = await get_user_safe(c_id, "")
                    if creator:
                        await update_balance(c_id, creator[2] + bet)

                if o_id:
                    opponent = await get_user_safe(o_id, "")
                    if opponent:
                        await update_balance(o_id, opponent[2] + bet)
        except Exception as refund_error:
            print(f"❌ Ошибка при возврате средств: {refund_error}")
    finally:
        # Снимаем блокировку и гарантируем, что флаг completing снят
        if hasattr(check_and_complete_game, '_processing'):
            check_and_complete_game._processing.discard(game_uuid)

        # Гарантируем, что флаг completing снят даже при ошибках
        game = active_games.get(game_uuid)
        if game and 'completing' in game:
            del game['completing']


async def check_and_process_completed_games():
    """Проверяет и обрабатывает завершенные игры"""
    games_to_complete = []

    for game_uuid, game in list(active_games.items()):
        if game.get("completed"):
            continue

        results = game.get("results", {})
        if len(results) >= 2:
            # Оба игрока бросили - игра готова к завершению
            games_to_complete.append(game_uuid)

    for game_uuid in games_to_complete:
        await check_and_complete_game(game_uuid)


@dp.callback_query(F.data.startswith("join_game_"))
async def join_pvp_game(callback: CallbackQuery):
    try:
        game_uuid = (callback.data.split("_")[-1])
        user = callback.from_user

        if game_uuid not in active_games:
            await callback.answer("❌ Игра не найдена.", show_alert=True)
            return

        game = active_games[game_uuid]

        if game.get("started"):
            await callback.answer("🎮 Игра уже началась!", show_alert=True)
            return

        if user.id == game["creator_id"]:
            await callback.answer("Ты не можешь играть сам с собой!")
            return

        if user.id in player_active_game:
            await callback.answer("У тебя уже есть активная игра!", show_alert=True)
            return

        # Проверка и списание баланса у оппонента
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT balance FROM users WHERE user_id = ?", (user.id,)) as cursor:
                row = await cursor.fetchone()
                if not row or row[0] < game["bet"]:
                    await callback.answer("💸 Недостаточно средств!", show_alert=True)
                    return
                new_balance = row[0] - game["bet"]
                await db.execute("UPDATE users SET balance = ? WHERE user_id = ?", (new_balance, user.id))
                await db.commit()

        game["opponent_id"] = user.id
        game["opponent_name"] = get_display_name(callback.from_user)
        game["started"] = True
        player_active_game[user.id] = game_uuid

        # ОБНОВЛЯЕМ ТРАНЗАКЦИЮ В БД
        await update_opponent_in_transaction(game_uuid, user.id)

        # ЗАПУСКАЕМ ОТСЛЕЖИВАНИЕ БРОСКОВ
        pending_dice_rolls[game_uuid] = {
            "creator_rolled": False,
            "opponent_rolled": False,
            "last_activity": datetime.now().isoformat()
        }

        # Удаляем старое сообщение о создании игры
        try:
            await callback.message.delete()
        except Exception as e:
            print(f"⚠️ Не удалось удалить сообщение о создании игры: {e}")

        # Отправляем новое сообщение о начале игры
        game_message = (
            f"🎮 <b>Игра началась!</b>\n\n"
            f"🏷️ <b>ID игры #{game_uuid}</b>\n\n"
            f"💰 <b>Ставка:</b> {game['bet']} рублей\n"
            f"🎲 <b>Игра:</b> {GAME_TYPES[game['type']]}\n"
            f"👤 <b>Игроки:</b> {game['creator_name']} VS {get_display_name(callback.from_user)}\n\n"
            f"🎯 <b>Оба игрока должны бросить {GAME_TYPES[game['type']]} в чат</b>\n"
            f"⏰ <b>Система автоматически бросит через 5 минут, если игроки не сделают этого</b>"
        )

        # Отправляем новое сообщение в чат
        new_message = await callback.message.answer(game_message, parse_mode="HTML")

        # Сохраняем ID нового сообщения для удаления после завершения игры
        game["game_message_id"] = new_message.message_id
        print(f"💾 Сохранен ID сообщения о начале игры: {new_message.message_id}")

        await callback.answer("✅ Вы присоединились к игре!", show_alert=True)

    except Exception as e:
        print(f"❌ Ошибка при присоединении к игре: {e}")
        await callback.answer("❌ Ошибка при присоединении к игре", show_alert=True)


async def mark_user_as_old(user_id: int):
    """Отмечает пользователя как 'не нового'"""
    async with db_connection() as db:
        await db.execute("UPDATE users SET new_user_flag = 0 WHERE user_id = ?", (user_id,))


async def update_wagering_requirement(user_id: int, bet_amount: float):
    """Обновляет отыгрыш для всех активных депозитов пользователя"""
    deposits = await get_user_deposits(user_id)

    print(f"🎯 Начало обновления отыгрыша для пользователя {user_id}")
    print(f"💰 Сумма ставки: {bet_amount}")
    print(f"📊 Найдено депозитов: {len(deposits)}")

    if not deposits:
        print("❌ Нет активных депозитов для отыгрыша")
        return

    # Распределяем отыгрыш по депозитам в порядке их создания (FIFO)
    remaining_bet = bet_amount

    for deposit in deposits:
        if remaining_bet <= 0:
            break

        deposit_id, _, deposit_amount, wagering_required, wagering_done, _, is_fully_played = deposit
        remaining_required = wagering_required - wagering_done

        print(f"🔍 Депозит {deposit_id}: требуется {remaining_required}, отыграно {wagering_done}/{wagering_required}")

        if remaining_required > 0 and is_fully_played == 0:
            # Отыгрываем столько, сколько нужно для этого депозита (но не больше ставки)
            wagering_to_add = min(remaining_bet, remaining_required)
            await update_deposit_wagering(deposit_id, wagering_to_add)
            remaining_bet -= wagering_to_add
            print(f"✅ Добавлен отыгрыш {wagering_to_add} к депозиту {deposit_id}")

    print(f"🎯 Остаток ставки после распределения: {remaining_bet}")


async def get_withdrawable_amount(user_id: int):
    """Возвращает сумму, доступную для вывода (отыгранные депозиты + выигрыши)"""
    user = await get_user_safe(user_id, "")
    balance = user[2]  # текущий баланс

    deposits = await get_user_deposits(user_id)
    total_played_deposits = 0.0  # сумма отыгранных депозитов
    total_unplayed_deposits = 0.0  # сумма неотыгранных депозитов

    for deposit in deposits:
        deposit_id, _, deposit_amount, wagering_required, wagering_done, _, _ = deposit

        if wagering_done >= wagering_required:
            total_played_deposits += deposit_amount
        else:
            total_unplayed_deposits += deposit_amount

    # Доступно для вывода: отыгранные депозиты + (текущий баланс - неотыгранные депозиты)
    # Это позволяет выводить выигрыши сверх депозитов
    available_withdraw = total_played_deposits + max(0, balance - total_unplayed_deposits)

    # Нельзя вывести больше, чем на балансе
    available_withdraw = min(available_withdraw, balance)

    return available_withdraw


async def send_photo_message(chat_id: int, photo_path: str, text: str,
                             reply_markup: InlineKeyboardMarkup = None,
                             parse_mode: str = None):
    """Отправляет сообщение с фото и возвращает его"""
    try:
        photo = FSInputFile(photo_path)
        message = await bot.send_photo(
            chat_id=chat_id,
            photo=photo,
            caption=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )
        return message
    except Exception as e:
        print(f"❌ Ошибка отправки фото {photo_path}: {e}")
        # Fallback на текстовое сообщение
        message = await bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )
        return message


async def create_pvp_game(message: Message):
    """Основная функция создания PvP игры - только в чатах"""
    try:
        # Дополнительная проверка на тип чата
        if message.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
            return False  # Просто выходим, так как уже показали сообщение в отдельных обработчиках

        text = message.text.split()
        command = text[0].replace("/", "").replace("🎲", "cub").replace("🎯", "dar").replace("🎳", "boul").replace("🏀", "bas").replace("⚽️", "foot")

        if command not in GAME_TYPES:
            return False

        # Остальной код функции без изменений...
        if len(text) < 2 or not text[1].isdigit():
            await message.reply("⚠️ Укажите ставку. Пример: `/cub 100`", parse_mode="Markdown")
            return False

        bet = int(text[1])
        user_id = message.from_user.id

        # ✅ Проверяем лимиты ставок для игр в чате
        _, _, chat_min, chat_max = await get_limits()
        if bet < chat_min or bet > chat_max:
            await message.reply(f"⚠️ Ставка должна быть от {chat_min} до {chat_max} ₽.")
            return False

        # Проверяем, не участвует ли игрок уже в игре
        if user_id in player_active_game:
            await message.reply("❌ У тебя уже есть активная игра! Дождись завершения.")
            return False

        # Проверяем баланс
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)) as cursor:
                row = await cursor.fetchone()
                if not row or row[0] < bet:
                    await message.reply("💸 Недостаточно средств для ставки.")
                    return False
                new_balance = row[0] - bet
                await db.execute("UPDATE users SET balance = ? WHERE user_id = ?", (new_balance, user_id))
                await db.commit()

        # Создаём игру
        game_uuid = await save_pvp_game(
            creator_id=user_id,
            creator_name=get_display_name(message.from_user),
            bet=bet,
            type_=command
        )

        # ЗАПИСЫВАЕМ ТРАНЗАКЦИЮ В БД СРАЗУ
        await record_game_transaction(game_uuid, user_id, bet)

        # Определяем название и эмодзи игры для отображения
        game_names = {
            "cub": "🎲 Кости",
            "dar": "🎯 Дартс",
            "boul": "🎳 Боулинг",
            "bas": "🏀 Баскетбол",
            "foot": "⚽ Футбол"
        }

        game_display_name = game_names.get(command, "Игра")
        game_emoji = GAME_TYPES.get(command, "🎮")

        # Создаём клавиатуру с кнопками
        keyboard_buttons = [
            [InlineKeyboardButton(text="🎮 Присоединиться", callback_data=f"join_game_{game_uuid}")]
        ]

        # Добавляем кнопку "Удалить" только для создателя
        if message.from_user.id == user_id:
            keyboard_buttons[0].append(InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del_game_{game_uuid}"))

        # Отправляем сообщение о создании игры и сохраняем его ID
        game_message = await message.reply(
            f"🎮 Игра создана!\n\n"
            f"🏷️ ID игры #{game_uuid}\n"
            f"🎯 Тип игры: {game_display_name}\n"
            f"💰 Ставка: {bet} ₽\n"
            f"👤 Игрок: {get_display_name(message.from_user)}\n\n"
            f"Ожидаем соперника...",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)
        )

        # Сохраняем игру с ID сообщения
        active_games[game_uuid] = {
            "id": game_uuid,
            "type": command,
            "creator_id": user_id,
            "creator_name": get_display_name(message.from_user),
            "bet": bet,
            "opponent_id": None,
            "started": False,
            "completing": False,
            "created_at": datetime.now().isoformat(),
            "last_activity": datetime.now().isoformat(),
            "game_message_id": game_message.message_id  # Сохраняем ID сообщения
        }
        player_active_game[user_id] = game_uuid

        # Успешное создание игры
        return True

    except Exception as e:
        print(f"❌ Ошибка при создании PvP игры: {e}")
        await message.reply("❌ Ошибка при создании игры.")
        return False


async def safe_edit_message(callback_or_call: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup = None,
                            parse_mode: str = None, photo_path: str = None):
    """Безопасное редактирование сообщения с определением типа"""
    try:
        # Определяем тип текущего сообщения
        if callback_or_call.message.photo:
            # Текущее сообщение - фото
            if photo_path:
                # Нужно поменять фото - используем edit_media
                from aiogram.types import InputMediaPhoto
                await callback_or_call.message.edit_media(
                    media=InputMediaPhoto(
                        media=FSInputFile(photo_path),
                        caption=text,
                        parse_mode=parse_mode
                    ),
                    reply_markup=reply_markup
                )
            else:
                # Фото остается тем же - редактируем только подпись
                await callback_or_call.message.edit_caption(
                    caption=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode
                )
        else:
            # Текущее сообщение - текст
            if photo_path:
                # Нужно преобразовать текст в фото - удаляем старое и отправляем новое
                await callback_or_call.message.delete()
                await send_photo_message(
                    callback_or_call.message.chat.id,
                    photo_path,
                    text,
                    reply_markup,
                    parse_mode
                )
            else:
                # Остается текстом - редактируем текст
                await callback_or_call.message.edit_text(
                    text=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode
                )

    except Exception as e:
        print(f"❌ Ошибка редактирования сообщения: {e}")
        # Fallback: отправляем новое сообщение
        try:
            if photo_path:
                await send_photo_message(
                    callback_or_call.message.chat.id,
                    photo_path,
                    text,
                    reply_markup,
                    parse_mode
                )
            else:
                await callback_or_call.message.answer(
                    text=text,
                    reply_markup=reply_markup,
                    parse_mode=parse_mode
                )
        except Exception as fallback_error:
            print(f"❌ Критическая ошибка fallback: {fallback_error}")


async def get_wagering_progress(user_id: int):
    """Возвращает прогресс отыгрыша"""
    user = await get_user_safe(user_id, "")
    balance = user[2]

    deposits = await get_user_deposits(user_id)

    total_deposited = 0.0
    total_required = 0.0
    total_done = 0.0
    total_played_deposits = 0.0
    total_unplayed_deposits = 0.0
    deposit_details = []

    for deposit in deposits:
        deposit_id, _, amount, required, done, created_at, _ = deposit
        total_deposited += amount
        total_required += required
        total_done += done

        if done >= required:
            total_played_deposits += amount
        else:
            total_unplayed_deposits += amount

        progress = (done / required * 100) if required > 0 else 100
        deposit_details.append({
            'amount': amount,
            'done': done,
            'required': required,
            'progress': progress
        })

    total_progress = (total_done / total_required * 100) if total_required > 0 else 0

    # Рассчитываем доступные для вывода средства
    available_withdraw = total_played_deposits + max(0, balance - total_unplayed_deposits)
    available_withdraw = min(available_withdraw, balance)

    # Выигрыши сверх депозитов
    winnings = max(0, balance - total_deposited)

    return {
        'total_deposited': total_deposited,
        'total_required': total_required,
        'total_done': total_done,
        'total_progress': total_progress,
        'withdrawable': available_withdraw,
        'winnings': winnings,
        'played_deposits': total_played_deposits,
        'unplayed_deposits': total_unplayed_deposits,
        'deposits': deposit_details,
        'balance': balance
    }


async def get_user_deposits(user_id: int):
    """Получает все депозиты пользователя"""
    async with db_connection() as db:
        async with db.execute("""
                              SELECT *
                              FROM user_deposits
                              WHERE user_id = ?
                              ORDER BY created_at
                              """, (user_id,)) as c:
            return await c.fetchall()


async def update_balance(user_id: int, new_balance: float):
    """Обновляет баланс пользователя с округлением до 2 знаков"""
    rounded_balance = round(new_balance, 2)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET balance = ? WHERE user_id = ?",
            (rounded_balance, user_id)
        )
        await db.commit()


@dp.update.outer_middleware()
async def only_one_chat_middleware(handler, event, data):
    # Игнорировать личку, если нужно только в чате
    if hasattr(event, "chat") and event.chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}:
        if event.chat.id != ALLOWED_CHAT_ID:
            try:
                await event.answer("❌ Этот бот работает только в одном чате.")
            except:
                pass
            return
    return await handler(event, data)


# создание счета кб
async def create_cryptobot_invoice(user_id: int, amount: float):
    """Создает счет в CryptoBot"""
    headers = {
        "Crypto-Pay-API-Token": CRYPTOBOT_API_TOKEN,
        "Content-Type": "application/json"
    }

    data = {
        "amount": amount,
        "asset": "USDT",
        "description": f"Пополнение баланса для пользователя {user_id}",
        "hidden_message": f"ID: {user_id}",
        "paid_btn_name": "callback",
        "paid_btn_url": "https://t.me/pbcas_bot",
        "payload": str(user_id),
        "allow_comments": False,
        "allow_anonymous": False
    }

    try:
        response = requests.post(
            f"{CRYPTOBOT_API_URL}createInvoice",
            headers=headers,
            json=data,
            timeout=30
        )
        response.raise_for_status()
        result = response.json()

        if result.get("ok"):
            return result["result"]
        else:
            print(f"CryptoBot Error: {result}")
            return None

    except Exception as e:
        print(f"CryptoBot API Error: {e}")
        return None


def emergency_cleanup():
    """Синхронная функция для экстренного завершения"""
    print("🚨 Экстренное завершение - средства будут возвращены при следующем запуске")
    # Просто выходим - при следующем запуске refund_stuck_games() вернет средства


# Регистрируем обработчик
atexit.register(emergency_cleanup)


async def get_cryptobot_invoices():
    """Получает список счетов для вебхука (опционально)"""
    headers = {
        "Crypto-Pay-API-Token": CRYPTOBOT_API_TOKEN
    }

    try:
        response = requests.get(
            f"{CRYPTOBOT_API_URL}getInvoices",
            headers=headers,
            timeout=30
        )
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"CryptoBot Get Invoices Error: {e}")
        return None


# === Инициализация базы ===
# Обновите функцию init_db() - добавьте создание таблицы game_transactions
async def init_db():
    async with db_connection() as db:
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS users
                         (
                             user_id
                             INTEGER
                             PRIMARY
                             KEY,
                             username
                             TEXT,
                             balance
                             REAL
                             DEFAULT
                             5.0,
                             wins
                             INTEGER
                             DEFAULT
                             0,
                             losses
                             INTEGER
                             DEFAULT
                             0,
                             admin
                             INTEGER
                             DEFAULT
                             0,
                             wagering_requirement
                             REAL
                             DEFAULT
                             0.0,
                             total_deposits
                             REAL
                             DEFAULT
                             0.0,
                             new_user_flag
                             INTEGER
                             DEFAULT
                             1 -- ИЗМЕНИЛИ: new_user_flag вместо is_new_user
                         )
                         """)

        # Новая таблица для депозитов с отыгрышем
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS user_deposits
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             user_id
                             INTEGER,
                             amount
                             REAL,
                             wagering_requirement
                             REAL
                             DEFAULT
                             0.0,
                             wagering_done
                             REAL
                             DEFAULT
                             0.0,
                             created_at
                             TEXT,
                             is_fully_played
                             INTEGER
                             DEFAULT
                             0,
                             FOREIGN
                             KEY
                         (
                             user_id
                         ) REFERENCES users
                         (
                             user_id
                         )
                             )
                         """)

        await db.execute("""
                         CREATE TABLE IF NOT EXISTS transactions
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             user
                             TEXT,
                             type
                             TEXT,
                             amount
                             REAL,
                             time
                             TEXT,
                             game
                             TEXT,
                             result
                             TEXT
                         )
                         """)

        await db.execute("""
                         CREATE TABLE IF NOT EXISTS pvp_games
                         (
                             id
                             TEXT
                             PRIMARY
                             KEY,
                             creator_id
                             INTEGER,
                             creator_name
                             TEXT,
                             opponent_id
                             INTEGER,
                             opponent_name
                             TEXT,
                             bet
                             REAL,
                             type
                             TEXT,
                             status
                             TEXT
                             DEFAULT
                             'waiting',
                             created_at
                             TEXT
                         )
                         """)

        # Таблица для промокодов
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS promo_codes
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             code
                             TEXT
                             UNIQUE,
                             amount
                             REAL,
                             max_activations
                             INTEGER,
                             current_activations
                             INTEGER
                             DEFAULT
                             0,
                             created_by
                             INTEGER,
                             created_at
                             TEXT,
                             is_active
                             INTEGER
                             DEFAULT
                             1
                         )
                         """)

        # Таблица для активаций промокодов
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS promo_activations
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             user_id
                             INTEGER,
                             promo_code
                             TEXT,
                             activated_at
                             TEXT,
                             amount_received
                             REAL
                         )
                         """)

        # Таблица для активных игр и их статуса (ДОБАВЬТЕ ЭТО)
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS game_transactions
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             AUTOINCREMENT,
                             game_uuid
                             TEXT
                             UNIQUE,
                             creator_id
                             INTEGER,
                             opponent_id
                             INTEGER,
                             bet_amount
                             REAL,
                             creator_refunded
                             INTEGER
                             DEFAULT
                             0,
                             opponent_refunded
                             INTEGER
                             DEFAULT
                             0,
                             game_created
                             TEXT,
                             last_updated
                             TEXT
                         )
                         """)

        await db.commit()
        # Включаем оптимизации для параллельной работы
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA synchronous=NORMAL")
        await db.execute("PRAGMA busy_timeout=5000")
        await db.commit()


async def add_user_deposit(user_id: int, amount: float):
    """Добавляет запись о пополнении с требованием отыгрыша"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
                         INSERT INTO user_deposits (user_id, amount, wagering_requirement, created_at)
                         VALUES (?, ?, ?, ?)
                         """, (user_id, amount, amount, datetime.now().isoformat()))
        await db.commit()


async def update_deposit_wagering(deposit_id: int, wagering_amount: float):
    """Обновляет отыгрыш для конкретного депозита"""
    async with aiosqlite.connect(DB_PATH) as db:
        # Получаем текущие значения
        async with db.execute("SELECT amount, wagering_requirement, wagering_done FROM user_deposits WHERE id = ?",
                              (deposit_id,)) as c:
            deposit = await c.fetchone()

        if not deposit:
            return

        amount, wagering_required, current_wagering_done = deposit
        new_wagering_done = current_wagering_done + wagering_amount

        # Обновляем отыгрыш
        await db.execute("""
                         UPDATE user_deposits
                         SET wagering_done = ?
                         WHERE id = ?
                         """, (new_wagering_done, deposit_id))

        # Проверяем, полностью ли отыгран депозит
        if new_wagering_done >= wagering_required:
            await db.execute("UPDATE user_deposits SET is_fully_played = 1 WHERE id = ?", (deposit_id,))
            print(f"✅ Депозит {deposit_id} полностью отыгран! {new_wagering_done}/{wagering_required}")
        else:
            print(f"🔄 Депозит {deposit_id}: {new_wagering_done}/{wagering_required}")

        await db.commit()


async def get_user(user_id: int, username: str):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
            user = await c.fetchone()
        if not user:
            is_admin = 1 if user_id == ADMIN_ID else 0
            await db.execute("""
                             INSERT INTO users (user_id, username, balance, wins, losses, admin, wagering_requirement,
                                                total_deposits)
                             VALUES (?, ?, 5.0, 0, 0, ?, 0.0, 0.0)
                             """, (user_id, username, is_admin))
            await db.commit()
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                user = await c.fetchone()

        # Если пользователь существует, но у него нет новых полей, обновляем запись
        if len(user) == 6:  # старая структура без wagering_requirement и total_deposits
            await db.execute("""
                             UPDATE users
                             SET wagering_requirement = 0.0,
                                 total_deposits       = 0.0
                             WHERE user_id = ?
                             """, (user_id,))
            await db.commit()
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                user = await c.fetchone()

        return user


# === Работа с БД ===
@cached(ttl=60, key_prefix="user")  # Кэшируем на 60 секунд
async def get_user_safe(user_id: int, username: str):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
            user = await c.fetchone()
        if not user:
            is_admin = 1 if user_id == ADMIN_ID else 0
            await db.execute("""
                             INSERT INTO users (user_id, username, balance, wins, losses, admin, wagering_requirement,
                                                total_deposits)
                             VALUES (?, ?, 5.0, 0, 0, ?, 0.0, 0.0)
                             """, (user_id, username, is_admin))
            await db.commit()
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                user = await c.fetchone()

        # Если пользователь существует, но у него нет новых полей, обновляем запись
        if len(user) == 6:  # старая структура без wagering_requirement и total_deposits
            await db.execute("""
                             UPDATE users
                             SET wagering_requirement = 0.0,
                                 total_deposits       = 0.0
                             WHERE user_id = ?
                             """, (user_id,))
            await db.commit()
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                user = await c.fetchone()

        return user

def validate_amount(amount: float, min_amount: float = 0.01, max_amount: float = 100000) -> bool:
    """Валидация денежных сумм"""
    if not isinstance(amount, (int, float)):
        return False
    if amount < min_amount or amount > max_amount:
        return False
    if len(str(amount).split('.')[-1]) > 2:  # Не больше 2 знаков после запятой
        return False
    return True

async def cleanup_memory():
    """Регулярная очистка устаревших данных"""
    current_time = datetime.now()

    # Очистка старых капч
    if hasattr(generate_captcha_for_user, 'captcha_timestamps'):
        expired = [uid for uid, ts in generate_captcha_for_user.captcha_timestamps.items()
                   if (current_time - ts).total_seconds() > 300]
        for uid in expired:
            generate_captcha_for_user.user_captchas.pop(uid, None)
            generate_captcha_for_user.captcha_timestamps.pop(uid, None)

    # Очистка старых игр
    await cleanup_old_games()

async def transfer_funds(sender_id: int, recipient_id: int, amount: float):
    async with db_connection() as db:
        # Начало транзакции
        async with db.execute("BEGIN TRANSACTION"):
            # Проверка баланса
            async with db.execute("SELECT balance FROM users WHERE user_id = ?", (sender_id,)) as c:
                sender_balance = (await c.fetchone())[0]

            if sender_balance < amount:
                await db.execute("ROLLBACK")
                raise InsufficientFundsError()

            # Списание и зачисление
            await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, sender_id))
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, recipient_id))

            # Коммит только если все успешно
            await db.execute("COMMIT")

async def safe_update_user(user_id: int, field: str, value):
    allowed_fields = {"balance", "wins", "losses", "username"}
    if field not in allowed_fields:
        raise SecurityError(f"Field {field} not allowed")

    async with db_connection() as db:
        await db.execute(
            f"UPDATE users SET {field} = ? WHERE user_id = ?",
            (value, user_id)
        )
        await db.commit()

async def get_user_safe(user_id: int, username: str = ""):
    """Безопасное получение данных пользователя с проверкой структуры"""
    db = await get_db_connection()  # Используем глобальное соединение

    async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
        user = await c.fetchone()

    if not user:
        is_admin = 1 if user_id == ADMIN_ID else 0
        await db.execute("""
                         INSERT INTO users (user_id, username, balance, wins, losses, admin, wagering_requirement,
                                            total_deposits, new_user_flag)
                         VALUES (?, ?, 5.0, 0, 0, ?, 0.0, 0.0, 1)
                         """, (user_id, username, is_admin))
        await db.commit()

        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
            user = await c.fetchone()

        if not user:
            is_admin = 1 if user_id == ADMIN_ID else 0
            await db.execute("""
                             INSERT INTO users (user_id, username, balance, wins, losses, admin, wagering_requirement,
                                                total_deposits, new_user_flag)
                             VALUES (?, ?, 5.0, 0, 0, ?, 0.0, 0.0, 1)
                             """, (user_id, username, is_admin))

            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                user = await c.fetchone()

        # Если пользователь существует, но у него нет новых полей, обновляем запись
        if len(user) == 6:  # старая структура без wagering_requirement и total_deposits
            await db.execute("""
                             UPDATE users
                             SET wagering_requirement = 0.0,
                                 total_deposits       = 0.0,
                                 new_user_flag        = 0
                             WHERE user_id = ?
                             """, (user_id,))
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                user = await c.fetchone()
        elif len(user) == 8:  # структура без new_user_flag
            # Добавляем поле new_user_flag если его нет
            try:
                await db.execute("ALTER TABLE users ADD COLUMN new_user_flag INTEGER DEFAULT 0")
            except aiosqlite.OperationalError:
                pass  # Поле уже существует

            await db.execute("UPDATE users SET new_user_flag = 0 WHERE user_id = ?", (user_id,))
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                user = await c.fetchone()

        # Если структура неполная, возвращаем значения по умолчанию
        if len(user) < 9:
            default_user = list(user)
            while len(default_user) < 9:
                default_user.append(0)  # Добавляем new_user_flag
            user = tuple(default_user)

        return user


async def update_user_deposit(user_id: int, deposit_amount: float):
    """Обновляет сумму пополнений пользователя"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
                         UPDATE users
                         SET total_deposits = total_deposits + ?
                         WHERE user_id = ?
                         """, (deposit_amount, user_id))
        await db.commit()


async def get_transfer_denied_message():
    """Возвращает сообщение об отказе в переводе"""
    return (
        "❌ <b>Переводы недоступны</b>\n\n"
        "💡 <b>Для использования переводов необходимо:</b>\n"
        "1. Перейти в личные сообщения с ботом\n"
        "2. Нажать кнопку \"💸 Пополнить\"\n"
        "3. Внести любую сумму на баланс\n"
        "4. После этого переводы станут доступны!\n\n"
        "💰 <b>Минимальная сумма пополнения:</b> 10 ₽\n"
        "🎯 <b>После пополнения можно переводить средства другим игрокам</b>"
    )


async def reset_wagering_requirement(user_id: int, withdrawn_amount: float):
    """Сбрасывает отыгрыш пропорционально выведенной сумме"""
    user = await get_user_safe(user_id, "")
    total_deposits = user[7]  # total_deposits
    wagering_done = user[6]  # wagering_requirement

    # Вычисляем какую часть от суммы пополнений мы выводим
    if total_deposits > 0:
        withdrawal_ratio = withdrawn_amount / total_deposits

        # Уменьшаем сумму пополнений и отыгрыш пропорционально
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""
                             UPDATE users
                             SET total_deposits       = total_deposits - ?,
                                 wagering_requirement = wagering_requirement * (1 - ?)
                             WHERE user_id = ?
                             """, (withdrawn_amount, withdrawal_ratio, user_id))
            await db.commit()


async def create_cryptobot_transfer(user_id: int, amount_usdt: float):
    """Безопасная функция перевода"""
    try:
        headers = {
            "Crypto-Pay-API-Token": CRYPTOBOT_API_TOKEN,
            "Content-Type": "application/json"
        }

        spend_id = f"withdraw_{user_id}_{int(datetime.now().timestamp())}"

        data = {
            "user_id": user_id,
            "asset": "USDT",
            "amount": str(amount_usdt),
            "spend_id": spend_id
        }

        print(f"DEBUG: Sending transfer request: {data}")

        response = requests.post(
            f"{CRYPTOBOT_API_URL}transfer",
            headers=headers,
            json=data,
            timeout=30
        )

        print(f"DEBUG: Response status: {response.status_code}")
        print(f"DEBUG: Response text: {response.text}")

        if response.status_code == 200:
            result = response.json()
            if result.get("ok"):
                transfer_data = result["result"]

                # БЕЗОПАСНОЕ извлечение данных
                return {
                    "success": True,
                    "transfer_id": transfer_data.get("transfer_id"),
                    "spend_id": transfer_data.get("spend_id"),
                    "status": transfer_data.get("status", "completed"),
                    "completed_at": transfer_data.get("completed_at", "N/A"),
                    "raw_result": transfer_data  # Сохраняем полный ответ
                }

        return {
            "success": False,
            "error": f"HTTP {response.status_code}"
        }

    except Exception as e:
        print(f"CryptoBot Transfer Error: {e}")
        return {
            "success": False,
            "error": str(e)
        }


async def has_user_deposits(user_id: int):
    """Проверяет, есть ли у пользователя депозиты"""
    async with db_connection() as db:
        async with db.execute("""
                              SELECT COUNT(*)
                              FROM user_deposits
                              WHERE user_id = ?
                              """, (user_id,)) as c:
            result = await c.fetchone()
            return result[0] > 0 if result else False


async def get_user_deposits_count(user_id: int):
    """Возвращает количество депозитов пользователя"""
    async with db_connection() as db:
        async with db.execute("""
                              SELECT COUNT(*)
                              FROM user_deposits
                              WHERE user_id = ?
                              """, (user_id,)) as c:
            result = await c.fetchone()
            return result[0] if result else 0


# Обновите функцию migrate_database() - добавьте проверку таблицы game_transactions
async def migrate_database():
    """Миграция базы данных для добавления новых таблиц и полей"""
    async with db_connection() as db:
        # Проверяем существование поля new_user_flag
        try:
            await db.execute("SELECT new_user_flag FROM users LIMIT 1")
        except aiosqlite.OperationalError:
            # Поля нет, добавляем его
            await db.execute("ALTER TABLE users ADD COLUMN new_user_flag INTEGER DEFAULT 1")
            print("✅ Добавлено поле new_user_flag в таблицу users")
        #
        try:
            await db.execute("SELECT * FROM active_games_backup LIMIT 1")
        except aiosqlite.OperationalError:
            # Таблицы нет, создаем ее
            # Добавляем поле status в pvp_games если его нет
            await db.execute("""
                             CREATE TABLE IF NOT EXISTS pvp_games
                             (
                                 id
                                 TEXT
                                 PRIMARY
                                 KEY,
                                 creator_id
                                 INTEGER,
                                 creator_name
                                 TEXT,
                                 bet
                                 REAL,
                                 type
                                 TEXT,
                                 created_at
                                 TEXT,
                                 status
                                 TEXT
                                 DEFAULT
                                 'active'
                             )
                             """)
            #
            await db.execute("""
                             CREATE TABLE IF NOT EXISTS active_games_backup
                             (
                                 id
                                 INTEGER
                                 PRIMARY
                                 KEY
                                 AUTOINCREMENT,
                                 game_uuid
                                 TEXT
                                 UNIQUE,
                                 game_data
                                 TEXT,
                                 created_at
                                 TEXT
                             )
                             """)
            print("✅ Создана таблица active_games_backup")

        await db.commit()
        print("✅ База данных успешно мигрирована")
        #
        # Проверяем существование таблицы commission_earnings (если еще не добавили)
        try:
            await db.execute("SELECT * FROM commission_earnings LIMIT 1")
        except aiosqlite.OperationalError:
            await db.execute("""
                             CREATE TABLE IF NOT EXISTS commission_earnings
                             (
                                 id
                                 INTEGER
                                 PRIMARY
                                 KEY
                                 AUTOINCREMENT,
                                 user_id
                                 INTEGER,
                                 username
                                 TEXT,
                                 game_type
                                 TEXT,
                                 bet_amount
                                 REAL,
                                 commission_amount
                                 REAL,
                                 created_at
                                 TEXT
                             )
                             """)
            print("✅ Создана таблица commission_earnings")
        # Проверяем существование таблицы commission_earnings
        try:
            await db.execute("SELECT * FROM commission_earnings LIMIT 1")
        except aiosqlite.OperationalError:
            # Таблицы нет, создаем ее
            await db.execute("""
                             CREATE TABLE IF NOT EXISTS commission_earnings
                             (
                                 id
                                 INTEGER
                                 PRIMARY
                                 KEY
                                 AUTOINCREMENT,
                                 user_id
                                 INTEGER,
                                 username
                                 TEXT,
                                 game_type
                                 TEXT,
                                 bet_amount
                                 REAL,
                                 commission_amount
                                 REAL,
                                 created_at
                                 TEXT
                             )
                             """)
            print("✅ Создана таблица commission_earnings")
        # Проверяем существование таблицы game_commission
        try:
            await db.execute("SELECT * FROM game_commission LIMIT 1")
        except aiosqlite.OperationalError:
            # Таблицы нет, создаем ее
            await db.execute("""
                             CREATE TABLE IF NOT EXISTS game_commission
                             (
                                 id
                                 INTEGER
                                 PRIMARY
                                 KEY
                                 CHECK
                             (
                                 id =
                                 1
                             ),
                                 commission_rate REAL DEFAULT 0.15,
                                 updated_at TEXT
                                 )
                             """)
            # Инициализируем значение по умолчанию
            await db.execute(
                "INSERT OR IGNORE INTO game_commission (id, commission_rate, updated_at) VALUES (1, 0.15, ?)",
                (datetime.now().isoformat(),))
            print("✅ Создана таблица game_commission")

        await db.commit()
        print("✅ База данных успешно мигрирована")
        # Проверяем существование таблицы user_deposits
        try:
            await db.execute("SELECT * FROM user_deposits LIMIT 1")
        except aiosqlite.OperationalError:
            # Таблицы нет, создаем ее
            await db.execute("""
                             CREATE TABLE IF NOT EXISTS user_deposits
                             (
                                 id
                                 INTEGER
                                 PRIMARY
                                 KEY
                                 AUTOINCREMENT,
                                 user_id
                                 INTEGER,
                                 amount
                                 REAL,
                                 wagering_requirement
                                 REAL
                                 DEFAULT
                                 0.0,
                                 wagering_done
                                 REAL
                                 DEFAULT
                                 0.0,
                                 created_at
                                 TEXT,
                                 is_fully_played
                                 INTEGER
                                 DEFAULT
                                 0,
                                 FOREIGN
                                 KEY
                             (
                                 user_id
                             ) REFERENCES users
                             (
                                 user_id
                             )
                                 )
                             """)
            print("✅ Создана таблица user_deposits")

        # Проверяем существование таблицы game_transactions (ДОБАВЬТЕ ЭТО)
        try:
            await db.execute("SELECT * FROM game_transactions LIMIT 1")
        except aiosqlite.OperationalError:
            # Таблицы нет, создаем ее
            await db.execute("""
                             CREATE TABLE IF NOT EXISTS game_transactions
                             (
                                 id
                                 INTEGER
                                 PRIMARY
                                 KEY
                                 AUTOINCREMENT,
                                 game_uuid
                                 TEXT
                                 UNIQUE,
                                 creator_id
                                 INTEGER,
                                 opponent_id
                                 INTEGER,
                                 bet_amount
                                 REAL,
                                 creator_refunded
                                 INTEGER
                                 DEFAULT
                                 0,
                                 opponent_refunded
                                 INTEGER
                                 DEFAULT
                                 0,
                                 game_created
                                 TEXT,
                                 last_updated
                                 TEXT
                             )
                             """)
            print("✅ Создана таблица game_transactions")

        await db.commit()
        print("✅ База данных успешно мигрирована")


async def add_transaction(user: str, type_: str, amount=None, game=None, result=None):
    async with get_db_connection() as db:
        await db.execute("""
                         INSERT INTO transactions (user, type, amount, time, game, result)
                         VALUES (?, ?, ?, ?, ?, ?)
                         """, (user, type_, amount, datetime.now().isoformat(), game, result))


async def update_user(user_id: int, field: str, value):
    """Обновляет поле пользователя в базе данных"""
    allowed_fields = {"balance", "wins", "losses", "username", "admin", "wagering_requirement", "total_deposits"}

    if field not in allowed_fields:
        raise ValueError(f"Invalid field: {field}")

    async with aiosqlite.connect(DB_PATH) as db:
        # Безопасно, т.к. field проверен через whitelist
        await db.execute(f"UPDATE users SET {field} = ? WHERE user_id = ?", (value, user_id))
        await db.commit()


async def safe_db_operation(operation, *args, max_retries=3, **kwargs):
    """Безопасное выполнение операций с БД с повторными попытками"""
    for attempt in range(max_retries):
        try:
            return await operation(*args, **kwargs)
        except aiosqlite.OperationalError as e:
            if "locked" in str(e) and attempt < max_retries - 1:
                await asyncio.sleep(0.1 * (attempt + 1))  # Экспоненциальная задержка
                continue
            else:
                raise e


async def activate_promo_code_with_retry(user_id: int, code: str):
    """Активация промокода с повторными попытками"""
    return await safe_db_operation(activate_promo_code, user_id, code)


async def mark_deposits_as_used(user_id: int, withdrawn_amount: float):
    """Помечает отыгранные депозиты как использованные при выводе (FIFO)"""
    deposits = await get_user_deposits(user_id)
    remaining_withdrawal = withdrawn_amount

    print(f"🔄 Начало обработки вывода {withdrawn_amount} для пользователя {user_id}")

    async with db_connection() as db:
        for deposit in deposits:
            if remaining_withdrawal <= 0:
                break

            deposit_id, _, deposit_amount, wagering_required, wagering_done, _, is_fully_played = deposit

            # Используем только полностью отыгранные депозиты
            if wagering_done >= wagering_required and is_fully_played == 1:
                amount_to_use = min(remaining_withdrawal, deposit_amount)

                print(f"✅ Используем отыгранный депозит {deposit_id}: {amount_to_use} из {deposit_amount}")

                if amount_to_use == deposit_amount:
                    # Полностью использовали депозит - удаляем
                    await db.execute("DELETE FROM user_deposits WHERE id = ?", (deposit_id,))
                    print(f"🗑 Удален депозит {deposit_id}")
                else:
                    # Частично использовали депозит - уменьшаем сумму
                    await db.execute("""
                                     UPDATE user_deposits
                                     SET amount               = amount - ?,
                                         wagering_requirement = wagering_requirement - ?
                                     WHERE id = ?
                                     """, (amount_to_use, amount_to_use, deposit_id))
                    print(f"📉 Обновлен депозит {deposit_id}: -{amount_to_use}")

                remaining_withdrawal -= amount_to_use

        print(f"🎯 Осталось необработанной суммы: {remaining_withdrawal}")

        if remaining_withdrawal > 0:
            print(f"💎 Вывод включает {remaining_withdrawal} чистого выигрыша")


async def get_cryptobot_currencies():
    """Получает список доступных валют в CryptoBot"""
    headers = {
        "Crypto-Pay-API-Token": CRYPTOBOT_API_TOKEN
    }

    try:
        response = requests.get(
            f"{CRYPTOBOT_API_URL}getCurrencies",
            headers=headers,
            timeout=30
        )
        response.raise_for_status()
        result = response.json()

        if result.get("ok"):
            currencies = []
            for currency in result["result"]:
                currencies.append({
                    "code": currency["code"],
                    "name": currency["name"],
                    "decimals": currency["decimals"]
                })
            return currencies
        return None

    except Exception as e:
        print(f"CryptoBot Currencies Error: {e}")
        return None


# === Работа с промокодами ===
@with_db_connection
async def activate_promo_code(db, user_id: int, code: str):
    """Активирует промокод для пользователя"""
    # Проверяем, не активировал ли уже пользователь этот промокод
    async with db.execute("""
                          SELECT id
                          FROM promo_activations
                          WHERE user_id = ?
                            AND promo_code = ?
                          """, (user_id, code.upper())) as c:
        if await c.fetchone():
            return False, "❌ Вы уже активировали этот промокод!"

    # Получаем информацию о промокоде
    promo = await get_promo_code(code)
    if not promo:
        return False, "❌ Промокод не найден или неактивен!"

    promo_id, code_name, amount, max_activations, current_activations, created_by, created_at, is_active = promo

    # Проверяем лимит активаций
    if current_activations >= max_activations:
        return False, "❌ Лимит активаций промокода исчерпан!"

    # Активируем промокод
    await db.execute("""
                     UPDATE promo_codes
                     SET current_activations = current_activations + 1
                     WHERE id = ?
                     """, (promo_id,))

    # Зачисляем средства на баланс
    user = await get_user_safe(user_id, "")
    new_balance = user[2] + amount
    await update_balance(user_id, new_balance)

    # Записываем активацию
    await db.execute("""
                     INSERT INTO promo_activations (user_id, promo_code, activated_at, amount_received)
                     VALUES (?, ?, ?, ?)
                     """, (user_id, code.upper(), datetime.now().isoformat(), amount))

    # Добавляем транзакцию
    await add_transaction(user[1], "promo", amount, "Promo Code", f"Активация: {code}")

    # После активации очищаем кэш промокодов
    await clear_promo_cache()

    return True, f"✅ Промокод активирован! На ваш баланс зачислено {amount:.2f} ₽"


@with_db_connection
async def update_balance(db, user_id: int, new_balance: float):
    """Обновляет баланс пользователя и очищает кэш"""
    rounded_balance = round(float(new_balance), 2)
    await db.execute(
        "UPDATE users SET balance = ? WHERE user_id = ?",
        (rounded_balance, user_id)
    )
    # Очищаем кэш пользователя
    await clear_user_cache(user_id)


@cached(ttl=300, key_prefix="promo")
@with_db_connection
async def get_promo_code(db, code: str):
    """Получает информацию о промокоде"""
    async with db.execute("""
                          SELECT *
                          FROM promo_codes
                          WHERE code = ?
                            AND is_active = 1
                          """, (code.upper(),)) as c:
        return await c.fetchone()


@with_db_connection
async def get_user_safe(db, user_id: int, username: str = ""):
    """Безопасное получение данных пользователя с проверкой структуры"""
    async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
        user = await c.fetchone()

    if not user:
        is_admin = 1 if user_id == ADMIN_ID else 0
        await db.execute("""
                         INSERT INTO users (user_id, username, balance, wins, losses, admin, wagering_requirement,
                                            total_deposits)
                         VALUES (?, ?, 5.0, 0, 0, ?, 0.0, 0.0)
                         """, (user_id, username, is_admin))

        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
            user = await c.fetchone()

    # Если пользователь существует, но у него нет новых полей, обновляем запись
    if len(user) == 6:  # старая структура без wagering_requirement и total_deposits
        await db.execute("""
                         UPDATE users
                         SET wagering_requirement = 0.0,
                             total_deposits       = 0.0
                         WHERE user_id = ?
                         """, (user_id,))
        async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
            user = await c.fetchone()

    # Если структура неполная, возвращаем значения по умолчанию
    if len(user) < 8:
        default_user = list(user)
        while len(default_user) < 8:
            default_user.append(0.0)
        user = tuple(default_user)

    return user


@with_db_connection
async def add_transaction(db, user: str, type_: str, amount=None, game=None, result=None):
    """Добавляет транзакцию"""
    await db.execute("""
                     INSERT INTO transactions (user, type, amount, time, game, result)
                     VALUES (?, ?, ?, ?, ?, ?)
                     """, (user, type_, amount, datetime.now().isoformat(), game, result))


@with_db_connection
async def create_promo_code(db, code: str, amount: float, max_activations: int, created_by: int):
    """Создает новый промокод и очищает кэш"""
    try:
        await db.execute("""
                         INSERT INTO promo_codes (code, amount, max_activations, created_by, created_at)
                         VALUES (?, ?, ?, ?, ?)
                         """, (code.upper(), amount, max_activations, created_by, datetime.now().isoformat()))

        # Очищаем кэш промокодов
        await clear_promo_cache()
        return True
    except aiosqlite.IntegrityError:
        return False


@dp.callback_query(F.data == "admin_cache")
async def admin_cache_menu(call: CallbackQuery):
    """Меню управления кэшем"""
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    cache_stats = await get_cache_stats()

    text = (
        "💾 <b>Управление кэшем</b>\n\n"
        f"📊 <b>Статистика кэша:</b>\n"
        f"• Всего записей: {cache_stats['total_items']}\n"
        f"• Активных: {cache_stats['valid_items']}\n"
        f"• Просроченных: {cache_stats['expired_items']}\n\n"
        f"⚡ <b>Действия:</b>"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🧹 Очистить весь кэш", callback_data="clear_all_cache")],
            [InlineKeyboardButton(text="🎁 Очистить кэш промокодов", callback_data="clear_promo_cache")],
            [InlineKeyboardButton(text="📊 Обновить статистику", callback_data="admin_cache")],
            [InlineKeyboardButton(text="⬅️ В админку", callback_data="admin")]
        ]
    )

    await call.message.answer(text, parse_mode="HTML", reply_markup=kb)


@dp.callback_query(F.data == "clear_all_cache")
async def clear_all_cache_handler(call: CallbackQuery):
    """Очистка всего кэша"""
    cache.clear()
    await call.answer("✅ Весь кэш очищен!", show_alert=True)
    await admin_cache_menu(call)


@dp.callback_query(F.data == "clear_promo_cache")
async def clear_promo_cache_handler(call: CallbackQuery):
    """Очистка кэша промокодов"""
    await clear_promo_cache()
    await call.answer("✅ Кэш промокодов очищен!", show_alert=True)
    await admin_cache_menu(call)


@with_db_connection
async def get_user_promo_activations(db, user_id: int):
    """Получает историю активаций промокодов пользователем"""
    async with db.execute("""
                          SELECT promo_code, activated_at, amount_received
                          FROM promo_activations
                          WHERE user_id = ?
                          ORDER BY activated_at DESC
                          """, (user_id,)) as c:
        return await c.fetchall()


@with_db_connection
async def get_all_promo_codes(db):
    """Получает все промокоды"""
    async with db.execute("""
                          SELECT *
                          FROM promo_codes
                          ORDER BY created_at DESC
                          """) as c:
        return await c.fetchall()


@with_db_connection
async def delete_promo_code(db, code: str):
    """Удаляет промокод"""
    await db.execute("UPDATE promo_codes SET is_active = 0 WHERE code = ?", (code.upper(),))


async def check_cryptobot_balance():
    """Проверяет баланс в CryptoBot"""
    headers = {
        "Crypto-Pay-API-Token": CRYPTOBOT_API_TOKEN
    }

    try:
        response = requests.get(
            f"{CRYPTOBOT_API_URL}getBalance",
            headers=headers,
            timeout=30
        )
        response.raise_for_status()
        result = response.json()

        if result.get("ok"):
            return result["result"]
        return None

    except Exception as e:
        print(f"CryptoBot Balance Error: {e}")
        return None


async def debug_deposits(user_id: int):
    """Отладочная функция для проверки состояния депозитов"""
    deposits = await get_user_deposits(user_id)
    debug_info = f"Депозиты пользователя {user_id}:\n"

    for deposit in deposits:
        deposit_id, _, amount, required, done, created_at, is_fully_played = deposit
        progress = (done / required * 100) if required > 0 else 0
        debug_info += f"ID: {deposit_id}, Сумма: {amount}, Требуется: {required}, Отыграно: {done}, Прогресс: {progress:.1f}%, is_fully_played: {is_fully_played}\n"

    return debug_info


async def get_active_pvp_games():
    """Получает активные PvP игры из БД"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute("""
                                  SELECT id, creator_id, creator_name, bet, type, created_at
                                  FROM pvp_games
                                  WHERE status = 'active'
                                  """) as c:  # Убрал комментарий из SQL
                games = await c.fetchall()

                active_games_from_db = {}
                for game in games:
                    game_uuid, creator_id, creator_name, bet, type_, created_at = game
                    active_games_from_db[game_uuid] = {
                        "creator_id": creator_id,
                        "creator_name": creator_name,
                        "bet": bet,
                        "type": type_,
                        "created_at": created_at,
                        "status": "active"
                    }
                return active_games_from_db
    except Exception as e:
        print(f"❌ Ошибка получения PvP игр из БД: {e}")
        return {}

async def save_pvp_game(creator_id, creator_name, bet, type_):
    """Создаёт запись о новой PvP игре в БД и возвращает её ID"""
    game_uuid = str(uuid.uuid4())[:8]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO pvp_games (id, creator_id, creator_name, bet, type, created_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (game_uuid, creator_id, creator_name, bet, type_, datetime.now().isoformat(), "active"))
        await db.commit()
    return game_uuid


async def get_user_financial_stats(user_id: int):
    """Получает финансовую статистику пользователя"""
    user = await get_user_safe(user_id, "")
    username = user[1]

    async with db_connection() as db:
        # Общая сумма пополнений
        async with db.execute("SELECT SUM(amount) FROM transactions WHERE user = ? AND type = 'deposit'",
                              (username,)) as c:
            total_deposits_result = await c.fetchone()
            total_deposits = total_deposits_result[0] or 0.0

        # Общая сумма успешных выводов
        async with db.execute("SELECT SUM(amount) FROM transactions WHERE user = ? AND type = 'withdraw_approved'",
                              (username,)) as c:
            total_withdrawals_result = await c.fetchone()
            total_withdrawals = total_withdrawals_result[0] or 0.0

        # Общая сумма всех выводов (включая отклоненные)
        async with db.execute(
                "SELECT SUM(amount) FROM transactions WHERE user = ? AND type IN ('withdraw', 'withdraw_approved', 'withdraw_rejected')",
                (username,)) as c:
            total_withdraw_requests_result = await c.fetchone()
            total_withdraw_requests = total_withdraw_requests_result[0] or 0.0

        # Количество всех игр
        async with db.execute("SELECT COUNT(*) FROM transactions WHERE user = ? AND type = 'game'", (username,)) as c:
            total_games_result = await c.fetchone()
            total_games = total_games_result[0] or 0

        # Сумма всех ставок в играх
        async with db.execute("SELECT SUM(amount) FROM transactions WHERE user = ? AND type = 'game'",
                              (username,)) as c:
            total_bets_result = await c.fetchone()
            total_bets = total_bets_result[0] or 0.0

    # Получаем информацию об отыгрыше
    wagering_info = await get_wagering_progress(user_id)

    return {
        'username': username,
        'current_balance': user[2],
        'wins': user[3],
        'losses': user[4],
        'total_deposits': total_deposits,
        'total_withdrawals': total_withdrawals,
        'total_withdraw_requests': total_withdraw_requests,
        'total_games': total_games,
        'total_bets': total_bets,
        'wagering_info': wagering_info
    }

@cached(ttl=120)  # Статистика на 2 минуты
async def get_stats():
    """Получает базовую статистику за 24 часа"""
    now = datetime.now()
    day_ago = now - timedelta(hours=24)

    async with db_connection() as db:
        async with db.execute(
                "SELECT SUM(amount) FROM transactions WHERE type='deposit' AND time>?",
                (day_ago.isoformat(),)
        ) as c:
            deposits = await c.fetchone()
            deposits = deposits[0] or 0

        async with db.execute(
                "SELECT COUNT(*) FROM transactions WHERE type='game' AND time>?",
                (day_ago.isoformat(),)
        ) as c:
            games = await c.fetchone()
            games = games[0] or 0

    return deposits, games


# === FSM ===
class AdminState(StatesGroup):
    add_balance_user = State()
    add_balance_amount = State()
    take_balance_user = State()
    take_balance_amount = State()
    mailing_text = State()

# Обнови класс состояний
class SupportState(StatesGroup):
    waiting_for_message = State()  # Ожидание сообщения от пользователя
    waiting_for_admin_reply = State()  # Ожидание ответа от администратора  ← ДОБАВЬ ЭТУ СТРОКУ

# Добавьте в классы состояний
class UserInfoState(StatesGroup):
    waiting_username = State()


class CommissionState(StatesGroup):
    set_commission = State()


class PromoState(StatesGroup):
    create_code = State()
    create_amount = State()
    create_max_activations = State()
    delete_code = State()
    activate_code = State()


class WithdrawState(StatesGroup):
    amount = State()


class TransferState(StatesGroup):
    recipient = State()
    amount = State()


class DepositState(StatesGroup):
    waiting_amount = State()


class GameState(StatesGroup):
    bet = State()  # ожидание ввода ставки
    waiting_dice = State()  # ожидание броска игрока


class GiftState(StatesGroup):
    recipient = State()
    amount = State()


class LimitState(StatesGroup):
    bot_min = State()
    bot_max = State()
    chat_min = State()
    chat_max = State()


# === Главное меню ===
def main_menu(is_admin=False):
    buttons = [
        # Верхняя строка: Профиль и Поддержка
        [
            InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
            InlineKeyboardButton(text="🆘 Поддержка", callback_data="support")
        ],
        # Вторая строка: Игры
        [
            InlineKeyboardButton(text="💬 Чат-игры с игроками", url=urlchat)
        ],
        [
            InlineKeyboardButton(text="🤖 Игры с ботом", callback_data="games")
        ],
        # Третья строка: Информация
        [
            InlineKeyboardButton(text="📚 Информация", callback_data="info")
        ]
    ]

    # Админ панель
    if is_admin:
        buttons.append([InlineKeyboardButton(text="⚙️ Админ", callback_data="admin")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def back_to_profile_kb():
    """Клавиатура возврата в профиль"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
        ]
    )


#
async def get_user_detailed_info(username_or_id: str):
    """Получает полную информацию о пользователе"""
    try:
        async with db_connection() as db:
            # Пробуем найти по username или user_id
            if username_or_id.isdigit():
                # Поиск по ID
                async with db.execute("""
                                      SELECT *
                                      FROM users
                                      WHERE user_id = ?
                                      """, (int(username_or_id),)) as c:
                    user = await c.fetchone()
            else:
                # Поиск по username
                async with db.execute("""
                                      SELECT *
                                      FROM users
                                      WHERE username = ?
                                      """, (username_or_id,)) as c:
                    user = await c.fetchone()

            if not user:
                return None

            user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user

            # Получаем информацию о депозитах
            async with db.execute("""
                                  SELECT COUNT(*), SUM(amount), SUM(wagering_done), SUM(wagering_requirement)
                                  FROM user_deposits
                                  WHERE user_id = ?
                                  """, (user_id,)) as c:
                deposits_info = await c.fetchone()
                deposits_count = deposits_info[0] or 0
                total_deposited = deposits_info[1] or 0.0
                total_wagering_done = deposits_info[2] or 0.0
                total_wagering_required = deposits_info[3] or 0.0

            # Получаем финансовую статистику
            async with db.execute("""
                                  SELECT type, COUNT(*), SUM(amount)
                                  FROM transactions
                                  WHERE user = ?
                                  GROUP BY type
                                  """, (username,)) as c:
                transactions_by_type = await c.fetchall()

            # Получаем последние транзакции
            async with db.execute("""
                                  SELECT type, amount, time, game, result
                                  FROM transactions
                                  WHERE user = ?
                                  ORDER BY time DESC LIMIT 10
                                  """, (username,)) as c:
                recent_transactions = await c.fetchall()

            # Получаем статистику по играм с комиссиями
            async with db.execute("""
                                  SELECT COUNT(*), SUM(bet_amount), SUM(commission_amount)
                                  FROM commission_earnings
                                  WHERE user_id = ?
                                  """, (user_id,)) as c:
                commission_stats = await c.fetchone()
                games_played = commission_stats[0] or 0
                total_bets = commission_stats[1] or 0.0
                total_commission_paid = commission_stats[2] or 0.0

            # Собираем информацию о транзакциях по типам
            transactions_summary = {}
            for trans_type, count, amount in transactions_by_type:
                transactions_summary[trans_type] = {
                    'count': count,
                    'amount': amount or 0.0
                }

            return {
                'user_info': user,
                'deposits_info': {
                    'count': deposits_count,
                    'total_deposited': total_deposited,
                    'total_wagering_done': total_wagering_done,
                    'total_wagering_required': total_wagering_required,
                    'progress_percent': (
                                total_wagering_done / total_wagering_required * 100) if total_wagering_required > 0 else 0
                },
                'transactions_summary': transactions_summary,
                'recent_transactions': recent_transactions,
                'game_stats': {
                    'games_played': games_played,
                    'total_bets': total_bets,
                    'total_commission_paid': total_commission_paid
                }
            }

    except Exception as e:
        print(f"❌ Ошибка при получении информации о пользователе: {e}")
        return None


#
async def get_detailed_commission_stats():
    """Получает детальную статистику по типам игр"""
    now = datetime.now()
    day_ago = now - timedelta(hours=24)
    month_ago = now - timedelta(days=30)

    async with db_connection() as db:
        # Статистика по типам игр за 24 часа
        async with db.execute("""
                              SELECT game_type, COUNT(*), SUM(commission_amount), SUM(bet_amount)
                              FROM commission_earnings
                              WHERE created_at > ?
                              GROUP BY game_type
                              """, (day_ago.isoformat(),)) as c:
            daily_by_type = await c.fetchall()

        # Статистика по типам игр за 30 дней
        async with db.execute("""
                              SELECT game_type, COUNT(*), SUM(commission_amount), SUM(bet_amount)
                              FROM commission_earnings
                              WHERE created_at > ?
                              GROUP BY game_type
                              """, (month_ago.isoformat(),)) as c:
            monthly_by_type = await c.fetchall()

    return {
        'daily_by_type': daily_by_type,
        'monthly_by_type': monthly_by_type
    }


# === /start ===
os.makedirs(CAPTCHA_FOLDER, exist_ok=True)


class CaptchaState(StatesGroup):
    waiting_captcha = State()


def generate_captcha_text(length=CAPTCHA_LENGTH):
    """Генерирует случайный цифровой код"""
    return ''.join(random.choice(string.digits) for _ in range(length))


def create_captcha_image(text, width=CAPTCHA_WIDTH, height=CAPTCHA_HEIGHT):
    """Создает изображение с капчей"""
    # Создаем изображение
    image = Image.new('RGB', (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(image)

    try:
        # Пробуем использовать шрифт Arial, если доступен
        font = ImageFont.truetype("arial.ttf", 36)
    except:
        try:
            # Пробуем другой шрифт
            font = ImageFont.truetype("DejaVuSans.ttf", 36)
        except:
            # Fallback на стандартный шрифт
            font = ImageFont.load_default()

    # Добавляем шум - точки
    for _ in range(100):
        x = random.randint(0, width)
        y = random.randint(0, height)
        draw.point((x, y), fill=(random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)))

    # Добавляем шум - линии
    for _ in range(5):
        x1 = random.randint(0, width)
        y1 = random.randint(0, height)
        x2 = random.randint(0, width)
        y2 = random.randint(0, height)
        draw.line((x1, y1, x2, y2), fill=(random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)),
                  width=1)

    # Получаем размер текста современным способом
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
    except:
        # Альтернативный способ
        try:
            left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
            text_width = right - left
            text_height = bottom - top
        except:
            # Если все методы не работают, используем приблизительные размеры
            text_width = len(text) * 20
            text_height = 40

    x = (width - text_width) / 2
    y = (height - text_height) / 2

    # Рисуем каждый символ с небольшими искажениями
    for i, char in enumerate(text):
        char_x = x + i * (text_width / len(text)) + random.randint(-3, 3)
        char_y = y + random.randint(-5, 5)
        draw.text((char_x, char_y), char, font=font,
                  fill=(random.randint(0, 100), random.randint(0, 100), random.randint(0, 100)))

    # Сохраняем в bytes
    img_byte_arr = io.BytesIO()
    image.save(img_byte_arr, format='PNG')
    img_byte_arr.seek(0)

    return img_byte_arr


async def generate_captcha_for_user(user_id: int):
    """Генерирует капчу для пользователя и возвращает текст и изображение"""
    captcha_text = generate_captcha_text()
    captcha_image = create_captcha_image(captcha_text)  # Используем обычную версию

    # Сохраняем капчу в памяти
    if not hasattr(generate_captcha_for_user, 'user_captchas'):
        generate_captcha_for_user.user_captchas = {}

    generate_captcha_for_user.user_captchas[user_id] = captcha_text

    # Очищаем старые капчи (больше 5 минут)
    current_time = datetime.now()
    if hasattr(generate_captcha_for_user, 'captcha_timestamps'):
        expired_users = []
        for uid, timestamp in generate_captcha_for_user.captcha_timestamps.items():
            if (current_time - timestamp).total_seconds() > 300:  # 5 минут
                expired_users.append(uid)

        for uid in expired_users:
            if uid in generate_captcha_for_user.user_captchas:
                del generate_captcha_for_user.user_captchas[uid]
            del generate_captcha_for_user.captcha_timestamps[uid]
    else:
        generate_captcha_for_user.captcha_timestamps = {}

    generate_captcha_for_user.captcha_timestamps[user_id] = current_time

    return captcha_text, captcha_image


async def verify_captcha(user_id: int, user_input: str) -> bool:
    """Проверяет введенную пользователем капчу"""
    if not hasattr(generate_captcha_for_user, 'user_captchas'):
        return False

    captcha_text = generate_captcha_for_user.user_captchas.get(user_id)
    if not captcha_text:
        return False

    # Удаляем использованную капчу
    del generate_captcha_for_user.user_captchas[user_id]
    if hasattr(generate_captcha_for_user, 'captcha_timestamps'):
        if user_id in generate_captcha_for_user.captcha_timestamps:
            del generate_captcha_for_user.captcha_timestamps[user_id]

    # Сравниваем без учета пробелов
    return user_input.strip() == captcha_text


async def cleanup_expired_captchas():
    """Очищает просроченные капчи"""
    while True:
        await asyncio.sleep(300)  # Проверяем каждые 5 минут

        if not hasattr(generate_captcha_for_user, 'captcha_timestamps'):
            continue

        current_time = datetime.now()
        expired_users = []

        for user_id, timestamp in generate_captcha_for_user.captcha_timestamps.items():
            if (current_time - timestamp).total_seconds() > 300:  # 5 минут
                expired_users.append(user_id)

        for user_id in expired_users:
            if user_id in generate_captcha_for_user.user_captchas:
                del generate_captcha_for_user.user_captchas[user_id]
            del generate_captcha_for_user.captcha_timestamps[user_id]


# Модифицируем функцию start_cmd для проверки новых пользователей
@dp.message(Command("start"))
async def start_cmd(msg: Message, state: FSMContext):
    """Команда /start - работает только в личных сообщениях с капчей для новых пользователей"""
    if msg.chat.type != ChatType.PRIVATE:
        await msg.answer("❌ Команда /start работает только в личных сообщениях с ботом!\n\n"
                         "💡 Для игр в чате используйте команды:\n"
                         "/cub [ставка] - Кости 🎲\n"
                         "/dar [ставка] - Дартс 🎯\n"
                         "/boul [ставка] - Боулинг 🎳\n"
                         "/bas [ставка] - Баскетбол 🏀\n"
                         "/foot [ставка] - Футбол ⚽️\n"
                         "/gift username сумма - Перевод ₽ 🎁")
        return

    user = await get_user_safe(msg.from_user.id, msg.from_user.username or msg.from_user.full_name)
    is_admin = user[5] == 1

    # Проверяем, новый ли пользователь (new_user_flag = 1)
    is_new_user = user[8] == 1  # 8-й элемент - new_user_flag

    if is_new_user:
        # Генерируем и отправляем капчу
        try:
            captcha_text, captcha_image = await generate_captcha_for_user(msg.from_user.id)  # Без параметра use_simple

            await msg.answer_photo(
                photo=types.BufferedInputFile(captcha_image.getvalue(), filename="captcha.png"),
                caption="🔐 <b>Добро пожаловать в PB Casino!</b>\n\n"
                        "📝 <b>Для продолжения введите код с картинки:</b>\n\n"
                        "💡 <i>Код состоит из 5 цифр</i>",
                parse_mode="HTML"
            )

            await state.set_state(CaptchaState.waiting_captcha)
        except Exception as e:
            print(f"❌ Ошибка создания капчи: {e}")
            # Если капча не работает, пропускаем проверку
            await mark_user_as_old(msg.from_user.id)
            await show_main_menu(msg, is_admin)
        return

    # Для существующих пользователей - обычное меню
    await show_main_menu(msg, is_admin)


async def show_main_menu(msg: Message, is_admin: bool):
    """Показывает главное меню"""
    welcome_text = "🏠 <b>Главное меню PB Casino</b>"

    try:
        photo = FSInputFile(MAIN_MENU_PHOTO_PATH)
        await msg.answer_photo(
            photo=photo,
            caption=welcome_text,
            parse_mode="HTML",
            reply_markup=main_menu(is_admin)
        )
    except Exception as e:
        print(f"❌ Ошибка отправки фото: {e}")
        await msg.answer(welcome_text, parse_mode="HTML", reply_markup=main_menu(is_admin))
# Обработчик ввода капчи
@dp.message(CaptchaState.waiting_captcha)
async def process_captcha(msg: Message, state: FSMContext):
    """Обработка введенной капчи"""
    user_input = msg.text.strip()

    if await verify_captcha(msg.from_user.id, user_input):
        # Капча верна, отмечаем пользователя как "не нового"
        await mark_user_as_old(msg.from_user.id)

        user = await get_user_safe(msg.from_user.id, msg.from_user.username)
        is_admin = user[5] == 1

        await msg.answer("✅ <b>Капча пройдена успешно!</b>", parse_mode="HTML")

        # Показываем информационное сообщение для новых пользователей
        help_text = (
            "🎰 <b>PB Casino - Правила и информация</b>\n\n"
            "🤖 <b>Игры с ботом:</b>\n"
            "• Используйте кнопку <b>🎮 Игры</b> для выбора игры\n"
            "• Доступны: 🎲 Кубик, 🎯 Дартс, ⚽ Футбол, 🏀 Баскетбол, 🎳 Боулинг\n\n"
            "💰 <b>Управление балансом:</b>\n"
            "• <b>👤 Мой профиль</b> - баланс и статистика\n"
            "• <b>💸 Пополнить</b> - пополнение счета\n"
            "• <b>💳 Вывести</b> - вывод средств\n"
            "• <b>💰 Перевести</b> - перевод другому игроку\n\n"
            "👥 <b>Игры в чате:</b>\n"
            "• <code>/cub 100</code> - Кости 🎲\n"
            "• <code>/dar 100</code> - Дартс 🎯\n"
            "• <code>/boul 100</code> - Боулинг 🎳\n"
            "• <code>/bas 100</code> - Баскетбол 🏀\n"
            "• <code>/foot 100</code> - Футбол ⚽️\n"
            "• <code>/gift (без @)username 100</code> - Перевод ₽\n\n"
            "🎁 <b>Бонусы:</b>\n"
            "• <b>Промокоды</b> - активируйте бонусные коды\n\n"
            "💡 <b>Важно:</b>\n"
            "• Комиссия на переводы: 5%\n"
            "• Играйте ответственно!\n\n"
            "🎯 <b>Теперь вы готовы к игре!</b>"
        )

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎮 Начать играть", callback_data="welcome_play")]
            ]
        )

        await msg.answer(help_text, parse_mode="HTML", reply_markup=keyboard)
        await state.clear()

    else:
        # Капча неверна, генерируем новую
        captcha_text, captcha_image = await generate_captcha_for_user(msg.from_user.id)

        await msg.answer_photo(
            photo=types.BufferedInputFile(captcha_image.getvalue(), filename="captcha.png"),
            caption="❌ <b>Неверный код!</b>\n\n"
                    "📝 <b>Попробуйте еще раз. Введите код с картинки:</b>\n\n"
                    "💡 <i>Код состоит из 5 цифр</i>",
            parse_mode="HTML"
        )

# =
@dp.message(Command("bal"))
async def balance_command(msg: Message):
    """Команда /bal - показывает баланс пользователя в чате"""
    # Проверяем, что команда используется в групповом чате
    if msg.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
        await msg.answer("❌ Команда /bal работает только в групповых чатах!")
        return

    user_id = msg.from_user.id
    username = msg.from_user.username or msg.from_user.first_name

    try:
        # Получаем данные пользователя
        user = await get_user_safe(user_id, username)
        if not user:
            await msg.reply("❌ Пользователь не найден в базе данных.")
            return

        # Распаковываем данные пользователя
        user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user

        # Формируем сообщение с балансом
        balance_text = (
            f"👤 <b>Пользователь:</b> @{username}\n"
            f"💰 <b>Баланс:</b> <code>{balance} RUB</code>"
        )

        await msg.reply(balance_text, parse_mode="HTML")

    except Exception as e:
        print(f"❌ Ошибка при выполнении команды /bal: {e}")
        await msg.reply("❌ Произошла ошибка при получении баланса. Попробуйте позже.")


#
@dp.message(Command("debug_deposits"))
async def debug_deposits_cmd(msg: Message):
    """Команда для отладки депозитов (только для админа)"""
    user = await get_user_safe(msg.from_user.id, msg.from_user.username)
    if user[5] != 1:  # Проверка админских прав
        return await msg.answer("❌ Нет доступа.")

    if len(msg.text.split()) > 1:
        target_user_id = int(msg.text.split()[1])
    else:
        target_user_id = msg.from_user.id

    debug_info = await debug_deposits(target_user_id)
    await msg.answer(f"<code>{debug_info}</code>", parse_mode="HTML")


# === /help
@dp.message(Command("help"))
async def help_command(msg: Message):
    """Команда /help - показывает справку по командам"""

    if msg.chat.type == ChatType.PRIVATE:
        # Помощь для личных сообщений
        help_text = (
            "🎰 <b>PB Casino - Помощь</b>\n\n"

            "🤖 <b>Игры с ботом:</b>\n"
            "• Используйте кнопку <b>🎮 Игры с ботом</b> для выбора игры\n"
            "• Доступны: 🎲 Кубик, 🎯 Дартс, ⚽ Футбол, 🏀 Баскетбол, 🎳 Боулинг\n\n"

            "💰 <b>Управление балансом:</b>\n"
            "• <b>👤 Мой профиль</b> - баланс и статистика\n"
            "• <b>💸 Пополнить</b> - пополнение счета\n"
            "• <b>💳 Вывести</b> - вывод средств\n"
            "• <b>💰 Перевести</b> - перевод другому игроку\n\n"

            "👥 <b>Игры в чате:</b>\n\n"
            "• <code>/cub 100</code> - Кости 🎲\n"
            "• <code>/dar 100</code> - Дартс 🎯\n"
            "• <code>/boul 100</code> - Боулинг 🎳\n"
            "• <code>/bas 100</code> - Баскетбол 🏀\n"
            "• <code>/foot 100</code> - Футбол ⚽️\n\n"
            "🎰 <b>Другие команды:</b>\n\n"
            "• <code>/gift (без@)username 100</code> - Перевод ₽\n"
            "• <code>/bal</code> - узнать свой баланс\n\n"

            "💡 <b>Примечания:</b>\n"
            "• Комиссия на переводы: 5%\n"
            "• Вывод проверяется администратором\n"
            "• Играйте ответственно!\n\n"

            "<b>Наши ресурсы:</b>\n"
            "• Переходник на все наши ресурсы @pbchat"
        )

        # Клавиатура с кнопкой "Играть"
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎮 Играть", callback_data="main")]
            ]
        )

    else:
        # Помощь для групповых чатов
        help_text = (
            "🎰 <b>PB Casino - Команды чата</b>\n\n"

            "🎮 <b>Создать PvP игру:</b>\n\n"
            "<code>/cub 100</code> - Кости 🎲\n"
            "<code>/dar 100</code> - Дартс 🎯\n"
            "<code>/boul 100</code> - Боулинг 🎳\n"
            "<code>/bas 100</code> - Баскетбол 🏀\n"
            "<code>/foot 100</code> - Футбол ⚽️\n\n"

            "💸 <code>/bal</code> - узнать свой баланс\n"

            "💰 <b>Переводы между игроками:</b>\n"
            "<code>/gift (без @)username 100</code> - Перевод ₽\n"
            "• Комиссия: 5%\n\n"

            "🤖 <b>Полный функционал:</b>\n"
            "Напишите боту в ЛС для доступа ко всем играм!\n\n"

            "📌 <b>Как играть в PvP:</b>\n"
            "1. Создайте игру командой\n"
            "2. Соперник нажимает 'Присоединиться'\n"
            "3. Оба бросают кубик в чат\n"
            "4. Победитель забирает всю сумму\n\n"
            
            "<b>Наши ресурсы:</b>\n"
            "• Переходник на все наши ресурсы @pbchat\n\n"

            "⚠️ Играйте ответственно!"
        )

        # Клавиатура с кнопкой "Написать боту" для чатов
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🤖 Написать боту", url=f"https://t.me/{(await bot.get_me()).username}")]
            ]
        )

    await msg.answer(help_text, parse_mode="HTML", reply_markup=keyboard)


#
@dp.callback_query(F.data == "admin_detailed_stats")
async def admin_detailed_stats(call: CallbackQuery):
    """Детальная статистика по играм"""
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    commission_stats = await get_commission_stats()
    detailed_stats = await get_detailed_commission_stats()

    text = "📈 <b>Детальная статистика по играм</b>\n\n"

    text += "🎮 <b>За последние 24 часа:</b>\n"
    if detailed_stats['daily_by_type']:
        for game_type, count, commission, bets in detailed_stats['daily_by_type']:
            avg_commission = commission / count if count > 0 else 0
            text += f"• {game_type}: {count} игр, {commission:.2f} ₽ ({avg_commission:.2f} ₽/игра)\n"
    else:
        text += "• Нет данных\n"

    text += "\n📅 <b>За последние 30 дней:</b>\n"
    if detailed_stats['monthly_by_type']:
        for game_type, count, commission, bets in detailed_stats['monthly_by_type']:
            avg_commission = commission / count if count > 0 else 0
            text += f"• {game_type}: {count} игр, {commission:.2f} ₽ ({avg_commission:.2f} ₽/игра)\n"
    else:
        text += "• Нет данных\n"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Общая статистика", callback_data="admin_stats")],
            [InlineKeyboardButton(text="⬅️ В админку", callback_data="admin")]
        ]
    )

    await call.message.answer(text, parse_mode="HTML", reply_markup=kb)


#
@dp.callback_query(F.data == "welcome_info")
async def welcome_info(call: CallbackQuery, state: FSMContext):
    """Информация для новых пользователей с кнопкой 'Играть'"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    # Отмечаем пользователя как "не нового"
    await mark_user_as_old(call.from_user.id)

    # Текст информации (аналогичный /help)
    help_text = (
        "🎰 <b>PB Casino - Правила и информация</b>\n\n"

        "🤖 <b>Игры с ботом:</b>\n"
        "• Используйте кнопку <b>🎮 Игры</b> для выбора игры\n"
        "• Доступны: 🎲 Кубик, 🎯 Дартс, ⚽ Футбол, 🏀 Баскетбол, 🎳 Боулинг\n\n"

        "💰 <b>Управление балансом:</b>\n"
        "• <b>👤 Мой профиль</b> - баланс и статистика\n"
        "• <b>💸 Пополнить</b> - пополнение счета\n"
        "• <b>💳 Вывести</b> - вывод средств\n"
        "• <b>💰 Перевести</b> - перевод другому игроку\n\n"

        "👥 <b>Игры в чате:</b>\n"
        "• <code>/cub 100</code> - Кости 🎲\n"
        "• <code>/dar 100</code> - Дартс 🎯\n"
        "• <code>/boul 100</code> - Боулинг 🎳\n"
        "• <code>/bas 100</code> - Баскетбол 🏀\n"
        "• <code>/foot 100</code> - Футбол ⚽️\n"
        "• <code>/gift (без @)username 100</code> - Перевод ₽\n\n"

        "🎁 <b>Бонусы:</b>\n"
        "• <b>Промокоды</b> - активируйте бонусные коды\n\n"

        "💡 <b>Важно:</b>\n"
        "• Комиссия на переводы: 5%\n"
        "• Играйте ответственно!\n\n"

        "🎯 <b>Теперь вы готовы к игре!</b>"
    )

    # Клавиатура с кнопкой "Играть"
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎮 Начать играть", callback_data="welcome_play")],
            [InlineKeyboardButton(text="📚 Подробнее", callback_data="info")]
        ]
    )

    await safe_edit_message(call, help_text, parse_mode="HTML", reply_markup=keyboard)


#
@dp.callback_query(F.data == "welcome_play")
async def welcome_play(call: CallbackQuery, state: FSMContext):
    """Переход к главному меню после ознакомления с информацией - с фото"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    is_admin = user[5] == 1

    welcome_text = "🏠 <b>Главное меню PB Casino</b>"

    try:
        photo = FSInputFile(MAIN_MENU_PHOTO_PATH)
        await call.message.answer_photo(
            photo=photo,
            caption=welcome_text,
            parse_mode="HTML",
            reply_markup=main_menu(is_admin)
        )
        await call.message.delete()
    except Exception as e:
        print(f"❌ Ошибка отправки фото: {e}")
        await call.message.answer(
            text=welcome_text,
            parse_mode="HTML",
            reply_markup=main_menu(is_admin)
        )


#
@dp.callback_query(F.data == "info")
async def info_menu(call: CallbackQuery, state: FSMContext):
    """Показывает информацию о боте"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    help_text = (
        "🎰 <b>PB Casino - Помощь</b>\n\n"
        "🤖 <b>Игры с ботом:</b>\n"
        "• Используйте кнопку <b>🎮 Игры</b> для выбора игры\n"
        "• Доступны: 🎲 Кубик, 🎯 Дартс, ⚽ Футбол, 🏀 Баскетбол, 🎳 Боулинг\n\n"
        "💰 <b>Управление балансом:</b>\n"
        "• <b>👤 Мой профиль</b> - баланс и статистика\n"
        "• <b>💸 Пополнить</b> - пополнение счета\n"
        "• <b>💳 Вывести</b> - вывод средств\n"
        "• <b>💰 Перевести</b> - перевод другому игроку\n\n"
        "👥 <b>Игры в чате:</b>\n"
        "• <code>/cub 100</code> - Кости 🎲\n"
        "• <code>/dar 100</code> - Дартс 🎯\n"
        "• <code>/boul 100</code> - Боулинг 🎳\n"
        "• <code>/bas 100</code> - Баскетбол 🏀\n"
        "• <code>/foot 100</code> - Футбол ⚽️\n"
        "• <code>/gift (без @)username 100</code> - Перевод ₽\n"
        "• 💸 <code>/bal</code> - узнать свой баланс\n\n"
        "🎁 <b>Бонусы:</b>\n"
        "• <b>Промокоды</b> - активируйте бонусные коды\n\n"
        "💡 <b>Примечания:</b>\n"
        "• Комиссия на переводы: 5%\n\n"
        "<b>Наши ресурсы:</b>\n"
        "• Переходник на все наши ресурсы @pbchat\n\n"
        "• Играйте ответственно!"
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="main")]
        ]
    )

    await safe_edit_message(
        call,
        help_text,
        keyboard,
        "HTML",
        INFO_PHOTO_PATH
    )


#
@dp.callback_query(F.data == "profile")
async def profile_menu(call: CallbackQuery, state: FSMContext):
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user

    # Округляем для отображения (на всякий случай)
    display_balance = round(balance, 2)

    text = (
        f"👋 Добро пожаловать в PB Casino\n"
        f"\n"
        f"👤 Ваш username: @{username}\n"
        f"💰 Баланс: <code>{display_balance:.2f}</code> <b>₽</b>"
    )

    kb = [
        [InlineKeyboardButton(text="💸 Пополнить", callback_data="deposit"),
         InlineKeyboardButton(text="💳 Вывести", callback_data="withdraw")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="stats"),
         InlineKeyboardButton(text="💰 Перевести", callback_data="transfer")],
        [InlineKeyboardButton(text="🎁 Промокоды", callback_data="promo_menu")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="main")]
    ]

    await safe_edit_message(
        call,
        text,
        InlineKeyboardMarkup(inline_keyboard=kb),
        "HTML",
        PROFILE_PHOTO_PATH
    )


@dp.callback_query(F.data == "games")
async def games_menu(call: CallbackQuery, state: FSMContext):
    """Меню выбора игры с очисткой состояний"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)

    game_buttons = []
    row = []

    for i, (name, emoji) in enumerate(GAMES.items(), start=1):
        row.append(InlineKeyboardButton(text=name, callback_data=f"play:{emoji}"))
        if i % 2 == 0:
            game_buttons.append(row)
            row = []

    if row:
        game_buttons.append(row)

    game_buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="main")])

    await safe_edit_message(
        call,
        "🎮 Выберите игру:",
        InlineKeyboardMarkup(inline_keyboard=game_buttons),
        None,
        GAMES_PHOTO_PATH
    )


@dp.callback_query(F.data == "stats")
async def show_stats(call: CallbackQuery, state: FSMContext):
    """Показывает статистику пользователя"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user

    # Получаем дополнительную статистику из транзакций
    async with db_connection() as db:
        async with db.execute("SELECT SUM(amount) FROM transactions WHERE user = ? AND type = 'deposit'",
                              (username,)) as c:
            total_deposits_result = await c.fetchone()
            total_deposits = total_deposits_result[0] or 0.0

        async with db.execute(
                "SELECT SUM(amount) FROM transactions WHERE user = ? AND type IN ('withdraw', 'withdraw_approved')",
                (username,)) as c:
            total_withdrawals_result = await c.fetchone()
            total_withdrawals = total_withdrawals_result[0] or 0.0

        async with db.execute("SELECT COUNT(*) FROM transactions WHERE user = ? AND type = 'game'", (username,)) as c:
            total_games_result = await c.fetchone()
            total_games = total_games_result[0] or 0

    # Рассчитываем процент побед
    win_rate = (wins / (wins + losses) * 100) if (wins + losses) > 0 else 0

    text = (
        f"📊 <b>Ваша статистика</b>\n\n"
        f"👤 <b>Игрок:</b> @{username}\n"
        f"💰 <b>Текущий баланс:</b> {balance:.2f}р\n\n"
        f"💳 <b>Всего пополнено:</b> {total_deposits:.2f}р\n"
        f"🏆 <b>Победы:</b> {wins}\n"
        f"❌ <b>Поражения:</b> {losses}\n"
        f"🎯 <b>Процент побед:</b> {win_rate:.1f}%\n"
        f"🎮 <b>Всего игр:</b> {total_games}\n"
        f"💸 <b>Всего выведено:</b> {total_withdrawals:.2f}р\n\n"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад в профиль", callback_data="profile")]
        ]
    )

    await safe_edit_message(
        call,
        text,
        kb,
        "HTML",
        STATS_PHOTO_PATH
    )


@dp.callback_query(F.data == "promo_menu")
async def promo_menu(call: CallbackQuery, state: FSMContext):
    """Меню промокодов для пользователей"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user_id = call.from_user.id

    # Получаем историю активаций пользователя
    activations = await get_user_promo_activations(user_id)

    text = "🎁 <b>Промокоды</b>\n\n"
    text += "💡 Введите промокод чтобы получить бонус на баланс!\n\n"

    if activations:
        text += "📜 <b>История активаций:</b>\n"
        for activation in activations[:5]:  # Показываем последние 5 активаций
            promo_code, activated_at, amount = activation
            date = datetime.fromisoformat(activated_at).strftime("%d.%m.%Y %H:%M")
            text += f"• {promo_code} - +{amount:.2f} ₽ ({date})\n"
    else:
        text += "📝 У вас еще нет активированных промокодов"

    kb = [
        [InlineKeyboardButton(text="🎯 Активировать промокод", callback_data="activate_promo")],
        [InlineKeyboardButton(text="⬅️ Назад в профиль", callback_data="profile")]
    ]

    # ЗАМЕНИТЕ эту строку:
    # await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

    # НА эту:
    await safe_edit_message(
        call,
        text,
        InlineKeyboardMarkup(inline_keyboard=kb),
        "HTML",
        PROMO_PHOTO_PATH
    )


@dp.callback_query(F.data == "activate_promo")
async def activate_promo_start(call: CallbackQuery, state: FSMContext):
    """Начало активации промокода"""
    await state.set_state(PromoState.activate_code)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="promo_menu")]
        ]
    )

    message_text = (
        "🎁 <b>Активация промокода</b>\n\n"
        "Введите промокод для активации:"
    )

    # ЗАМЕНИТЕ блок try-except на:
    await safe_edit_message(
        call,
        message_text,
        kb,
        "HTML",
        PROMO_PHOTO_PATH
    )


@dp.message(PromoState.activate_code)
async def activate_promo_process(msg: Message, state: FSMContext):
    """Обработка активации промокода"""
    promo_code = msg.text.strip()

    if not promo_code:
        await msg.answer("❌ Введите промокод!")
        return

    try:
        # Используем версию с повторными попытками
        success, message = await activate_promo_code_with_retry(msg.from_user.id, promo_code)
    except Exception as e:
        success = False
        message = f"❌ Ошибка при активации промокода: {str(e)}"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎁 К промокодам", callback_data="promo_menu")],
            [InlineKeyboardButton(text="⬅️ В профиль", callback_data="profile")]
        ]
    )

    await msg.answer(message, reply_markup=kb)
    await state.clear()


@dp.callback_query(F.data == "main")
async def main_back(call: CallbackQuery, state: FSMContext):
    """Возврат в главное меню с очисткой состояний - с фото"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    is_admin = user[5] == 1

    welcome_text = "🏠 <b>Главное меню PB Casino</b>"

    # ВСЕГДА используем safe_edit_message для замены
    await safe_edit_message(
        call,
        welcome_text,
        main_menu(is_admin),
        "HTML",
        MAIN_MENU_PHOTO_PATH
    )


# === Вывод средств ===
@dp.callback_query(F.data == "withdraw")
async def withdraw_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(WithdrawState.amount)

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user

    # Получаем информацию об отыгрыше
    wagering_info = await get_wagering_progress(user_id)
    withdrawable_amount = wagering_info['withdrawable']

    exchange_rates = await get_exchange_rates()
    usd_rate = exchange_rates["usd"]
    min_amount_rub = round(1.0 * usd_rate, 2)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
        ]
    )

    if withdrawable_amount > 0:
        message_text = (
            f"💳 <b>Вывод средств</b>\n\n"
            f"✅ <b>Доступно для вывода: {withdrawable_amount:.2f} ₽</b>\n\n"
            f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n"
            f"💰 <b>Минимальная сумма вывода:</b> {min_amount_rub:.2f} ₽\n"
            f"💎 <b>Эквивалент:</b> 1.0 USDT\n\n"
            f"📝 <b>Чтобы вывести депозит необходимо отыграть его (1x)</b>\n\n"
            f"💵 <b>Введите сумму для вывода в ₽:</b>"
        )
    else:
        message_text = (
            f"💳 <b>Вывод средств</b>\n\n"
            f"❌ <b>Нет доступных средств для вывода</b>\n\n"
            f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n"
            f"💰 <b>Всего пополнено:</b> {wagering_info['total_deposited']:.2f} ₽\n"
            f"🎯 <b>Требуется отыграть:</b> {wagering_info['total_required']:.2f} ₽\n"
            f"📊 <b>Отыграно:</b> {wagering_info['total_done']:.2f} ₽\n"
            f"📈 <b>Прогресс:</b> {wagering_info['total_progress']:.1f}%\n"
            f"📉 <b>Осталось:</b> {wagering_info['total_required'] - wagering_info['total_done']:.2f} ₽\n\n"
            f"💡 <b>Для вывода нужно отыграть каждый депозит (1x)</b>"
        )

    # Используем safe_edit_message вместо прямого edit_text
    await safe_edit_message(
        call,
        message_text,
        keyboard,
        "HTML",
        WITHDRAW_PHOTO_PATH
    )


@dp.message(WithdrawState.amount)
async def withdraw_amount(msg: Message, state: FSMContext):
    """Обработка суммы для вывода"""
    try:
        user = await get_user_safe(msg.from_user.id, msg.from_user.username)
        user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user

        # Проверяем доступную сумму для вывода
        wagering_info = await get_wagering_progress(msg.from_user.id)
        withdrawable_amount = wagering_info['withdrawable']

        if withdrawable_amount <= 0:
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🎮 Играть", callback_data="games")],
                    [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
                ]
            )
            await msg.answer(
                f"❌ <b>Нет доступных средств для вывода!</b>\n\n"
                f"💰 Баланс: {balance:.2f} ₽\n"
                f"💎 Доступно для вывода: {withdrawable_amount:.2f} ₽\n\n"
                f"💡 Для вывода нужно отыграть ваши депозиты (1x)",
                parse_mode="HTML",
                reply_markup=keyboard
            )
            await state.clear()
            return

        # Проверяем корректность введенной суммы
        try:
            amount_rub = float(msg.text)
        except ValueError:
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
                ]
            )
            await msg.answer("❌ Введите корректное число.", reply_markup=keyboard)
            return

        if amount_rub <= 0:
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
                ]
            )
            await msg.answer("❌ Сумма должна быть положительной.", reply_markup=keyboard)
            return

        # Проверяем минимальную сумму
        exchange_rates = await get_exchange_rates()
        usd_rate = exchange_rates["usd"]
        min_amount_rub = round(1.0 * usd_rate, 2)

        if amount_rub < min_amount_rub:
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
                ]
            )
            await msg.answer(
                f"❌ Минимальная сумма вывода: {min_amount_rub:.2f} ₽ (1.0 USDT)",
                reply_markup=keyboard
            )
            return

        if amount_rub > withdrawable_amount:
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
                ]
            )
            await msg.answer(
                f"❌ Доступно для вывода только {withdrawable_amount:.2f} ₽.",
                reply_markup=keyboard
            )
            return

        if amount_rub > balance:
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
                ]
            )
            await msg.answer("❌ Недостаточно средств на балансе.", reply_markup=keyboard)
            return

        # Обновляем баланс
        await update_balance(msg.from_user.id, balance - amount_rub)
        await add_transaction(username, "withdraw", amount_rub)

        # Помечаем депозиты как использованные (только отыгранные депозиты)
        await mark_deposits_as_used(msg.from_user.id, amount_rub)

        # Клавиатура для подтверждения отправки заявки
        success_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
            ]
        )

        await msg.answer(
            f"✅ Заявка на вывод {amount_rub:.2f} ₽ отправлена админу.",
            reply_markup=success_keyboard
        )
        await state.clear()

        # Получаем подробную статистику пользователя
        user_stats = await get_user_financial_stats(msg.from_user.id)

        # Отправляем админу заявку с подробной статистикой
        amount_usdt = round(amount_rub / usd_rate, 6)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"approve:{msg.from_user.id}:{amount_rub}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{msg.from_user.id}:{amount_rub}")
            ]
        ])

        admin_message = (
            f"💰 <b>Запрос на вывод</b>\n\n"
            f"👤 <b>Пользователь:</b> @{user_stats['username']}\n"
            f"🆔 <b>ID:</b> <code>{msg.from_user.id}</code>\n"
            f"💰 <b>Сумма вывода:</b> {amount_rub:.2f} ₽\n"
            f"💎 <b>Эквивалент:</b> {amount_usdt:.6f} USDT\n"
            f"📊 <b>Курс:</b> 1 USD = {usd_rate:.2f} ₽\n\n"

            f"📈 <b>Финансовая статистика:</b>\n"
            f"💳 <b>Текущий баланс:</b> {user_stats['current_balance']:.2f} ₽\n"
            f"💸 <b>Всего пополнено:</b> {user_stats['total_deposits']:.2f} ₽\n"
            f"💳 <b>Всего выведено:</b> {user_stats['total_withdrawals']:.2f} ₽\n"
            f"📤 <b>Всего заявок на вывод:</b> {user_stats['total_withdraw_requests']:.2f} ₽\n\n"

            f"🎮 <b>Игровая статистика:</b>\n"
            f"🏆 <b>Победы/Поражения:</b> {user_stats['wins']}/{user_stats['losses']}\n"
            f"🎯 <b>Всего игр:</b> {user_stats['total_games']}\n"
            f"💰 <b>Всего поставлено:</b> {user_stats['total_bets']:.2f} ₽\n\n"

            f"🎯 <b>Информация об отыгрыше:</b>\n"
            f"📊 <b>Отыграно:</b> {user_stats['wagering_info']['total_done']:.2f} / {user_stats['wagering_info']['total_required']:.2f} ₽\n"
            f"📈 <b>Прогресс:</b> {user_stats['wagering_info']['total_progress']:.1f}%\n"
            f"💎 <b>Доступно для вывода:</b> {user_stats['wagering_info']['withdrawable']:.2f} ₽\n"
            f"🎁 <b>Чистый выигрыш:</b> {user_stats['wagering_info']['winnings']:.2f} ₽\n\n"

            f"💳 <b>Баланс после вывода:</b> {balance - amount_rub:.2f} ₽"
        )

        withdrawal_chat_id = await get_withdrawal_chat_id()
        try:
            await bot.send_message(
                withdrawal_chat_id,
                admin_message,
                parse_mode="HTML",
                reply_markup=kb
            )
        except Exception as e:
            print(f"❌ Ошибка отправки в чат заявок: {e}")
            # Fallback: отправляем админу в ЛС
            await bot.send_message(
                ADMIN_ID,
                admin_message,
                parse_mode="HTML",
                reply_markup=kb
            )

    except Exception as e:
        print(f"❌ Ошибка при обработке вывода: {e}")
        await msg.answer("❌ Произошла ошибка при обработке вывода. Попробуйте позже.")
        await state.clear()

async def get_withdrawal_chat_id():
    """Получает ID чата для заявок на вывод"""
    return WITHDRAWAL_CHAT_ID if WITHDRAWAL_CHAT_ID else ADMIN_ID

@dp.callback_query(F.data.startswith("approve:"))
async def approve(call: CallbackQuery):
    """Подтверждение вывода с безопасной обработкой"""
    try:
        _, uid, amount_rub = call.data.split(":")
        uid = int(uid)
        amount_rub = float(amount_rub)

        user = await get_user_safe(uid, "")
        if not user:
            await safe_edit_message(call, "❌ Пользователь не найден")
            return

        username = user[1] if user else str(uid)

        # Получаем статистику пользователя для обновленного сообщения
        user_stats = await get_user_financial_stats(uid)

        # Получаем курс и конвертируем
        exchange_rates = await get_exchange_rates()
        usd_rate = exchange_rates["usd"]
        amount_usdt = round(amount_rub / usd_rate, 6)

        # Проверяем минимальную сумму
        if amount_usdt < 1.0:
            await safe_edit_message(call,
                                    f"❌ Сумма слишком мала: {amount_usdt:.6f} USDT (минимум 1.0 USDT)"
                                    )
            return

        # Выполняем перевод
        transfer_result = await create_cryptobot_transfer(uid, amount_usdt)

        if transfer_result["success"]:
            transfer_id = transfer_result.get("transfer_id", "N/A")

            # После успешного вывода
            await reset_wagering_requirement(uid, amount_rub)

            # Обновляем сообщение админу с полной статистикой
            try:
                await safe_edit_message(call,
                                        f"✅ <b>Вывод выполнен!</b>\n\n"
                                        f"👤 <b>Пользователь:</b> @{username}\n"
                                        f"💰 <b>Сумма:</b> {amount_rub:.2f} ₽\n"
                                        f"💎 <b>USDT:</b> {amount_usdt:.6f}\n"
                                        f"🆔 <b>ID транзакции:</b> {transfer_id}\n\n"
                                        f"📊 <b>Статистика после вывода:</b>\n"
                                        f"💸 Всего пополнено: {user_stats['total_deposits']:.2f} ₽\n"
                                        f"💳 Всего выведено: {user_stats['total_withdrawals'] + amount_rub:.2f} ₽\n"
                                        f"🏆 Игр сыграно: {user_stats['total_games']}",
                                        parse_mode="HTML"
                                        )
            except Exception as e:
                await call.answer("✅ Вывод выполнен!", show_alert=True)

            # Отправляем чек пользователю
            receipt_keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🎮 Играть", callback_data="main")]
                ]
            )

            try:
                await bot.send_message(
                    uid,
                    f"💎 <b>Вывод средств выполнен!</b>\n\n"
                    f"✅ {amount_usdt:.6f} USDT зачислены на ваш CryptoBot кошелек\n\n"
                    f"📋 <b>Детали:</b>\n"
                    f"• Сумма: {amount_rub:.2f} ₽\n"
                    f"• Курс: 1 USD = {usd_rate:.2f} ₽\n"
                    f"• ID: <code>{transfer_id}</code>\n\n"
                    f"🎮 Спасибо за игру!",
                    parse_mode="HTML",
                    reply_markup=receipt_keyboard
                )
            except Exception as e:
                logging.error(f"Failed to send receipt to user: {e}")

            await add_transaction(username, "withdraw_approved", amount_rub, "CryptoBot", f"USDT: {amount_usdt}")

        else:
            # Обработка ошибки перевода
            error_msg = transfer_result.get("error", "Неизвестная ошибка")

            # Возвращаем средства на баланс
            user_balance = user[2]
            await update_balance(uid, user_balance + amount_rub)

            error_text = (
                f"❌ <b>Ошибка при выводе!</b>\n\n"
                f"👤 @{username}\n"
                f"💰 {amount_rub:.2f} ₽\n\n"
                f"🚫 <b>Ошибка:</b> {error_msg}\n\n"
                f"💰 <b>Средства возвращены на баланс</b>"
            )

            await safe_edit_message(call, error_text, parse_mode="HTML")

            # Уведомляем пользователя об ошибке
            await bot.send_message(
                uid,
                f"❌ <b>Ошибка при выводе</b>\n\n"
                f"💰 {amount_rub:.2f} ₽ возвращены на ваш баланс.\n"
                f"🚫 Ошибка: {error_msg}\n\n"
                f"📞 Для решения проблемы обратитесь в техподдержку",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="🆘 Тех.поддержка", callback_data="support")],
                        [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
                    ]
                )
            )

            await add_transaction(
                username,
                "withdraw_failed",
                amount_rub,
                "CryptoBot",
                f"Error: {error_msg}"
            )

    except Exception as e:
        print(f"Error in approve handler: {e}")
        await safe_edit_message(call, f"❌ Внутренняя ошибка: {str(e)}")


@dp.callback_query(F.data.startswith("reject:"))
async def reject(call: CallbackQuery):
    """Отклонение вывода с возвратом средств"""
    _, uid, amount = call.data.split(":")
    uid, amount = int(uid), float(amount)
    user = await get_user_safe(uid, "")

    # Возвращаем средства на баланс
    user_balance = user[2] if user else 0
    await update_user(uid, "balance", user_balance + amount)

    await bot.send_message(
        uid,
        f"❌ <b>Вывод отклонен</b>\n\n"
        f"Ваша заявка на вывод {amount:.2f} ₽ была отклонена администратором.\n\n"
        f"💰 <b>Средства возвращены на ваш баланс.</b>\n"
        f"💳 <b>Текущий баланс:</b> {user_balance + amount:.2f} ₽\n\n"
        f"📞 По вопросам обращайтесь в техподдержку.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🆘 Тех.поддержка", callback_data="support")],
                [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
            ]
        )
    )

    await safe_edit_message(call,
                            f"❌ <b>Вывод отклонен</b>\n\n"
                            f"👤 <b>Пользователь:</b> @{user[1]}\n"
                            f"💰 <b>Сумма:</b> {amount:.2f} ₽\n\n"
                            f"💰 <b>Средства возвращены на баланс пользователя</b>",
                            parse_mode="HTML"
                            )

    await add_transaction(user[1], "withdraw_rejected", amount, "System", "Admin rejected")


# === Перевод средств ===
@dp.callback_query(F.data == "transfer")
async def transfer_start(call: CallbackQuery, state: FSMContext):
    """Начало перевода — запрос получателя"""
    has_deposits = await has_user_deposits(call.from_user.id)

    if not has_deposits:
        message = await get_transfer_denied_message()
        await safe_edit_message(
            call,
            message,
            back_to_profile_kb(),
            "HTML",
            TRANSFER_PHOTO_PATH
        )
        return

    await state.set_state(TransferState.recipient)

    message_text = (
        "💰 Введите username (без @) или ID получателя:\n"
        "Соблюдай регистр! Пример: uSerName\n"
        "\n"
        "При переводе вычитается комиссия 5%!"
    )

    await safe_edit_message(
        call,
        message_text,
        back_to_profile_kb(),
        None,
        TRANSFER_PHOTO_PATH
    )


@dp.message(TransferState.recipient)
async def transfer_recipient(msg: Message, state: FSMContext):
    """Обработка получателя перевода"""
    recipient_input = msg.text.strip()

    # Проверяем, есть ли у пользователя депозиты
    has_deposits = await has_user_deposits(msg.from_user.id)

    if not has_deposits:
        message = await get_transfer_denied_message()
        await msg.answer(message, parse_mode="HTML", reply_markup=back_to_profile_kb())
        await state.clear()
        return

    # Сохраняем получателя и переходим к вводу суммы
    await state.update_data(recipient=recipient_input)
    await state.set_state(TransferState.amount)

    await msg.answer(
        f"💰 Получатель: {recipient_input}\n\n"
        f"💵 Введите сумму перевода в ₽:\n"
        f"При переводе вычитается комиссия 5%!",
        reply_markup=back_to_profile_kb()
    )


@dp.message(TransferState.amount)
async def transfer_amount(msg: Message, state: FSMContext):
    try:
        data = await state.get_data()
        recipient_input = data["recipient"]

        try:
            amount = round(float(msg.text), 2)
        except ValueError:
            await msg.answer("Введите корректное число.", reply_markup=back_to_profile_kb())
            return

        if amount <= 0:
            await msg.answer("⚠️ Сумма должна быть положительной.", reply_markup=back_to_profile_kb())
            return

        sender = await get_user_safe(msg.from_user.id, msg.from_user.username)
        _, sender_username, sender_balance, *_ = sender

        if sender_balance < amount:
            await msg.answer("❌ Недостаточно средств для перевода.", reply_markup=back_to_profile_kb())
            return

        async with db_connection() as db:
            # Ищем получателя
            async with db.execute(
                    "SELECT user_id, username, balance FROM users WHERE username = ? OR user_id = ?",
                    (recipient_input, recipient_input if recipient_input.isdigit() else -1)
            ) as c:
                recipient = await c.fetchone()

            if not recipient:
                await msg.answer("❌ Получатель не найден.", reply_markup=back_to_profile_kb())
                await state.clear()
                return

            recipient_id, recipient_username, recipient_balance = recipient

            if recipient_id == msg.from_user.id:
                await msg.answer("❌ Нельзя переводить самому себе!", reply_markup=back_to_profile_kb())
                await state.clear()
                return

            # Комиссия 5% с округлением
            fee = round(amount * 0.05, 2)
            net_amount = round(amount - fee, 2)

            # Обновляем балансы с округлением
            new_sender_balance = round(sender_balance - amount, 2)
            new_recipient_balance = round(recipient_balance + net_amount, 2)

            await db.execute("UPDATE users SET balance = ? WHERE user_id = ?", (new_sender_balance, msg.from_user.id))
            await db.execute("UPDATE users SET balance = ? WHERE user_id = ?", (new_recipient_balance, recipient_id))
            await db.commit()

        # Логирование
        await add_transaction(sender_username, "transfer_out", amount)
        await add_transaction(recipient_username, "transfer_in", net_amount)

        await msg.answer(
            f"✅ Перевод выполнен!\n\n"
            f"📤 Отправлено: {amount:.2f} ₽\n"
            f"💸 Комиссия: {fee:.2f} ₽\n"
            f"📥 Получено @{recipient_username or recipient_id}: {net_amount:.2f} ₽\n\n"
            f"💰 Ваш новый баланс: {new_sender_balance:.2f} ₽",
            reply_markup=back_to_profile_kb()
        )

    except Exception as e:
        await msg.answer("❌ Произошла ошибка при переводе. Попробуйте позже.", reply_markup=back_to_profile_kb())
    finally:
        await state.clear()


# === Команда /gift для перевода в чате ===
@dp.message(Command("gift"))
async def gift_command(msg: Message, state: FSMContext):
    """Обработка команды /gift"""
    if msg.chat.type not in [ChatType.GROUP, ChatType.SUPERGROUP]:
        await msg.answer("⚠️ Эта команда работает только в групповых чатах!")
        return

    # Проверяем, есть ли у пользователя депозиты
    has_deposits = await has_user_deposits(msg.from_user.id)

    if not has_deposits:
        message = await get_transfer_denied_message()
        await msg.answer(message, parse_mode="HTML")
        return

    # Проверяем формат команды
    parts = msg.text.split()
    if len(parts) < 2:
        await msg.answer(
            "🎁 <b>Использование команды:</b>\n"
            "<b>Соблюдай регистр!</b>\n"
            "<code>/gift (без @)username сумма</code>\n\n"
            "<b>Пример:</b>\n"
            "<code>/gift UsErname 100</code>\n"
            "<code>/gift 123456789 50</code>\n"
            "👉 <b>Комиссия при переводе 5%</b>",
            parse_mode="HTML"
        )
        return

    recipient_input = parts[1]

    # Если указана сумма сразу в команде
    if len(parts) >= 3:
        try:
            amount = float(parts[2])
            if amount <= 0:
                await msg.answer("⚠️ Сумма должна быть положительной!")
                return

            # Проверяем получателя
            async with db_connection() as db:
                async with db.execute(
                        "SELECT user_id, username FROM users WHERE username = ? OR user_id = ?",
                        (recipient_input, recipient_input if recipient_input.isdigit() else -1)
                ) as c:
                    recipient = await c.fetchone()

            if not recipient:
                await msg.answer("❌ Получатель не найден в базе бота.")
                return

            recipient_id, recipient_username = recipient

            # Нельзя перевести самому себе
            if recipient_id == msg.from_user.id:
                await msg.answer("🚫 Нельзя перевести ₽ы самому себе!")
                return

            # Проверяем баланс отправителя
            sender = await get_user_safe(msg.from_user.id, msg.from_user.username)
            _, sender_username, sender_balance, *_ = sender

            if sender_balance < amount:
                await msg.answer("❌ Недостаточно средств для перевода!")
                return

            # Выполняем перевод
            fee = round(amount * 0.05, 2)
            net_amount = round(amount - fee, 2)

            async with db_connection() as db:
                await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, msg.from_user.id))
                await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (net_amount, recipient_id))
                await db.commit()

            # Логирование
            await add_transaction(sender_username, "gift_out", amount)
            await add_transaction(recipient_username, "gift_in", net_amount)

            await msg.answer(
                f"🎁 <b>Перевод выполнен!</b>\n\n"
                f"👤 <b>От:</b> {get_display_name(msg.from_user)}\n"
                f"👤 <b>Кому:</b> @{recipient_username or recipient_id}\n"
                f"💰 <b>Сумма:</b> {amount:.2f} ₽\n"
                f"💸 <b>Комиссия:</b> {fee:.2f} ₽\n"
                f"📥 <b>Получено:</b> {net_amount:.2f} ₽\n\n"
                f"💳 <b>Новый баланс:</b> {sender_balance - amount:.2f} ₽",
                parse_mode="HTML"
            )

            # Уведомляем получателя
            try:
                await bot.send_message(
                    recipient_id,
                    f"🎁 Вы получили перевод {net_amount:.2f} ₽ от {get_display_name(msg.from_user)}!"
                )
            except:
                pass

        except ValueError:
            await msg.answer("❌ Неверный формат суммы. Используйте: /gift @username 100")
    else:
        # Если сумма не указана - переходим в состояние ввода суммы
        await state.update_data(recipient=recipient_input)
        await state.set_state(GiftState.amount)
        await msg.answer(f"💸 Введите сумму для перевода пользователю {recipient_input}:")


@dp.message(TransferState.recipient)
async def transfer_recipient(msg: Message, state: FSMContext):
    """Обработка получателя перевода"""
    recipient_input = msg.text.strip()

    # Проверяем, есть ли у пользователя депозиты
    has_deposits = await has_user_deposits(msg.from_user.id)

    if not has_deposits:
        message = await get_transfer_denied_message()
        await msg.answer(message, parse_mode="HTML", reply_markup=back_to_profile_kb())
        await state.clear()
        return

    # Сохраняем получателя и переходим к вводу суммы
    await state.update_data(recipient=recipient_input)
    await state.set_state(TransferState.amount)

    await msg.answer(
        f"💰 Получатель: {recipient_input}\n\n"
        f"💵 Введите сумму перевода в ₽:\n"
        f"При переводе вычитается комиссия 5%!",
        reply_markup=back_to_profile_kb()
    )


@dp.message(GiftState.amount)
async def gift_amount_handler(msg: Message, state: FSMContext):
    """Обработка суммы перевода для /gift"""
    try:
        # Проверяем, есть ли у пользователя депозиты
        has_deposits = await has_user_deposits(msg.from_user.id)

        if not has_deposits:
            await msg.answer("❌ Для переводов нужно сделать хотя бы один депозит!")
            await state.clear()
            return

        data = await state.get_data()
        recipient_input = data["recipient"]

        try:
            amount = float(msg.text)
        except ValueError:
            await msg.answer("❌ Введите корректное число для суммы перевода!")
            await state.clear()
            return

        if amount <= 0:
            await msg.answer("⚠️ Сумма должна быть положительной!")
            await state.clear()
            return

        # Проверяем получателя
        async with db_connection() as db:
            async with db.execute(
                    "SELECT user_id, username FROM users WHERE username = ? OR user_id = ?",
                    (recipient_input, recipient_input if recipient_input.isdigit() else -1)
            ) as c:
                recipient = await c.fetchone()

        if not recipient:
            await msg.answer("❌ Получатель не найден в базе бота.")
            await state.clear()
            return

        recipient_id, recipient_username = recipient

        # Нельзя перевести самому себе
        if recipient_id == msg.from_user.id:
            await msg.answer("🚫 Нельзя перевести ₽ы самому себе!")
            await state.clear()
            return

        # Проверяем баланс отправителя
        sender = await get_user_safe(msg.from_user.id, msg.from_user.username)
        _, sender_username, sender_balance, *_ = sender

        if sender_balance < amount:
            await msg.answer("❌ Недостаточно средств для перевода!")
            await state.clear()
            return

        # Выполняем перевод
        fee = round(amount * 0.05, 2)
        net_amount = round(amount - fee, 2)

        async with db_connection() as db:
            await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, msg.from_user.id))
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (net_amount, recipient_id))
            await db.commit()

        # Логирование
        await add_transaction(sender_username, "gift_out", amount)
        await add_transaction(recipient_username, "gift_in", net_amount)

        await msg.answer(
            f"🎁 <b>Перевод выполнен!</b>\n\n"
            f"👤 <b>От:</b> {get_display_name(msg.from_user)}\n"
            f"👤 <b>Кому:</b> @{recipient_username or recipient_id}\n"
            f"💰 <b>Сумма:</b> {amount:.2f} ₽\n"
            f"💸 <b>Комиссия:</b> {fee:.2f} ₽\n"
            f"📥 <b>Получено:</b> {net_amount:.2f} ₽\n\n"
            f"💳 <b>Новый баланс:</b> {sender_balance - amount:.2f} ₽",
            parse_mode="HTML"
        )

        # Уведомляем получателя
        try:
            await bot.send_message(
                recipient_id,
                f"🎁 Вы получили перевод {net_amount:.2f} ₽ от {get_display_name(msg.from_user)}!"
            )
        except:
            pass

    except Exception as e:
        await msg.answer("❌ Произошла ошибка при переводе. Попробуйте позже.")
    finally:
        await state.clear()


# === Игры с ботом ===
GAMES = {
    "🎲 Кубик": "🎲",
    "🎯 Дартс": "🎯",
    "⚽ Футбол": "⚽",
    "🏀 Баскетбол": "🏀",
    "🎳 Боулинг": "🎳"
}


@dp.callback_query(F.data == "games")
async def games_menu(call: CallbackQuery, state: FSMContext):
    """Меню выбора игры с очисткой состояний"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)

    game_buttons = []
    row = []

    for i, (name, emoji) in enumerate(GAMES.items(), start=1):
        row.append(InlineKeyboardButton(text=name, callback_data=f"play:{emoji}"))
        if i % 2 == 0:  # каждые 2 кнопки — новая строка
            game_buttons.append(row)
            row = []

    if row:  # если осталась одна кнопка
        game_buttons.append(row)

    game_buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="main")])

    # Проверяем, есть ли у сообщения фото (caption) или это текстовое сообщение
    try:
        if call.message.photo:
            # Если сообщение с фото - редактируем подпись
            await safe_edit_message(call,
                                    caption="🎮 Выберите игру:",
                                    reply_markup=InlineKeyboardMarkup(inline_keyboard=game_buttons)
                                    )
        else:
            # Если текстовое сообщение - редактируем текст
            await safe_edit_message(call,
                                    "🎮 Выберите игру:",
                                    reply_markup=InlineKeyboardMarkup(inline_keyboard=game_buttons)
                                    )
    except Exception as e:
        print(f"❌ Ошибка редактирования сообщения: {e}")
        # Если не удалось отредактировать, отправляем новое сообщение
        await call.message.answer(
            "🎮 Выберите игру:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=game_buttons)
        )


@with_db_connection
async def update_game_profit_stats(db, bet_amount: float, win_amount: float, commission: float):
    """Обновляет статистику прибыли с игр"""
    today = datetime.now().date().isoformat()

    # Сначала убедимся что таблица существует
    try:
        # Получаем текущую статистику за сегодня
        async with db.execute(
                "SELECT total_bets, total_wins, total_commission, net_profit, games_count FROM game_profit_stats WHERE date = ?",
                (today,)
        ) as c:
            result = await c.fetchone()

        if result:
            # Обновляем существующую запись
            current_bets, current_wins, current_commission, current_profit, current_games = result
            new_bets = current_bets + bet_amount
            new_wins = current_wins + win_amount
            new_commission = current_commission + commission
            new_profit = current_profit + (bet_amount - win_amount)
            new_games = current_games + 1

            await db.execute("""
                             UPDATE game_profit_stats
                             SET total_bets       = ?,
                                 total_wins       = ?,
                                 total_commission = ?,
                                 net_profit       = ?,
                                 games_count      = ?
                             WHERE date = ?
                             """, (new_bets, new_wins, new_commission, new_profit, new_games, today))
        else:
            # Создаем новую запись
            net_profit = bet_amount - win_amount
            await db.execute("""
                             INSERT INTO game_profit_stats (date, total_bets, total_wins, total_commission, net_profit,
                                                            games_count)
                             VALUES (?, ?, ?, ?, ?, 1)
                             """, (today, bet_amount, win_amount, commission, net_profit))

        await db.commit()

    except Exception as e:
        print(f"❌ Ошибка при обновлении статистики прибыли: {e}")
        # Если таблицы нет, создаем её
        await create_profit_stats_table()


@with_db_connection
async def get_daily_profit_stats(db, date_str: str = None):
    """Получает статистику прибыли за определенный день"""
    if not date_str:
        date_str = datetime.now().date().isoformat()

    async with db.execute(
            "SELECT total_bets, total_wins, total_commission, net_profit, games_count FROM game_profit_stats WHERE date = ?",
            (date_str,)
    ) as c:
        result = await c.fetchone()

    if result:
        return {
            'total_bets': result[0] or 0,
            'total_wins': result[1] or 0,
            'total_commission': result[2] or 0,
            'net_profit': result[3] or 0,
            'games_count': result[4] or 0
        }
    else:
        return {
            'total_bets': 0,
            'total_wins': 0,
            'total_commission': 0,
            'net_profit': 0,
            'games_count': 0
        }


@with_db_connection
async def get_total_profit_stats(db):
    """Получает общую статистику прибыли за все время"""
    async with db.execute(
            "SELECT SUM(total_bets), SUM(total_wins), SUM(total_commission), SUM(net_profit), SUM(games_count) FROM game_profit_stats"
    ) as c:
        result = await c.fetchone()

    return {
        'total_bets': result[0] or 0,
        'total_wins': result[1] or 0,
        'total_commission': result[2] or 0,
        'net_profit': result[3] or 0,
        'games_count': result[4] or 0
    }


@with_db_connection
async def get_profit_stats_period(db, days: int = 30):
    """Получает статистику прибыли за последние N дней"""
    start_date = (datetime.now() - timedelta(days=days)).date().isoformat()

    async with db.execute("""
                          SELECT SUM(total_bets),
                                 SUM(total_wins),
                                 SUM(total_commission),
                                 SUM(net_profit),
                                 SUM(games_count)
                          FROM game_profit_stats
                          WHERE date >= ?
                          """, (start_date,)) as c:
        result = await c.fetchone()

    return {
        'total_bets': result[0] or 0,
        'total_wins': result[1] or 0,
        'total_commission': result[2] or 0,
        'net_profit': result[3] or 0,
        'games_count': result[4] or 0
    }

@dp.callback_query(F.data.startswith("play:"))
async def ask_bet(call: CallbackQuery, state: FSMContext):
    emoji = call.data.split(":")[1]
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    _, username, balance, *_ = user

    bot_min, bot_max, _, _ = await get_limits()

    await state.update_data(game_emoji=emoji)
    await state.set_state(GameState.bet)

    back_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="games")]
        ]
    )

    message_text = (
        f"🎮 Вы выбрали игру {emoji}\n\n"
        f"💰 Ваш баланс: {balance} ₽\n\n"
        f"Введите сумму ставки:\n\n"
        f"🔽 Минимум — {bot_min} ₽\n🔼 Максимум — {bot_max} ₽"
    )

    # Всегда отправляем новое сообщение
    await call.message.answer(
        message_text,
        reply_markup=back_keyboard
    )


@dp.message(GameState.bet)
async def process_bet(msg: Message, state: FSMContext):
    data = await state.get_data()
    emoji = data["game_emoji"]
    user = await get_user_safe(msg.from_user.id, msg.from_user.username)
    _, username, balance, wins, losses, *_ = user

    # Проверяем корректность ставки
    try:
        bet = round(float(msg.text), 2)  # Округление при вводе
    except ValueError:
        back_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="games")]]
        )
        return await msg.answer("❌ Введите корректное число для ставки.", reply_markup=back_keyboard)

    # Проверяем лимиты
    bot_min, bot_max, _, _ = await get_limits()
    if bet < bot_min or bet > bot_max:
        back_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="games")]]
        )
        return await msg.answer(f"⚠️ Ставка должна быть от {bot_min} до {bot_max} ₽.", reply_markup=back_keyboard)

    # Проверяем баланс
    if bet > balance:
        back_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="games")]]
        )
        return await msg.answer("❌ Недостаточно средств на балансе для такой ставки.", reply_markup=back_keyboard)

    # 💰 Списываем ставку сразу с округлением
    new_balance = round(balance - bet, 2)
    await update_balance(msg.from_user.id, new_balance)
    await add_transaction(username, "game_start", bet, emoji, "start")

    # Сохраняем данные для игры
    await state.update_data(
        bet=bet,
        emoji=emoji,
        username=username,
        balance_before=balance,
        new_balance=new_balance,
        wins=wins,
        losses=losses
    )

    # Создаем кнопку для броска
    dice_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"🎮 Бросить {emoji}", callback_data="throw_dice")]
        ]
    )

    await msg.answer(
        f"🎮 <b>Игра началась!</b>\n\n"
        f"💰 <b>Ставка:</b> <code>{bet:.2f}</code> ₽\n\n"
        f"💳 <b>Списано с баланса</b>\n"
        f"📊 <b>Остаток:</b> {new_balance:.2f} ₽\n\n"
        f"👇 <b>Нажмите кнопку ниже чтобы сделать бросок:</b>",
        parse_mode="HTML",
        reply_markup=dice_keyboard
    )

    await state.set_state(GameState.waiting_dice)


async def fix_all_balances():
    """Исправляет все балансы в базе данных, округляя до 2 знаков"""
    async with db_connection() as db:
        # Получаем всех пользователей
        async with db.execute("SELECT user_id, balance FROM users") as c:
            users = await c.fetchall()

        for user_id, balance in users:
            if balance is not None:
                fixed_balance = round(float(balance), 2)
                await db.execute(
                    "UPDATE users SET balance = ? WHERE user_id = ?",
                    (fixed_balance, user_id)
                )

        await db.commit()
    print("✅ Все балансы округлены до 2 знаков после запятой")


# Вызовите эту функцию один раз при запуске бота:
# await fix_all_balances()

# обработчик броска кубика

@dp.callback_query(F.data == "throw_dice", GameState.waiting_dice)
async def throw_dice_handler(call: CallbackQuery, state: FSMContext):
    """Обработчик броска кубика игроком"""
    data = await state.get_data()
    emoji = data["emoji"]
    bet = data["bet"]
    username = data["username"]

    # Убираем кнопку после нажатия
    await call.message.edit_reply_markup(reply_markup=None)

    await call.message.answer(f"🎮 <b>Игрок бросает {emoji}...</b>", parse_mode="HTML")

    # Игрок бросает
    user_dice_msg = await call.message.answer_dice(emoji=emoji)
    await asyncio.sleep(4)
    user_score = user_dice_msg.dice.value

    # Бот бросает
    await call.message.answer(f"🤖 <b>Бот бросает {emoji}...</b>", parse_mode="HTML")
    bot_dice_msg = await call.message.answer_dice(emoji=emoji)
    await asyncio.sleep(4)
    bot_score = bot_dice_msg.dice.value

    # Определяем результат
    commission_rate = await get_game_commission()
    commission_amount = 0
    win_amount = 0
    net_profit = 0

    if user_score > bot_score:
        result = "🎉 Победа!"
        win_amount = round(bet * 2 * (1 - commission_rate), 2)
        commission_amount = round(bet * 2 * commission_rate, 2)
        net_profit = bet - win_amount  # Прибыль = ставка - выигрыш
        outcome_text = f"💵 Вы выиграли {win_amount - bet:.2f} ₽!"
        is_win = True
    elif user_score < bot_score:
        result = "😢 Поражение."
        win_amount = 0
        commission_amount = 0
        net_profit = bet  # Прибыль = вся ставка
        outcome_text = f"💸 Вы проиграли {bet:.2f} ₽."
        is_win = False
    else:
        result = "🤝 Ничья."
        win_amount = bet
        commission_amount = 0
        net_profit = 0  # Прибыль 0 при ничье
        outcome_text = "Ставка возвращена."
        is_win = None

    # ОБНОВЛЯЕМ СТАТИСТИКУ ПРИБЫЛИ
    await update_game_profit_stats(bet, win_amount, commission_amount)

    # Обновляем баланс и статистику (существующий код)
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    current_balance = user[2]

    if is_win is True:
        new_balance = round(current_balance + win_amount, 2)
        await update_user(call.from_user.id, "balance", new_balance)
        await update_user(call.from_user.id, "wins", user[3] + 1)
        await update_wagering_requirement(call.from_user.id, bet)
    elif is_win is False:
        new_balance = round(current_balance, 2)
        await update_user(call.from_user.id, "losses", user[4] + 1)
        await update_wagering_requirement(call.from_user.id, bet)
    else:  # ничья
        new_balance = round(current_balance + bet, 2)
        await update_user(call.from_user.id, "balance", new_balance)
        await update_wagering_requirement(call.from_user.id, bet)

    await add_transaction(username, "game", bet, emoji, result)

    # Кнопки после игры
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎮 Сыграть ещё", callback_data="games")],
        [InlineKeyboardButton(text="🏠 Главное меню", callback_data="main")]
    ])

    await call.message.answer(
        f"🎲 <b>Результаты игры:</b>\n\n"
        f"👤 <b>Вы:</b> {user_score}\n"
        f"🤖 <b>Бот:</b> {bot_score}\n\n"
        f"📊 <b>Итог:</b> {result}\n"
        f"<b>{outcome_text}</b>\n\n"
        f"💳 <b>Баланс:</b> {new_balance:.2f} ₽",
        parse_mode="HTML",
        reply_markup=kb
    )

    await state.clear()


@dp.message(Command("profit"))
async def profit_stats_command(msg: Message):
    """Показывает статистику прибыли с игр"""
    user = await get_user_safe(msg.from_user.id, msg.from_user.username)
    if not user or user[5] != 1:  # Только для админов
        await msg.answer("❌ Нет доступа к этой команде")
        return

    # Получаем статистику
    daily_stats = await get_daily_profit_stats()
    total_stats = await get_total_profit_stats()
    monthly_stats = await get_profit_stats_period(30)

    text = (
        "💰 <b>Статистика прибыли с игр</b>\n\n"

        "📅 <b>За сегодня:</b>\n"
        f"• Игр сыграно: {daily_stats['games_count']}\n"
        f"• Общая сумма ставок: {daily_stats['total_bets']:.2f} ₽\n"
        f"• Выплачено игрокам: {daily_stats['total_wins']:.2f} ₽\n"
        f"• Комиссия: {daily_stats['total_commission']:.2f} ₽\n"
        f"• Чистая прибыль: <b>{daily_stats['net_profit']:.2f} ₽</b>\n\n"

        "📊 <b>За 30 дней:</b>\n"
        f"• Игр сыграно: {monthly_stats['games_count']}\n"
        f"• Общая сумма ставок: {monthly_stats['total_bets']:.2f} ₽\n"
        f"• Выплачено игрокам: {monthly_stats['total_wins']:.2f} ₽\n"
        f"• Комиссия: {monthly_stats['total_commission']:.2f} ₽\n"
        f"• Чистая прибыль: <b>{monthly_stats['net_profit']:.2f} ₽</b>\n\n"

        "🏦 <b>За все время:</b>\n"
        f"• Игр сыграно: {total_stats['games_count']}\n"
        f"• Общая сумма ставок: {total_stats['total_bets']:.2f} ₽\n"
        f"• Выплачено игрокам: {total_stats['total_wins']:.2f} ₽\n"
        f"• Комиссия: {total_stats['total_commission']:.2f} ₽\n"
        f"• Чистая прибыль: <b>{total_stats['net_profit']:.2f} ₽</b>\n\n"

        f"📈 <b>Процент прибыли:</b> {(total_stats['net_profit'] / total_stats['total_bets'] * 100) if total_stats['total_bets'] > 0 else 0:.1f}%"
    )

    await msg.answer(text, parse_mode="HTML")


@dp.message(Command("profit_detail"))
async def profit_detail_command(msg: Message):
    """Детальная статистика прибыли"""
    user = await get_user_safe(msg.from_user.id, msg.from_user.username)
    if not user or user[5] != 1:
        await msg.answer("❌ Нет доступа")
        return

    # Статистика за разные периоды
    today_stats = await get_daily_profit_stats()
    week_stats = await get_profit_stats_period(7)
    month_stats = await get_profit_stats_period(30)
    total_stats = await get_total_profit_stats()

    text = (
        "📊 <b>Детальная статистика прибыли</b>\n\n"

        "🟢 <b>Сегодня:</b>\n"
        f"• Игры: {today_stats['games_count']}\n"
        f"• Прибыль: {today_stats['net_profit']:.2f} ₽\n"
        f"• ROI: {(today_stats['net_profit'] / today_stats['total_bets'] * 100) if today_stats['total_bets'] > 0 else 0:.1f}%\n\n"

        "🟡 <b>За 7 дней:</b>\n"
        f"• Игры: {week_stats['games_count']}\n"
        f"• Прибыль: {week_stats['net_profit']:.2f} ₽\n"
        f"• ROI: {(week_stats['net_profit'] / week_stats['total_bets'] * 100) if week_stats['total_bets'] > 0 else 0:.1f}%\n\n"

        "🔴 <b>За 30 дней:</b>\n"
        f"• Игры: {month_stats['games_count']}\n"
        f"• Прибыль: {month_stats['net_profit']:.2f} ₽\n"
        f"• ROI: {(month_stats['net_profit'] / month_stats['total_bets'] * 100) if month_stats['total_bets'] > 0 else 0:.1f}%\n\n"

        "🏦 <b>Всего:</b>\n"
        f"• Игры: {total_stats['games_count']}\n"
        f"• Прибыль: {total_stats['net_profit']:.2f} ₽\n"
        f"• ROI: {(total_stats['net_profit'] / total_stats['total_bets'] * 100) if total_stats['total_bets'] > 0 else 0:.1f}%\n\n"

        f"📈 <b>Средняя прибыль за игру:</b> {(total_stats['net_profit'] / total_stats['games_count']) if total_stats['games_count'] > 0 else 0:.2f} ₽"
    )

    await msg.answer(text, parse_mode="HTML")

# обработчик отмены игры

@dp.callback_query(F.data == "games", GameState.waiting_dice)
async def cancel_game(call: CallbackQuery, state: FSMContext):
    """Отмена игры и возврат средств"""
    data = await state.get_data()
    bet = data["bet"]
    username = data["username"]
    balance_before = data["balance_before"]

    # Возвращаем средства
    await update_user(call.from_user.id, "balance", balance_before)
    await add_transaction(username, "game_cancel", bet, data["emoji"], "canceled")

    # ОТЫГРЫШ: при отмене игры НЕ засчитываем отыгрыш
    # await update_wagering_requirement(call.from_user.id, bet)  # УБРАТЬ эту строку

    await safe_edit_message(call,
                            f"❌ <b>Игра отменена</b>\n\n"
                            f"💰 <b>{bet} ₽ возвращены на баланс</b>\n\n"
                            f"💳 <b>Текущий баланс:</b> {balance_before:.2f} ₽",
                            parse_mode="HTML",
                            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                [InlineKeyboardButton(text="🎮 Выбрать игру", callback_data="games")]
                            ])
                            )

    await state.clear()


# === Админ панель ===
@dp.callback_query(F.data == "admin")
async def admin_menu(call: CallbackQuery, state: FSMContext):
    """Админ меню с парными кнопками и иконками"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    # Получаем текущую комиссию
    current_commission = await get_game_commission()
    commission_percent = current_commission * 100

    kb = [
        # Баланс и финансы
        [
            InlineKeyboardButton(text="💳 Пополнить баланс", callback_data="admin_add"),
            InlineKeyboardButton(text="📉 Списать баланс", callback_data="admin_take")
        ],
        # Пользователи
        [
            InlineKeyboardButton(text="👤 Инфо о пользователе", callback_data="admin_user_info")
        ],
        # Промокоды
        [
            InlineKeyboardButton(text="🎁 Управление промокодами", callback_data="admin_promo"),
            InlineKeyboardButton(text="💰 Прибыль с игр", callback_data="admin_profit")
        ],
        # Настройки системы
        [
            InlineKeyboardButton(text="🎯 Лимиты игр", callback_data="admin_limits"),
            InlineKeyboardButton(text="📈 Статистика", callback_data="admin_stats")
        ],
        # Комиссия
        [
            InlineKeyboardButton(text="💰 Комиссия за игры", callback_data="admin_commission"),
            InlineKeyboardButton(text="💾 Управление кэшем", callback_data="admin_cache")
        ],
        # Управление
        [
            InlineKeyboardButton(text="📢 Сделать рассылку", callback_data="admin_broadcast")
        ],
        # Навигация
        [
            InlineKeyboardButton(text="🔙 В главное меню", callback_data="main")
        ]
    ]

    await safe_edit_message(
        call,
        f"⚙️ <b>Административная панель</b>\n\n"
        f"📊 <b>Текущая комиссия за игры:</b> {commission_percent:.1f}%\n\n"
        "Выберите действие для управления системой:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
        parse_mode="HTML"
    )


@dp.callback_query(F.data == "admin_profit")
async def admin_profit_stats(call: CallbackQuery):
    """Статистика прибыли с игр в админке"""
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    # Получаем статистику
    daily_stats = await get_daily_profit_stats()
    total_stats = await get_total_profit_stats()
    monthly_stats = await get_profit_stats_period(30)

    text = (
        "💰 <b>Прибыль с игр с ботом</b>\n\n"

        "📅 <b>Сегодня:</b>\n"
        f"• Игр: {daily_stats['games_count']}\n"
        f"• Прибыль: <b>{daily_stats['net_profit']:.2f} ₽</b>\n\n"

        "📊 <b>За 30 дней:</b>\n"
        f"• Игр: {monthly_stats['games_count']}\n"
        f"• Прибыль: <b>{monthly_stats['net_profit']:.2f} ₽</b>\n\n"

        "🏦 <b>Всего:</b>\n"
        f"• Игр: {total_stats['games_count']}\n"
        f"• Прибыль: <b>{total_stats['net_profit']:.2f} ₽</b>\n\n"

        f"📈 <b>ROI:</b> {(total_stats['net_profit'] / total_stats['total_bets'] * 100) if total_stats['total_bets'] > 0 else 0:.1f}%"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📊 Детальная статистика", callback_data="admin_profit_detail")],
            [InlineKeyboardButton(text="⬅️ В админку", callback_data="admin")]
        ]
    )

    await call.message.answer(text, parse_mode="HTML", reply_markup=kb)


@dp.callback_query(F.data == "admin_profit_detail")
async def admin_profit_detail(call: CallbackQuery):
    """Детальная статистика прибыли"""
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    # Используем ту же функцию что и для команды /profit_detail
    await profit_detail_command(call.message)
#
@dp.callback_query(F.data == "admin_user_info")
async def admin_user_info_start(call: CallbackQuery, state: FSMContext):
    """Начало поиска пользователя"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    text = (
        "👤 <b>Поиск информации о пользователе</b>\n\n"
        "Введите username пользователя (без @) или его ID:\n\n"
        "💡 <b>Примеры:</b>\n"
        "• <code>username123</code>\n"
        "• <code>123456789</code>\n\n"
        "🔍 <b>Поиск будет выполнен по username или user_id</b>"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin")]
        ]
    )

    await safe_edit_message(
        call,
        text,
        kb,
        "HTML"
    )
    await state.set_state(UserInfoState.waiting_username)


#
@dp.message(UserInfoState.waiting_username)
async def admin_user_info_show(msg: Message, state: FSMContext):
    """Отображение информации о пользователе"""
    try:
        user = await get_user_safe(msg.from_user.id, msg.from_user.username)
        if user[5] != 1:
            await msg.answer("❌ Нет доступа.")
            await state.clear()
            return

        username_or_id = msg.text.strip()

        # Получаем подробную информацию о пользователе
        user_info = await get_user_detailed_info(username_or_id)

        if not user_info:
            await msg.answer(
                f"❌ Пользователь <code>{username_or_id}</code> не найден!",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="🔄 Попробовать снова", callback_data="admin_user_info")],
                        [InlineKeyboardButton(text="⬅️ В админку", callback_data="admin")]
                    ]
                )
            )
            await state.clear()
            return

        # Распаковываем данные
        user_data = user_info['user_info']
        deposits_info = user_info['deposits_info']
        transactions_summary = user_info['transactions_summary']
        recent_transactions = user_info['recent_transactions']
        game_stats = user_info['game_stats']

        user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user_data

        # Формируем текст
        text = f"👤 <b>Подробная информация о пользователе</b>\n\n"

        text += f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
        text += f"📛 <b>Username:</b> @{username}\n"
        text += f"👑 <b>Статус:</b> {'👑 Администратор' if admin == 1 else '👤 Пользователь'}\n"
        text += f"🆕 <b>Новый пользователь:</b> {'✅ Да' if new_user_flag == 1 else '❌ Нет'}\n\n"

        text += f"💰 <b>Баланс:</b> {balance:.2f} ₽\n"
        text += f"🏆 <b>Победы/Поражения:</b> {wins}/{losses}\n"
        text += f"📊 <b>Процент побед:</b> {(wins / (wins + losses) * 100) if (wins + losses) > 0 else 0:.1f}%\n\n"

        text += f"💳 <b>Информация о депозитах:</b>\n"
        text += f"• Количество депозитов: {deposits_info['count']}\n"
        text += f"• Всего пополнено: {deposits_info['total_deposited']:.2f} ₽\n"
        text += f"• Отыграно: {deposits_info['total_wagering_done']:.2f}/{deposits_info['total_wagering_required']:.2f}\n"
        text += f"• Прогресс отыгрыша: {deposits_info['progress_percent']:.1f}%\n\n"

        text += f"🎮 <b>Игровая статистика:</b>\n"
        text += f"• Сыграно игр: {game_stats['games_played']}\n"
        text += f"• Всего поставлено: {game_stats['total_bets']:.2f} ₽\n"
        text += f"• Уплачено комиссий: {game_stats['total_commission_paid']:.2f} ₽\n\n"

        text += f"📈 <b>Финансовая статистика:</b>\n"
        for trans_type, data in transactions_summary.items():
            text += f"• {trans_type}: {data['count']} операций, {data['amount']:.2f} ₽\n"

        text += f"\n🕒 <b>Последние 10 операций:</b>\n"
        if recent_transactions:
            for i, (trans_type, amount, time_str, game, result) in enumerate(recent_transactions, 1):
                time_formatted = datetime.fromisoformat(time_str).strftime("%d.%m %H:%M")
                game_info = f" ({game})" if game else ""
                result_info = f" - {result}" if result else ""
                text += f"{i}. {time_formatted} - {trans_type}{game_info}: {amount:.2f} ₽{result_info}\n"
        else:
            text += "• Нет операций\n"

        # Клавиатура с действиями
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="💳 Пополнить баланс", callback_data=f"admin_add_balance:{user_id}"),
                    InlineKeyboardButton(text="📉 Списать баланс", callback_data=f"admin_take_balance:{user_id}")
                ],
                [
                    InlineKeyboardButton(text="🔄 Обновить информацию", callback_data="admin_user_info"),
                    InlineKeyboardButton(text="👤 Найти другого", callback_data="admin_user_info")
                ],
                [
                    InlineKeyboardButton(text="⬅️ В админку", callback_data="admin")
                ]
            ]
        )

        await msg.answer(text, parse_mode="HTML", reply_markup=kb)
        await state.clear()

    except Exception as e:
        print(f"❌ Ошибка при получении информации о пользователе: {e}")
        await msg.answer(
            "❌ Произошла ошибка при получении информации о пользователе.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🔄 Попробовать снова", callback_data="admin_user_info")],
                    [InlineKeyboardButton(text="⬅️ В админку", callback_data="admin")]
                ]
            )
        )
        await state.clear()


#
@dp.callback_query(F.data.startswith("admin_add_balance:"))
async def admin_quick_add_balance(call: CallbackQuery, state: FSMContext):
    """Быстрое пополнение баланса из информации о пользователе"""
    user_id = int(call.data.split(":")[1])

    await state.update_data(quick_user_id=user_id)
    await state.set_state(AdminState.add_balance_amount)

    await call.message.answer(
        f"💳 <b>Быстрое пополнение баланса</b>\n\nВведите сумму для пополнения пользователю ID {user_id}:",
        parse_mode="HTML")


@dp.callback_query(F.data.startswith("admin_take_balance:"))
async def admin_quick_take_balance(call: CallbackQuery, state: FSMContext):
    """Быстрое списание баланса из информации о пользователе"""
    user_id = int(call.data.split(":")[1])

    await state.update_data(quick_user_id=user_id)
    await state.set_state(AdminState.take_balance_amount)

    await call.message.answer(
        f"📉 <b>Быстрое списание баланса</b>\n\nВведите сумму для списания у пользователя ID {user_id}:",
        parse_mode="HTML")


#
@dp.callback_query(F.data == "admin_commission")
async def admin_commission_menu(call: CallbackQuery, state: FSMContext):
    """Меню управления комиссией за игры"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    # Получаем текущую комиссию
    current_commission = await get_game_commission()
    commission_percent = current_commission * 100

    text = (
        f"💰 <b>Управление комиссией за игры</b>\n\n"
        f"📊 <b>Текущая комиссия:</b> {commission_percent:.1f}%\n\n"
        f"💡 <b>Как работает комиссия:</b>\n"
        f"• Комиссия вычитается из выигрыша игроков\n"
        f"• Например, при ставке 100 ₽ и комиссии {commission_percent:.1f}%:\n"
        f"  - Выигрыш: {100 * (1 - current_commission):.1f} ₽\n"
        f"  - Комиссия казино: {100 * current_commission:.1f} ₽\n\n"
        f"🔢 <b>Введите новую комиссию в процентах (от 1 до 50):</b>"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin")]
        ]
    )

    await safe_edit_message(
        call,
        text,
        kb,
        "HTML"
    )
    await state.set_state(CommissionState.set_commission)


@dp.message(CommissionState.set_commission)
async def set_commission_handler(msg: Message, state: FSMContext):
    """Обработка установки новой комиссии"""
    try:
        user = await get_user_safe(msg.from_user.id, msg.from_user.username)
        if user[5] != 1:
            await msg.answer("❌ Нет доступа.")
            await state.clear()
            return

        # Проверяем введенное значение
        try:
            commission_percent = float(msg.text)
        except ValueError:
            await msg.answer("❌ Введите корректное число!")
            return

        # Проверяем диапазон
        if commission_percent < 1 or commission_percent > 50:
            await msg.answer("❌ Комиссия должна быть от 1% до 50%!")
            return

        # Конвертируем проценты в десятичную дробь
        commission_rate = commission_percent / 100

        # Обновляем комиссию в БД
        await update_game_commission(commission_rate)

        # Сообщение об успехе
        success_text = (
            f"✅ <b>Комиссия обновлена!</b>\n\n"
            f"💰 <b>Новая комиссия:</b> {commission_percent:.1f}%\n\n"
            f"📊 <b>Пример для ставки 100 ₽:</b>\n"
            f"• Выигрыш игрока: {100 * (1 - commission_rate):.1f} ₽\n"
            f"• Доход казино: {100 * commission_rate:.1f} ₽"
        )

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="⚙️ В админку", callback_data="admin")],
                [InlineKeyboardButton(text="💰 Управление комиссией", callback_data="admin_commission")]
            ]
        )

        await msg.answer(success_text, parse_mode="HTML", reply_markup=kb)
        await state.clear()

    except Exception as e:
        print(f"❌ Ошибка при установке комиссии: {e}")
        await msg.answer("❌ Произошла ошибка при установке комиссии.")
        await state.clear()


@dp.callback_query(F.data == "admin_promo")
async def admin_promo_menu(call: CallbackQuery, state: FSMContext):
    """Меню управления промокодами"""
    current_state = await state.get_state()
    if current_state:
        await state.clear()

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    # Получаем список всех промокодов
    promos = await get_all_promo_codes()

    text = "🎁 <b>Управление промокодами</b>\n\n"

    if promos:
        text += "📋 <b>Активные промокоды:</b>\n"
        for promo in promos:
            promo_id, code, amount, max_act, curr_act, created_by, created_at, is_active = promo
            status = "✅" if is_active else "❌"
            text += f"{status} <code>{code}</code> - {amount:.2f} ₽ ({curr_act}/{max_act} активаций)\n"
    else:
        text += "📝 Активных промокодов нет"

    kb = [
        [InlineKeyboardButton(text="➕ Создать промокод", callback_data="admin_create_promo")],
        [InlineKeyboardButton(text="🗑 Удалить промокод", callback_data="admin_delete_promo")],
        [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin")]
    ]

    # ИСПРАВЛЕНИЕ: используем call вместо callback
    await safe_edit_message(
        call,
        text,
        InlineKeyboardMarkup(inline_keyboard=kb),
        "HTML"
    )


@dp.callback_query(F.data == "admin_create_promo")
async def admin_create_promo_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(PromoState.create_code)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_promo")]
        ]
    )

    message_text = (
        "🎁 <b>Создание промокода</b>\n\n"
        "Введите код промокода (только буквы и цифры):"
    )

    # ИСПРАВЛЕНИЕ: используем call вместо callback
    await safe_edit_message(
        call,
        message_text,
        kb,
        "HTML"
    )


@dp.message(PromoState.create_code)
async def admin_create_promo_code(msg: Message, state: FSMContext):
    """Обработка кода промокода"""
    code = msg.text.strip().upper()

    if not code.isalnum():
        await msg.answer("❌ Промокод должен содержать только буквы и цифры!")
        return

    await state.update_data(code=code)
    await state.set_state(PromoState.create_amount)

    await msg.answer(
        f"✅ Код промокода: <code>{code}</code>\n\n"
        "Введите сумму бонуса в ₽:",
        parse_mode="HTML"
    )


@dp.message(PromoState.create_amount)
async def admin_create_promo_amount(msg: Message, state: FSMContext):
    """Обработка суммы промокода"""
    try:
        amount = float(msg.text)
        if amount <= 0:
            await msg.answer("❌ Сумма должна быть положительной!")
            return
    except ValueError:
        await msg.answer("❌ Введите корректное число!")
        return

    await state.update_data(amount=amount)
    await state.set_state(PromoState.create_max_activations)

    await msg.answer(
        f"✅ Сумма бонуса: {amount:.2f} ₽\n\n"
        "Введите максимальное количество активаций:",
        parse_mode="HTML"
    )


@dp.message(PromoState.create_max_activations)
async def admin_create_promo_activations(msg: Message, state: FSMContext):
    """Обработка количества активаций и создание промокода"""
    try:
        max_activations = int(msg.text)
        if max_activations <= 0:
            await msg.answer("❌ Количество активаций должно быть положительным!")
            return
    except ValueError:
        await msg.answer("❌ Введите целое число!")
        return

    data = await state.get_data()
    code = data['code']
    amount = data['amount']

    success = await create_promo_code(code, amount, max_activations, msg.from_user.id)

    if success:
        await msg.answer(
            f"✅ <b>Промокод создан!</b>\n\n"
            f"🎁 Код: <code>{code}</code>\n"
            f"💰 Сумма: {amount:.2f} ₽\n"
            f"📊 Активаций: 0/{max_activations}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🎁 К промокодам", callback_data="admin_promo")]
                ]
            )
        )
    else:
        await msg.answer(
            f"❌ Промокод <code>{code}</code> уже существует!",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🔄 Попробовать снова", callback_data="admin_create_promo")]
                ]
            )
        )

    await state.clear()


@dp.callback_query(F.data == "admin_delete_promo")
async def admin_delete_promo_start(call: CallbackQuery, state: FSMContext):
    promos = await get_all_promo_codes()
    active_promos = [p for p in promos if p[7] == 1]

    if not active_promos:
        await call.answer("❌ Нет активных промокодов для удаления", show_alert=True)
        return

    await state.set_state(PromoState.delete_code)

    text = "🗑 <b>Удаление промокода</b>\n\n"
    text += "Введите код промокода для удаления:\n\n"
    text += "📋 <b>Активные промокоды:</b>\n"
    for promo in active_promos:
        promo_id, code, amount, max_act, curr_act, created_by, created_at, is_active = promo
        text += f"• <code>{code}</code> - {amount:.2f} ₽ ({curr_act}/{max_act})\n"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="admin_promo")]
        ]
    )

    # ИСПРАВЛЕНИЕ: используем call вместо callback
    await safe_edit_message(
        call,
        text,
        kb,
        "HTML"
    )


@dp.message(PromoState.delete_code)
async def admin_delete_promo_process(msg: Message, state: FSMContext):
    """Обработка удаления промокода"""
    code = msg.text.strip().upper()

    promo = await get_promo_code(code)
    if not promo:
        await msg.answer("❌ Промокод не найден!")
        return

    await delete_promo_code(code)

    await msg.answer(
        f"✅ Промокод <code>{code}</code> удален!",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎁 К промокодам", callback_data="admin_promo")]
            ]
        )
    )

    await state.clear()


#
import requests


async def get_usd_rub_rate():
    """Получает актуальный курс USD/RUB от ЦБ РФ"""
    try:
        response = requests.get(
            "https://www.cbr-xml-daily.ru/daily_json.js",
            timeout=10
        )
        response.raise_for_status()
        data = response.json()

        # Получаем курс доллара
        usd_rate = data["Valute"]["USD"]["Value"]

        # Добавляем небольшую наценку (например 2%) для покрытия комиссий
        markup = 1.02
        final_rate = round(usd_rate * markup, 2)

        return final_rate

    except Exception as e:
        print(f"Ошибка получения курса ЦБ: {e}")
        # Возвращаем курс по умолчанию при ошибке
        return 95.0


@cached(ttl=30)  # Курсы валют меняются реже
async def get_exchange_rates():
    """Получает курсы валют с дополнительной информацией"""
    try:
        response = requests.get(
            "https://www.cbr-xml-daily.ru/daily_json.js",
            timeout=10
        )
        response.raise_for_status()
        data = response.json()

        usd_rate = data["Valute"]["USD"]["Value"]
        eur_rate = data["Valute"]["EUR"]["Value"]

        # Добавляем наценку 2%
        markup = 1.02
        usd_final = round(usd_rate * markup, 2)
        eur_final = round(eur_rate * markup, 2)

        return {
            "usd": usd_final,
            "eur": eur_final,
            "date": data["Date"],
            "previous_usd": data["Valute"]["USD"]["Previous"]
        }

    except Exception as e:
        print(f"Ошибка получения курсов: {e}")
        return {
            "usd": 95.0,
            "eur": 102.0,
            "date": datetime.now().isoformat(),
            "previous_usd": 94.0
        }


#
@dp.callback_query(F.data == "deposit")
async def deposit_start(call: CallbackQuery, state: FSMContext):
    """Начало пополнения через CryptoBot с комиссией 5%"""
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    _, username, balance, *_ = user

    exchange_rates = await get_exchange_rates()
    usd_rate = exchange_rates["usd"]
    rate_with_commission = usd_rate * 0.95  # Курс с учетом комиссии 5%

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обновить курс", callback_data="refresh_rate")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
        ]
    )

    message_text = (
        "💰 <b>Пополнение баланса</b>\n\n"
        f"💳 <b>Текущий баланс:</b> {balance:.2f} ₽\n\n"
        "💎 <b>Доступные методы оплаты:</b>\n"
        "• USDT (CryptoBot)\n\n"
        "💵 <b>Введите сумму пополнения в ₽:</b>\n"
        "Минимум: 10 ₽\nМаксимум: 100 000 ₽"
    )

    await safe_edit_message(
        call,
        message_text,
        keyboard,
        "HTML",
        DEPOSIT_PHOTO_PATH
    )
    await state.set_state(DepositState.waiting_amount)


#
async def safe_navigate(call: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup,
                        parse_mode: str = None, photo_path: str = None):
    """Безопасная навигация между меню"""
    try:
        # Используем универсальную функцию safe_edit_message
        await safe_edit_message(call, text, reply_markup, parse_mode, photo_path)
    except Exception as e:
        print(f"❌ Ошибка навигации: {e}")
        await call.message.answer(
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode
        )


# Обновите функцию withdraw_start
@dp.callback_query(F.data == "withdraw")
async def withdraw_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(WithdrawState.amount)

    user = await get_user_safe(call.from_user.id, call.from_user.username)
    user_id, username, balance, wins, losses, admin, wagering_requirement, total_deposits, new_user_flag = user

    wagering_info = await get_wagering_progress(user_id)
    withdrawable_amount = wagering_info['withdrawable']

    exchange_rates = await get_exchange_rates()
    usd_rate = exchange_rates["usd"]
    min_amount_rub = round(1.0 * usd_rate, 2)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
        ]
    )

    if withdrawable_amount > 0:
        message_text = (
            f"💳 <b>Вывод средств</b>\n\n"
            f"✅ <b>Доступно для вывода: {withdrawable_amount:.2f} ₽</b>\n\n"
            f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n"
            f"💰 <b>Минимальная сумма вывода:</b> {min_amount_rub:.2f} ₽\n"
            f"💎 <b>Эквивалент:</b> 1.0 USDT</b>\n\n"
            f"📝 <b>Чтобы вывести депозит необходимо отыграть его (1x)</b>\n\n"
            f"💵 <b>Введите сумму для вывода в ₽:</b>"
        )
    else:
        message_text = (
            f"💳 <b>Вывод средств</b>\n\n"
            f"❌ <b>Нет доступных средств для вывода</b>\n\n"
            f"💰 <b>Ваш баланс:</b> {balance:.2f} ₽\n\n"
            f"💡 <b>Для вывода нужно отыграть депозит (1x)</b>"
        )

    await safe_edit_message(
        call,
        message_text,
        keyboard,
        "HTML",
        WITHDRAW_PHOTO_PATH
    )


#
@dp.callback_query(F.data == "admin_promo")
async def back_to_admin_promo(call: CallbackQuery, state: FSMContext):
    """Возврат в меню промокодов"""
    await admin_promo_menu(call, state)


@dp.callback_query(F.data == "refresh_rate")
async def refresh_exchange_rate(call: CallbackQuery):
    """Обновляет курс валют"""
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    _, username, balance, *_ = user

    # Получаем актуальный курс
    exchange_rates = await get_exchange_rates()
    usd_rate = exchange_rates["usd"]

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обновить курс", callback_data="refresh_rate")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
        ]
    )

    message_text = (
        "💰 <b>Пополнение баланса</b>\n\n"
        f"💳 <b>Текущий баланс:</b> {balance:.2f} ₽\n\n"
        f"💵 <b>Актуальный курс (обновлен):</b>\n"
        f"• 1 USD = {usd_rate:.2f} ₽\n\n"
        "💎 <b>Доступные методы оплаты:</b>\n"
        "• USDT (CryptoBot)\n\n"
        "💵 <b>Введите сумму пополнения в ₽:</b>\n"
        "Минимум: 10 ₽\nМаксимум: 100 000 ₽"
    )

    # ЗАМЕНИТЕ этот блок на safe_edit_message:
    await safe_edit_message(
        call,
        message_text,
        keyboard,
        "HTML",
        DEPOSIT_PHOTO_PATH
    )

    await call.answer(f"✅ Курс обновлен: 1 USD = {usd_rate:.2f} ₽")


#
@dp.message(DepositState.waiting_amount)
async def deposit_amount(msg: Message, state: FSMContext):
    """Обработка суммы пополнения в ₽ с комиссией 5%"""
    try:
        amount_rub = float(msg.text)
    except ValueError:
        await msg.answer("❌ Введите корректную сумму в ₽!")
        return

    if amount_rub < 10:
        await msg.answer("❌ Минимальная сумма пополнения: 10 ₽")
        return

    if amount_rub > 100000:
        await msg.answer("❌ Максимальная сумма пополнения: 100 000 ₽")
        return

    # Получаем актуальный курс
    exchange_rates = await get_exchange_rates()
    usd_rate = exchange_rates["usd"]
    rate_with_commission = usd_rate * 0.95  # Курс с комиссией 5%

    # Рассчитываем сумму в USDT с учетом комиссии
    amount_usdt = round(amount_rub / rate_with_commission, 6)

    # Рассчитываем сколько пользователь заплатил бы без комиссии (для информации)
    amount_without_commission = round(amount_rub / usd_rate, 6)
    commission_usdt = round(amount_usdt - amount_without_commission, 6)

    if amount_usdt < 0.01:
        await msg.answer("❌ Сумма слишком мала для конвертации в USDT!")
        return

    # Создаем счет в CryptoBot
    invoice = await create_cryptobot_invoice(msg.from_user.id, amount_usdt)

    if not invoice:
        await msg.answer(
            "❌ <b>Ошибка при создании счета!</b>\n\n"
            "Попробуйте позже или обратитесь в техподдержку.",
            parse_mode="HTML"
        )
        await state.clear()
        return

    # Сохраняем данные для проверки оплаты
    payment_data = {
        "amount_rub": amount_rub,
        "usd_rate": usd_rate,
        "rate_with_commission": rate_with_commission,
        "amount_usdt": amount_usdt,
        "commission_usdt": commission_usdt,
        "invoice_id": invoice['invoice_id']
    }

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💎 Оплатить", url=invoice["pay_url"])],
            [InlineKeyboardButton(text="🔄 Проверить оплату",
                                  callback_data=f"check_payment:{invoice['invoice_id']}:{amount_rub}:{usd_rate}:{rate_with_commission}:{amount_usdt}")]
        ]
    )

    await msg.answer(
        f"💎 <b>Счет для оплаты создан!</b>\n\n"
        f"📋 <b>Детали пополнения:</b>\n"
        f"• Сумма к зачислению: <b>{amount_rub:.2f} ₽</b>\n"
        f"• Сумма к оплате: <b>{amount_usdt:.6f} USDT</b>\n\n"
        f"🆔 <b>ID счета:</b> <code>{invoice['invoice_id']}</code>\n\n"
        f"💳 <b>Для оплаты:</b>\n"
        f"1. Нажмите кнопку 'Оплатить'\n"
        f"2. Оплатите счет в боте @CryptoBot\n"
        f"3. Нажмите 'Проверить оплату'\n\n"
        f"⏰ <b>Счет действителен 15 минут</b>",
        parse_mode="HTML",
        reply_markup=keyboard
    )

    await state.clear()


#
@dp.callback_query(F.data.startswith("check_payment:"))
async def check_payment(call: CallbackQuery):
    """Проверка статуса оплаты с комиссией 5%"""
    parts = call.data.split(":")
    invoice_id = int(parts[1])
    amount_rub = float(parts[2]) if len(parts) > 2 else None
    usd_rate = float(parts[3]) if len(parts) > 3 else None
    rate_with_commission = float(parts[4]) if len(parts) > 4 else None
    amount_usdt = float(parts[5]) if len(parts) > 5 else None

    headers = {
        "Crypto-Pay-API-Token": CRYPTOBOT_API_TOKEN
    }

    try:
        response = requests.get(
            f"{CRYPTOBOT_API_URL}getInvoices",
            headers=headers,
            params={"invoice_ids": str(invoice_id)},
            timeout=30
        )
        response.raise_for_status()
        result = response.json()

        if result.get("ok") and result["result"]["items"]:
            invoice = result["result"]["items"][0]

            if invoice["status"] == "paid":
                user_id = int(invoice["payload"])

                # Если данные не переданы, получаем их из invoice
                if amount_rub is None:
                    current_rate = await get_usd_rub_rate()
                    amount_rub = float(invoice["amount"]) * current_rate
                    amount_usdt = float(invoice["amount"])
                    rate_with_commission = current_rate * 0.95
                    usd_rate = current_rate
                    commission_usdt = round(amount_usdt - (amount_rub / usd_rate), 6)
                else:
                    commission_usdt = round(amount_usdt - (amount_rub / usd_rate), 6)

                # Зачисляем средства на баланс (полную сумму в рублях)
                user = await get_user_safe(user_id, "")
                current_balance = user[2]
                new_balance = current_balance + amount_rub

                await update_balance(user_id, new_balance)
                await add_transaction(user[1], "deposit", amount_rub, "CryptoBot", "success")

                # СОЗДАЕМ ЗАПИСЬ О ДЕПОЗИТЕ С ТРЕБОВАНИЕМ ОТЫГРЫША
                await add_user_deposit(user_id, amount_rub)

                # Создаем клавиатуру с кнопкой "Назад"
                back_keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
                    ]
                )

                await safe_edit_message(call,
                                        f"✅ <b>Оплата подтверждена!</b>\n\n"
                                        f"📋 <b>Детали операции:</b>\n"
                                        f"• Зачислено на баланс: <b>{amount_rub:.2f} ₽</b>\n"
                                        f"• Оплачено: <b>{amount_usdt:.6f} USDT</b>\n\n"
                                        f"💳 <b>Новый баланс:</b> {new_balance:.2f} ₽\n\n"
                                        f"🎮 Приятной игры!",
                                        parse_mode="HTML",
                                        reply_markup=back_keyboard
                                        )

            elif invoice["status"] == "active":
                await call.answer("⏳ Счет еще не оплачен!", show_alert=True)
            else:
                await call.answer("❌ Счет просрочен или отменен!", show_alert=True)
        else:
            await call.answer("❌ Счет не найден!", show_alert=True)

    except Exception as e:
        await call.answer("❌ Ошибка проверки!", show_alert=True)



# === Лимиты ставок ===
@dp.callback_query(F.data == "admin_limits")
async def show_limits(call: CallbackQuery, state: FSMContext):
    bot_min, bot_max, chat_min, chat_max = await get_limits()
    text = (
        "⚙️ <b>Лимиты ставок</b>\n\n"
        f"🎮 С ботом:\n"
        f"  Минимум: <b>{bot_min}</b>\n"
        f"  Максимум: <b>{bot_max}</b>\n\n"
        f"👥 В чате (PvP):\n"
        f"  Минимум: <b>{chat_min}</b>\n"
        f"  Максимум: <b>{chat_max}</b>\n\n"
        "Введите новые лимиты в формате:\n"
        "`бот_мин бот_макс чат_мин чат_макс`\n"
        "Например: `10 2000 50 5000`"
    )
    await safe_edit_message(call, text, parse_mode="HTML")
    await state.set_state(LimitState.bot_min)


@dp.message(LimitState.bot_min)
async def update_limits_values(msg: Message, state: FSMContext):
    try:
        bot_min, bot_max, chat_min, chat_max = map(float, msg.text.split())
        await update_limits(bot_min, bot_max, chat_min, chat_max)
        await msg.answer(
            f"✅ Лимиты обновлены:\n"
            f"🎮 Бот: {bot_min}-{bot_max}\n"
            f"👥 Чат: {chat_min}-{chat_max}"
        )
        await state.clear()
    except Exception as e:
        await msg.answer("❌ Формат неверный. Пример: `10 2000 50 5000`", parse_mode="Markdown")


# === Пополнение баланса ===
@dp.callback_query(F.data == "admin_add")
async def admin_add(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminState.add_balance_user)
    await call.message.answer("Введите username пользователя (без @):")


@dp.message(AdminState.add_balance_user)
async def add_user(msg: Message, state: FSMContext):
    await state.update_data(username=msg.text)
    await state.set_state(AdminState.add_balance_amount)
    await msg.answer("Введите сумму пополнения:")


@dp.message(AdminState.add_balance_amount)
async def add_amount(msg: Message, state: FSMContext):
    data = await state.get_data()

    # Проверяем, откуда пришел запрос - из быстрого действия или обычного
    if 'quick_user_id' in data:
        # Быстрое действие из информации о пользователе
        user_id = data['quick_user_id']
        username_or_id = str(user_id)
    else:
        # Обычный запрос
        username_or_id = data["username"]

    amount_text = msg.text

    try:
        amount = float(amount_text)
        if amount <= 0:
            await msg.answer("❌ Сумма должна быть положительной!")
            return
    except ValueError:
        await msg.answer("❌ Введите корректное число.")
        return

    async with aiosqlite.connect(DB_PATH) as db:
        # БЕЗОПАСНЫЙ ПОИСК ПОЛЬЗОВАТЕЛЯ
        user_data = None

        # Сначала пробуем найти по ID (если ввод - число)
        if username_or_id.isdigit():
            async with db.execute(
                    "SELECT user_id, balance, username FROM users WHERE user_id = ?",
                    (int(username_or_id),)
            ) as c:
                user_data = await c.fetchone()

        # Если не нашли по ID или ввод не число - ищем по username
        if not user_data:
            async with db.execute(
                    "SELECT user_id, balance, username FROM users WHERE username = ?",
                    (username_or_id,)
            ) as c:
                user_data = await c.fetchone()

        if not user_data:
            await msg.answer("❌ Пользователь не найден.")
            await state.clear()
            return

        user_id, balance, username = user_data
        new_balance = balance + amount

        # БЕЗОПАСНОЕ ОБНОВЛЕНИЕ БАЛАНСА
        await db.execute(
            "UPDATE users SET balance = ? WHERE user_id = ?",
            (new_balance, user_id)
        )
        await db.commit()

    # Логируем операцию
    await add_transaction(username or str(user_id), "admin_deposit", amount)

    # Отправляем уведомление пользователю
    try:
        await bot.send_message(
            user_id,
            f"💳 <b>Администратор пополнил ваш баланс</b>\n\n"
            f"💰 Сумма: +{amount:.2f} ₽\n"
            f"💳 Новый баланс: {new_balance:.2f} ₽",
            parse_mode="HTML"
        )
    except Exception as e:
        print(f"❌ Не удалось уведомить пользователя: {e}")

    await msg.answer(
        f"✅ Пользователю @{username or user_id} добавлено {amount:.2f} ₽.\n"
        f"💰 Новый баланс: {new_balance:.2f} ₽"
    )
    await state.clear()


# === Списание баланса ===
@dp.callback_query(F.data == "admin_take")
async def admin_take(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminState.take_balance_user)
    await call.message.answer("Введите username или ID пользователя, у кого нужно списать:")


@dp.message(AdminState.take_balance_user)
async def take_user(msg: Message, state: FSMContext):
    await state.update_data(username=msg.text)
    await state.set_state(AdminState.take_balance_amount)
    await msg.answer("Введите сумму списания:")


@dp.message(AdminState.take_balance_amount)
async def take_amount(msg: Message, state: FSMContext):
    data = await state.get_data()

    # Проверяем, откуда пришел запрос - из быстрого действия или обычного
    if 'quick_user_id' in data:
        # Быстрое действие из информации о пользователе
        user_id = data['quick_user_id']
        username_or_id = str(user_id)
    else:
        # Обычный запрос
        username_or_id = data["username"]

    amount_text = msg.text

    try:
        amount = float(amount_text)
        if amount <= 0:
            await msg.answer("❌ Сумма должна быть положительной!")
            return
    except ValueError:
        await msg.answer("❌ Введите корректное число.")
        return

    async with aiosqlite.connect(DB_PATH) as db:
        # БЕЗОПАСНЫЙ ПОИСК ПОЛЬЗОВАТЕЛЯ
        user_data = None

        # Сначала пробуем найти по ID (если ввод - число)
        if username_or_id.isdigit():
            async with db.execute(
                    "SELECT user_id, balance, username FROM users WHERE user_id = ?",
                    (int(username_or_id),)
            ) as c:
                user_data = await c.fetchone()

        # Если не нашли по ID или ввод не число - ищем по username
        if not user_data:
            async with db.execute(
                    "SELECT user_id, balance, username FROM users WHERE username = ?",
                    (username_or_id,)
            ) as c:
                user_data = await c.fetchone()

        if not user_data:
            await msg.answer("❌ Пользователь не найден.")
            await state.clear()
            return

        user_id, balance, username = user_data

        # Проверяем, достаточно ли средств
        if amount > balance:
            await msg.answer(f"❌ Недостаточно средств. Максимум можно списать: {balance:.2f} ₽")
            await state.clear()
            return

        new_balance = max(0, balance - amount)

        # БЕЗОПАСНОЕ ОБНОВЛЕНИЕ БАЛАНСА
        await db.execute(
            "UPDATE users SET balance = ? WHERE user_id = ?",
            (new_balance, user_id)
        )
        await db.commit()

    # Логируем операцию
    await add_transaction(username or str(user_id), "admin_withdraw", amount)

    # Отправляем уведомление пользователю
    try:
        await bot.send_message(
            user_id,
            f"💳 <b>Администратор списал средства с вашего баланса</b>\n\n"
            f"💰 Сумма: -{amount:.2f} ₽\n"
            f"💳 Новый баланс: {new_balance:.2f} ₽",
            parse_mode="HTML"
        )
    except Exception as e:
        print(f"❌ Не удалось уведомить пользователя: {e}")

    await msg.answer(
        f"✅ У пользователя @{username or user_id} списано {amount:.2f} ₽.\n"
        f"💰 Новый баланс: {new_balance:.2f} ₽"
    )
    await state.clear()


@dp.message(SupportState.waiting_for_message)
async def support_message_received(msg: Message, state: FSMContext):
    """Обработка сообщения в поддержку ОТ ПОЛЬЗОВАТЕЛЯ"""

    # Проверяем, не является ли это ответом админа
    data = await state.get_data()
    if data.get("support_user_id"):
        # Это ответ админа - передаем в другую функцию
        await admin_reply_sent(msg, state)
        return

    # Это сообщение от пользователя
    support_text = msg.text.strip()

    if not support_text:
        await msg.answer("❌ Сообщение не может быть пустым!")
        return

    if len(support_text) < 5:
        await msg.answer("❌ Сообщение слишком короткое! Опишите проблему подробнее.")
        return

    # Сохраняем обращение
    active_support_requests[msg.from_user.id] = {
        "username": msg.from_user.username or msg.from_user.first_name,
        "message": support_text,
        "timestamp": datetime.now().isoformat()
    }

    # Формируем сообщение для чата поддержки
    support_message = (
        f"🆘 <b>Новое обращение в поддержку</b>\n\n"
        f"👤 <b>Пользователь:</b> @{msg.from_user.username or msg.from_user.first_name}\n"
        f"🆔 <b>ID:</b> <code>{msg.from_user.id}</code>\n"
        f"📅 <b>Время:</b> {datetime.now().strftime('%d.%m.%Y %H:%M')}\n\n"
        f"💬 <b>Сообщение:</b>\n"
        f"<i>{support_text}</i>\n\n"
        f"📝 <b>Для ответа нажмите кнопку ниже:</b>"
    )

    # Клавиатура для ответа
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📨 Ответить пользователю",
                                  callback_data=f"reply_support:{msg.from_user.id}")],
            [InlineKeyboardButton(text="✅ Закрыть обращение",
                                  callback_data=f"close_support:{msg.from_user.id}")]
        ]
    )

    # ОТПРАВЛЯЕМ В ЧАТ ПОДДЕРЖКИ
    support_chat_id = await get_support_chat_id()

    try:
        await bot.send_message(
            support_chat_id,
            support_message,
            parse_mode="HTML",
            reply_markup=kb
        )
        print(f"✅ Обращение в поддержку отправлено в чат {support_chat_id}")

        # Подтверждаем пользователю
        await msg.answer(
            "✅ <b>Ваше сообщение отправлено в поддержку!</b>\n\n"
            "⏳ <b>Среднее время ответа:</b> 5-15 минут\n"
            "💬 <b>Администратор ответит вам здесь</b>\n\n"
            "🔄 <b>Статус:</b> Ожидает ответа",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
                ]
            )
        )

    except Exception as e:
        print(f"❌ Ошибка отправки в чат поддержки: {e}")

        # Fallback: отправляем админу в ЛС
        try:
            await bot.send_message(
                ADMIN_ID,
                support_message,
                parse_mode="HTML",
                reply_markup=kb
            )

            await msg.answer(
                "✅ <b>Ваше сообщение отправлено в поддержку!</b>\n\n"
                "⏳ Ожидайте ответа администратора...",
                parse_mode="HTML"
            )
        except Exception as e2:
            print(f"❌ Ошибка отправки админу: {e2}")
            await msg.answer(
                "❌ <b>Ошибка при отправке сообщения!</b>\n\n"
                "Попробуйте позже или напишите напрямую администратору.",
                parse_mode="HTML"
            )

    await state.clear()


@dp.callback_query(F.data == "show_active_requests")
async def show_active_requests(call: CallbackQuery):
    """Показать активные обращения"""
    if not active_support_requests:
        await call.answer("📭 Активных обращений нет", show_alert=True)
        return

    requests_text = "📋 <b>Активные обращения:</b>\n\n"

    for user_id, request_data in active_support_requests.items():
        username = request_data.get('username', f'ID{user_id}')
        message_preview = request_data.get('message', '')[:30] + "..." if len(
            request_data.get('message', '')) > 30 else request_data.get('message', '')

        requests_text += f"👤 @{username} (<code>{user_id}</code>)\n"
        requests_text += f"💬 {message_preview}\n\n"

    await call.message.answer(requests_text, parse_mode="HTML")

# Обработчик ответа от администратора
@dp.message(SupportState.waiting_for_message)
async def admin_reply_sent(msg: Message, state: FSMContext):
    """Отправка ответа от администратора пользователю"""
    data = await state.get_data()
    user_id = data.get("support_user_id")

    # ЕСЛИ user_id ЕСТЬ - это ответ админа через кнопку "Ответить"
    if user_id:
        admin_reply = msg.text.strip()

        # Отправляем ответ пользователю
        user_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
            ]
        )

        try:
            await bot.send_message(
                user_id,
                "📨 <b>Ответ от техподдержки:</b>\n\n"
                f"{admin_reply}\n\n"
                "✅ <b>Ваш запрос закрыт</b>\n"
                "💬 Если у вас остались вопросы, создайте новый запрос в техподдержке.",
                parse_mode="HTML",
                reply_markup=user_keyboard
            )

            # Удаляем пользователя из активных запросов
            if user_id in active_support_requests:
                del active_support_requests[user_id]

            # ОТПРАВЛЯЕМ УВЕДОМЛЕНИЕ В ЧАТ ПОДДЕРЖКИ
            support_chat_id = await get_support_chat_id()
            try:
                notification_message = (
                    f"📨 <b>Ответ отправлен пользователю</b>\n\n"
                    f"👤 <b>Пользователь:</b> @{active_support_requests.get(user_id, {}).get('username', f'ID{user_id}')}\n"
                    f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
                    f"📅 <b>Время:</b> {datetime.now().strftime('%d.%m.%Y %H:%M')}\n\n"
                    f"💬 <b>Ответ администратора:</b>\n"
                    f"<i>{admin_reply}</i>"
                )

                await bot.send_message(
                    support_chat_id,
                    notification_message,
                    parse_mode="HTML"
                )
                print(f"✅ Уведомление об ответе отправлено в чат поддержки")

            except Exception as e:
                print(f"❌ Ошибка отправки уведомления в чат поддержки: {e}")

            # Подтверждаем админу
            await msg.answer(
                f"✅ <b>Ответ отправлен пользователю!</b>\n\n"
                f"💬 <b>Ваш ответ:</b>\n<code>{admin_reply}</code>\n\n"
                f"🆔 <b>ID пользователя:</b> <code>{user_id}</code>",
                parse_mode="HTML"
            )

        except Exception as e:
            await msg.answer(
                "❌ <b>Не удалось отправить ответ пользователю!</b>\n\n"
                "Возможно, пользователь заблокировал бота.",
                parse_mode="HTML"
            )

        await state.clear()

    # ЕСЛИ user_id НЕТ - это сообщение из чата поддержки
    else:
        # Проверяем, не является ли это ответом на существующее обращение
        await process_admin_reply_from_chat(msg)


async def process_admin_reply_from_chat(msg: Message):
    """Обработка ответа администратора из чата поддержки"""

    # Ищем, на какое обращение это может быть ответом
    # Простой способ: ищем в последних сообщениях упоминания ID пользователей
    message_text = msg.text.strip()

    # Способ 1: Ищем ID пользователя в тексте (например, "Ответ пользователю 123456789")
    user_id = None

    # Ищем цифровые ID в сообщении
    import re
    user_ids = re.findall(r'\b\d{7,10}\b', message_text)
    if user_ids:
        user_id = int(user_ids[0])
        # Проверяем, есть ли такой пользователь в активных обращениях
        if user_id not in active_support_requests:
            user_id = None

    # Способ 2: Если ID не найден в тексте, используем последнее активное обращение
    if not user_id and active_support_requests:
        # Берем последнее обращение
        user_id = list(active_support_requests.keys())[-1]
        print(f"🔄 Используем последнее активное обращение: {user_id}")

    if user_id and user_id in active_support_requests:
        # Это ответ на существующее обращение
        admin_reply = message_text

        # Отправляем ответ пользователю
        user_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
            ]
        )

        try:
            await bot.send_message(
                user_id,
                "📨 <b>Ответ от техподдержки:</b>\n\n"
                f"{admin_reply}\n\n"
                "✅ <b>Ваш запрос закрыт</b>\n"
                "💬 Если у вас остались вопросы, создайте новый запрос в техподдержке.",
                parse_mode="HTML",
                reply_markup=user_keyboard
            )

            # Удаляем из активных обращений
            username = active_support_requests[user_id].get('username', f'ID{user_id}')
            del active_support_requests[user_id]

            # Отправляем подтверждение в чат поддержки
            support_chat_id = await get_support_chat_id()
            confirmation_message = (
                f"✅ <b>Ответ доставлен пользователю!</b>\n\n"
                f"👤 <b>Пользователь:</b> @{username}\n"
                f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
                f"💬 <b>Ответ:</b> {admin_reply[:100]}..."
            )

            await bot.send_message(
                support_chat_id,
                confirmation_message,
                parse_mode="HTML"
            )

            print(f"✅ Ответ из чата отправлен пользователю {user_id}")

        except Exception as e:
            # Если не удалось отправить пользователю
            error_message = (
                f"❌ <b>Не удалось отправить ответ пользователю!</b>\n\n"
                f"👤 Пользователь: @{username}\n"
                f"🆔 ID: <code>{user_id}</code>\n"
                f"🚫 Ошибка: {str(e)}"
            )

            await bot.send_message(
                await get_support_chat_id(),
                error_message,
                parse_mode="HTML"
            )

    else:
        # Это новое сообщение от админа (не ответ на обращение)
        # Можно его проигнорировать или обработать как команду
        print("ℹ️ Сообщение админа не является ответом на обращение")


@dp.message(Command("reply"))
async def reply_command(msg: Message):
    """Команда для ответа пользователю: /reply USER_ID Текст ответа"""
    if msg.from_user.id != ADMIN_ID:
        return

    parts = msg.text.split(' ', 2)
    if len(parts) < 3:
        await msg.answer("❌ Использование: /reply USER_ID Текст ответа")
        return

    try:
        user_id = int(parts[1])
        admin_reply = parts[2]

        if user_id not in active_support_requests:
            await msg.answer("❌ Пользователь не имеет активных обращений")
            return

        # Отправляем ответ пользователю
        await bot.send_message(
            user_id,
            "📨 <b>Ответ от техподдержки:</b>\n\n"
            f"{admin_reply}\n\n"
            "✅ <b>Ваш запрос закрыт</b>",
            parse_mode="HTML"
        )

        # Удаляем обращение
        username = active_support_requests[user_id].get('username', f'ID{user_id}')
        del active_support_requests[user_id]

        await msg.answer(f"✅ Ответ отправлен пользователю @{username}")

    except ValueError:
        await msg.answer("❌ Неверный формат ID пользователя")
    except Exception as e:
        await msg.answer(f"❌ Ошибка: {str(e)}")

@dp.message(SupportState.waiting_for_message)
async def admin_reply_sent(msg: Message, state: FSMContext):
    """Отправка ответа от администратора пользователю"""
    data = await state.get_data()
    user_id = data.get("support_user_id")

    if user_id:  # Это ответ админа
        admin_reply = msg.text.strip()

        # Отправляем ответ пользователю
        user_keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
            ]
        )

        try:
            await bot.send_message(
                user_id,
                "📨 <b>Ответ от техподдержки:</b>\n\n"
                f"{admin_reply}\n\n"
                "✅ <b>Ваш запрос закрыт</b>\n"
                "💬 Если у вас остались вопросы, создайте новый запрос в техподдержке.",
                parse_mode="HTML",
                reply_markup=user_keyboard
            )

            # Удаляем пользователя из активных запросов
            if user_id in active_support_requests:
                del active_support_requests[user_id]

            # ОТПРАВЛЯЕМ УВЕДОМЛЕНИЕ В ЧАТ ПОДДЕРЖКИ
            support_chat_id = await get_support_chat_id()
            try:
                username = active_support_requests.get(user_id, {}).get('username', f'ID{user_id}')

                notification_message = (
                    f"📨 <b>Ответ отправлен пользователю</b>\n\n"
                    f"👤 <b>Пользователь:</b> @{username}\n"
                    f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
                    f"📅 <b>Время:</b> {datetime.now().strftime('%d.%m.%Y %H:%M')}\n\n"
                    f"💬 <b>Ответ администратора:</b>\n"
                    f"<i>{admin_reply}</i>"
                )

                await bot.send_message(
                    support_chat_id,
                    notification_message,
                    parse_mode="HTML"
                )
                print(f"✅ Уведомление об ответе отправлено в чат поддержки")

            except Exception as e:
                print(f"❌ Ошибка отправки уведомления в чат поддержки: {e}")

            # Подтверждаем админу
            await msg.answer(
                f"✅ <b>Ответ отправлен пользователю!</b>\n\n"
                f"💬 <b>Ваш ответ:</b>\n<code>{admin_reply}</code>\n\n"
                f"🆔 <b>ID пользователя:</b> <code>{user_id}</code>",
                parse_mode="HTML"
            )

        except Exception as e:
            await msg.answer(
                "❌ <b>Не удалось отправить ответ пользователю!</b>\n\n"
                "Возможно, пользователь заблокировал бота.",
                parse_mode="HTML"
            )

        await state.clear()
    else:
        # Это сообщение от обычного пользователя - обрабатываем как новое обращение
        await support_message_received(msg, state)

# === Статистика ===
@dp.callback_query(F.data == "admin_stats")
async def admin_stats(call: CallbackQuery):
    """Расширенная статистика с комиссионными доходами"""
    user = await get_user_safe(call.from_user.id, call.from_user.username)
    if user[5] != 1:
        return await call.answer("Нет доступа.", show_alert=True)

    # Получаем базовую статистику
    deposits, games = await get_stats()

    # Получаем статистику комиссий
    commission_stats = await get_commission_stats()

    # Получаем текущую комиссию
    current_commission = await get_game_commission()
    commission_percent = current_commission * 100

    # Получаем общую статистику по пользователям
    async with db_connection() as db:
        async with db.execute("SELECT COUNT(*) FROM users") as c:
            total_users_result = await c.fetchone()
            total_users = total_users_result[0] or 0

        async with db.execute("SELECT COUNT(*) FROM users WHERE new_user_flag = 1") as c:
            new_users_result = await c.fetchone()
            new_users = new_users_result[0] or 0

        async with db.execute("SELECT SUM(balance) FROM users") as c:
            total_balance_result = await c.fetchone()
            total_balance = total_balance_result[0] or 0.0

    text = (
        f"📊 <b>Расширенная статистика</b>\n\n"

        f"👥 <b>Пользователи:</b>\n"
        f"• Всего: {total_users}\n"
        f"• Новых: {new_users}\n"
        f"• Общий баланс: {total_balance:.2f} ₽\n\n"

        f"💰 <b>За последние 24 часа:</b>\n"
        f"• Пополнений: {deposits:.2f} ₽\n"
        f"• Сыграно игр: {games}\n"
        f"• Доход с комиссий: {commission_stats['daily']:.2f} ₽\n\n"

        f"📈 <b>За последние 30 дней:</b>\n"
        f"• Доход с комиссий: {commission_stats['monthly']:.2f} ₽\n\n"

        f"🏦 <b>Общая статистика:</b>\n"
        f"• Общий доход с комиссий: {commission_stats['total']:.2f} ₽\n"
        f"• Текущая комиссия: {commission_percent:.1f}%\n\n"

        f"💡 <b>Эффективность комиссии:</b>\n"
    )

    # Добавляем анализ эффективности
    if commission_stats['monthly'] > 0:
        avg_daily_commission = commission_stats['monthly'] / 30
        text += f"• Среднедневной доход: {avg_daily_commission:.2f} ₽\n"

        if games > 0:
            avg_commission_per_game = commission_stats['daily'] / games if games > 0 else 0
            text += f"• Средняя комиссия с игры: {avg_commission_per_game:.2f} ₽"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💰 Управление комиссией", callback_data="admin_commission")],
            [InlineKeyboardButton(text="⬅️ Назад в админку", callback_data="admin")]
        ]
    )

    await call.message.answer(text, parse_mode="HTML", reply_markup=kb)


# === Рассылка ===
@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminState.mailing_text)
    await call.message.answer("Введите текст рассылки:")


@dp.message(AdminState.mailing_text)
async def broadcast_send(msg: Message, state: FSMContext):
    text = msg.text
    count = 0
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT user_id FROM users") as c:
            async for (uid,) in c:
                try:
                    await bot.send_message(uid, f"📢 Рассылка PB Casino:\n\n{text}")
                    count += 1
                except:
                    continue
    await msg.answer(f"✅ Рассылка отправлена {count} пользователям.")
    await state.clear()


# === PvP Игры ===
GAME_TYPES = {
    "cub": "🎲",
    "dar": "🎯",
    "boul": "🎳",
    "bas": "🏀",
    "foot": "⚽️"
}


def back_to_games_kb():
    """Клавиатура возврата к играм"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад к играм", callback_data="games")]
        ]
    )


def back_to_profile_kb():
    """Клавиатура возврата в профиль"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="profile")]
        ]
    )


@dp.callback_query(F.data.startswith("reply_support:"))
async def reply_support_start(call: CallbackQuery, state: FSMContext):
    """Начало ответа на обращение в поддержку"""
    user_id = int(call.data.split(":")[1])

    # Сохраняем ID пользователя, которому отвечаем
    await state.update_data(
        support_user_id=user_id,
        original_message_id=call.message.message_id
    )

    # Переходим в состояние ожидания ответа админа
    await state.set_state(SupportState.waiting_for_admin_reply)

    # Получаем информацию о пользователе
    user_info = active_support_requests.get(user_id, {})
    username = user_info.get('username', f'ID{user_id}')
    user_message = user_info.get('message', '')[:100] + "..." if len(
        user_info.get('message', '')) > 100 else user_info.get('message', '')

    await call.message.answer(
        f"📨 <b>Ответ пользователю</b>\n\n"
        f"👤 <b>Пользователь:</b> @{username}\n"
        f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
        f"💬 <b>Сообщение:</b>\n<i>{user_message}</i>\n\n"
        f"✍️ <b>Введите ваш ответ:</b>\n\n"
        f"💡 <b>Подсказка:</b> Ответ будет отправлен пользователю и закроет обращение",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="❌ Отменить ответ", callback_data="cancel_reply")]
            ]
        )
    )


@dp.callback_query(F.data == "cancel_reply")
async def cancel_reply(call: CallbackQuery, state: FSMContext):
    """Отмена ответа пользователю"""
    await state.clear()
    await call.message.answer("❌ Ответ отменен")
    await call.answer("Ответ отменен")


@dp.message(SupportState.waiting_for_admin_reply)
async def admin_reply_sent(msg: Message, state: FSMContext):
    """Обработка ответа администратора пользователю"""
    data = await state.get_data()
    user_id = data.get("support_user_id")

    if not user_id:
        await msg.answer("❌ Ошибка: не найден пользователь для ответа")
        await state.clear()
        return

    admin_reply = msg.text.strip()

    if not admin_reply:
        await msg.answer("❌ Ответ не может быть пустым!")
        return

    # Получаем информацию о пользователе
    user_info = active_support_requests.get(user_id, {})
    username = user_info.get('username', f'ID{user_id}')

    # Отправляем ответ пользователю
    user_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎮 Главное меню", callback_data="main")]
        ]
    )

    try:
        await bot.send_message(
            user_id,
            "📨 <b>Ответ от техподдержки:</b>\n\n"
            f"{admin_reply}\n\n"
            "✅ <b>Ваш запрос закрыт</b>\n"
            "💬 Если у вас остались вопросы, создайте новый запрос в техподдержке.",
            parse_mode="HTML",
            reply_markup=user_keyboard
        )

        # Удаляем пользователя из активных запросов
        if user_id in active_support_requests:
            del active_support_requests[user_id]

        # Обновляем оригинальное сообщение в чате поддержки
        original_message_id = data.get("original_message_id")
        if original_message_id:
            try:
                support_chat_id = await get_support_chat_id()
                await bot.edit_message_text(
                    chat_id=support_chat_id,
                    message_id=original_message_id,
                    text=f"✅ <b>ОБРАЩЕНИЕ ЗАКРЫТО</b>\n\n"
                         f"👤 Пользователь: @{username}\n"
                         f"🆔 ID: <code>{user_id}</code>\n"
                         f"💬 Ответ отправлен: {admin_reply[:50]}...",
                    parse_mode="HTML"
                )
            except Exception as e:
                print(f"❌ Не удалось обновить сообщение: {e}")

        # Подтверждаем админу
        await msg.answer(
            f"✅ <b>Ответ отправлен пользователю!</b>\n\n"
            f"👤 <b>Пользователь:</b> @{username}\n"
            f"🆔 <b>ID:</b> <code>{user_id}</code>\n"
            f"💬 <b>Ваш ответ:</b>\n<code>{admin_reply}</code>",
            parse_mode="HTML"
        )

        print(f"✅ Ответ отправлен пользователю {user_id}")

    except Exception as e:
        error_msg = str(e)
        if "bot was blocked" in error_msg.lower():
            await msg.answer(
                f"❌ <b>Пользователь заблокировал бота!</b>\n\n"
                f"👤 @{username}\n"
                f"🆔 <code>{user_id}</code>\n\n"
                f"Обращение удалено из активных.",
                parse_mode="HTML"
            )
            # Удаляем заблокированного пользователя
            if user_id in active_support_requests:
                del active_support_requests[user_id]
        else:
            await msg.answer(
                f"❌ <b>Ошибка при отправке ответа:</b>\n{error_msg}",
                parse_mode="HTML"
            )

    await state.clear()

@dp.callback_query(F.data.startswith("del_game_"))
async def delete_game(callback: CallbackQuery):
    """Удаление игры создателем"""
    try:
        game_uuid = callback.data.split("_")[-1]
        user_id = callback.from_user.id

        if game_uuid not in active_games:
            await callback.answer("❌ Игра не найдена.", show_alert=True)
            return

        game = active_games[game_uuid]

        # Проверяем, является ли пользователь создателем игры
        if game["creator_id"] != user_id:
            await callback.answer("❌ Только создатель игры может её удалить.", show_alert=True)
            return

        # Проверяем, не началась ли уже игра
        if game.get("started"):
            await callback.answer("❌ Игра уже началась, удаление невозможно.", show_alert=True)
            return

        # Возвращаем средства создателю
        creator = await get_user_safe(user_id, "")
        if creator:
            current_balance = creator[2]
            bet = game["bet"]
            new_balance = current_balance + bet
            await update_balance(user_id, new_balance)
            await add_transaction(creator[1], "game_deleted_refund", bet, "System", f"Game deleted: {game_uuid}")

        # ВАЖНО: Помечаем игру как УДАЛЕННУЮ в БД
        await mark_game_deleted(game_uuid)

        # Удаляем ссылки из player_active_game
        if user_id in player_active_game:
            del player_active_game[user_id]

        # Удаляем игру из active_games
        del active_games[game_uuid]

        # Обновляем сообщение
        await callback.message.edit_text(
            f"🗑 <b>Игра удалена</b>\n\n"
            f"💰 Ставка {bet} ₽ возвращена на ваш баланс\n"
            f"💳 Новый баланс: {new_balance} ₽",
            parse_mode="HTML"
        )

        await callback.answer("✅ Игра удалена", show_alert=True)

    except Exception as e:
        print(f"❌ Ошибка при удалении игры: {e}")
        await callback.answer("❌ Ошибка при удалении игры", show_alert=True)

async def mark_game_deleted(game_uuid):
    """Помечает игру как удаленную в БД"""
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE pvp_games SET status = 'deleted' WHERE id = ?", (game_uuid,))
            await db.commit()
            print(f"✅ Игра {game_uuid} помечена как удаленная в БД")
    except Exception as e:
        print(f"❌ Ошибка пометки игры как удаленной: {e}")


@dp.callback_query(F.data == "support")
async def support_start(call: CallbackQuery, state: FSMContext):
    """Начало обращения в поддержку"""
    await state.set_state(SupportState.waiting_for_message)

    text = (
        "🆘 <b>Техническая поддержка</b>\n\n"
        "💬 <b>Опишите вашу проблему или вопрос:</b>\n\n"
        "📝 Примеры:\n"
        "• «Не проходит пополнение счета»\n"
        "• «Не работает игра в кости»\n"
        "• «Вопрос по выводу средств»\n"
        "• «Предложение по улучшению»\n\n"
        "⏳ <b>Среднее время ответа:</b> 5-15 минут\n"
        "🕒 <b>Режим работы:</b> 24/7"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="main")]
        ]
    )

    await safe_edit_message(call, text, kb, "HTML")


# === Настройки лимитов ===
async def init_limits():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
                         CREATE TABLE IF NOT EXISTS limits
                         (
                             id
                             INTEGER
                             PRIMARY
                             KEY
                             CHECK
                         (
                             id =
                             1
                         ),
                             bot_min REAL DEFAULT 10,
                             bot_max REAL DEFAULT 2000,
                             chat_min REAL DEFAULT 10,
                             chat_max REAL DEFAULT 2000
                             )
                         """)
        await db.execute("""
                         INSERT
                         OR IGNORE INTO limits (id) VALUES (1)
                         """)
        await db.commit()


@cached(ttl=300, key_prefix="limits")
async def get_limits():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT bot_min, bot_max, chat_min, chat_max FROM limits WHERE id = 1") as c:
            row = await c.fetchone()
    return row or (10, 2000, 10, 2000)


async def update_limits(bot_min, bot_max, chat_min, chat_max):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
                         UPDATE limits
                         SET bot_min=?,
                             bot_max=?,
                             chat_min=?,
                             chat_max=?
                         WHERE id = 1
                         """, (bot_min, bot_max, chat_min, chat_max))
        await db.commit()


# === Очистка старых игр ===
async def cleanup_old_games():
    """Очищает игры старше 1 часа"""
    current_time = datetime.now()
    games_to_remove = []

    for game_uuid, game in active_games.items():
        game_time = datetime.fromisoformat(game.get('created_at', current_time.isoformat()))
        if (current_time - game_time).total_seconds() > 3600:  # 1 час
            games_to_remove.append(game_uuid)

    for game_uuid in games_to_remove:
        game = active_games[game_uuid]
        # Возвращаем ставку создателю
        if game["creator_id"] in player_active_game:
            del player_active_game[game["creator_id"]]
        if game.get("opponent_id") in player_active_game:
            del player_active_game[game["opponent_id"]]
        del active_games[game_uuid]


# === Периодическая очистка ===
async def scheduled_cleanup():
    """Периодическая очистка старых игр"""
    while True:
        await asyncio.sleep(1800)  # 30 минут
        await cleanup_old_games()


# === Запуск ===
async def main():
    print("✅ Бот запущен...")
    await init_db()
    await migrate_database()
    await init_limits()

    await asyncio.sleep(1)

    await startup_processing()
    await restore_active_games()
    await setup_graceful_shutdown(bot, dp)
    await force_clear_backup()
    await fix_all_balances()
    await create_profit_stats_table()

    # Запускаем фоновые задачи
    asyncio.create_task(scheduled_cleanup())
    asyncio.create_task(backup_active_games())
    asyncio.create_task(check_pending_dice_rolls())  # ДОБАВЬТЕ ЭТУ СТРОЧКУ
    # Запускаем graceful shutdown handler
    await setup_graceful_shutdown(bot, dp)

    try:
        await dp.start_polling(bot)
    except Exception as e:
        print(f"❌ Ошибка при работе бота: {e}")
    finally:
        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())