import os
from dotenv import load_dotenv

load_dotenv()


def get_token() -> str:
    """Получает токен из .env и проверяет, что он есть"""
    token = os.getenv("BOT_TOKEN")
    if token is None:
        raise ValueError(
            "❌ Токен бота не найден!\n"
            "Проверьте, что в папке проекта есть файл .env\n"
            "и в нём написано: BOT_TOKEN=ваш_токен_сюда"
        )
    return token


BOT_TOKEN = get_token()

# ---- Игровые константы ----
# Период идёт 20 минут реального времени, перерыв между периодами — 15 минут.
# Для локальных тестов можно поставить 0.02 и 0.02 (≈1.2 сек).
PERIOD_SECONDS = float(os.getenv("PERIOD_SECONDS", "1200"))
BREAK_SECONDS = float(os.getenv("BREAK_SECONDS", "900"))
OVERTIME_SECONDS = float(os.getenv("OVERTIME_SECONDS", "300"))

# «Виртуальные» минуты периода, между которыми распределяются эпизоды
VIRTUAL_MINUTES = [1, 3, 5, 8, 11, 14, 17, 19]
# Пауза между эпизодами матча (секунды)
EPISODE_DELAY_SECONDS = float(os.getenv("EPISODE_DELAY_SECONDS", "20"))
MINUTE_DELAY_SECONDS = float(os.getenv("MINUTE_DELAY_SECONDS", "4"))