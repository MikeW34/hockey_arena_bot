# 🏒 Хоккейный Telegram-бот

## Запуск
1. `pip install -r requirements.txt`
2. Создать `.env` с `BOT_TOKEN=...`
3. `python bot.py`

## Файлы
- `bot.py` — хендлеры, меню, матч-раннер, дуэли
- `match.py` — движок матча (генератор событий, 3 периода × 20 мин, перерывы 15 мин)
- `duel_math.py` — вероятности: дуэли по редкости, шанс гола, апсеты (1:10)
- `game.py` — загрузка команд/игроков из `teams.json`
- `leagues.py` — лиги, призы, страны, лимиты команд
- `storage.py` — пользователи в `data/users.json`
- `config.py` — токен и тайминги (PERIOD_SECONDS / BREAK_SECONDS)
- `teams.json` — команды, составы (основа 6 + запас 20), редкости

## Настройки времени
В `.env` (по умолчанию — боевые):
- `PERIOD_SECONDS=1200` (20 мин)
- `BREAK_SECONDS=900` (15 мин)
- `OVERTIME_SECONDS=300`

Для локального теста: `PERIOD_SECONDS=20`, `BREAK_SECONDS=10`.
