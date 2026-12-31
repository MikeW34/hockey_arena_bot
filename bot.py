"""Хоккейный Telegram-бот — главный файл."""

import asyncio
import html
import logging
import random
from datetime import datetime

from aiogram import Bot, Dispatcher, F, types
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

import duel_math
import game
import storage
from config import (BOT_TOKEN, BREAK_SECONDS, EPISODE_DELAY_SECONDS,
                    MINUTE_DELAY_SECONDS, PERIOD_SECONDS, VIRTUAL_MINUTES)
from leagues import LEAGUES, LEAGUE_ORDER, available_leagues
from match import MatchEngine

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("hockey")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()

# user_id -> asyncio.Task матча
active_matches: dict[int, asyncio.Task] = {}


def esc(value) -> str:
    """Экранирует пользовательский текст для HTML-разметки Telegram."""
    return html.escape(str(value if value is not None else ""))


# ============================================================ состояния
class Onboarding(StatesGroup):
    team_name = State()


class ProfileStates(StatesGroup):
    name = State()


# ============================================================ клавиатуры
def kb_main():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏒 Сыграть матч", callback_data="act:play"),
         InlineKeyboardButton(text="📋 Состав команды", callback_data="act:team")],
        [InlineKeyboardButton(text="🏆 Лиги", callback_data="act:leagues"),
         InlineKeyboardButton(text="🔄 Коллекция", callback_data="act:collection")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="act:profile"),
         InlineKeyboardButton(text="⭐ Рейтинг", callback_data="act:rating")],
        [InlineKeyboardButton(text="⚔️ Дуэли", callback_data="act:duel"),
         InlineKeyboardButton(text="❓ Помощь", callback_data="act:help")],
    ])


def kb_back(to: str = "menu:main", label: str = "⬅️ Назад"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=to)],
    ])


def kb_teams(prefix: str, back: str = "menu:main"):
    rows = []
    for team in game.get_teams():
        rows.append([InlineKeyboardButton(
            text=f"{team['emoji']} {team['name']}", callback_data=f"{prefix}:{team['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_main_back():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")],
    ])


def progress_bar(pct: float, width: int = 10) -> str:
    filled = int(round(pct / 100 * width))
    return "█" * filled + "░" * (width - filled)


# ============================================================ вспомогательное
def roster_text(team: dict) -> str:
    """Текст состава команды (основа + запас)."""
    main = game.main_squad(team)
    bench = game.bench(team)
    lines = [f"🏒 <b>{esc(team['name']).upper()}</b>",
             f"👤 Тренер: {esc(team['coach'])}", "",
             f"🔴 <b>ОСНОВНОЙ СОСТАВ ({len(main)} игроков)</b>", ""]

    for title, pos, emoji in (("Вратари", "вратарь", "🥅"),
                              ("Защитники", "защитник", "🛡️"),
                              ("Нападающие", "нападающий", "⚡")):
        group = [p for p in main if p["position"] == pos]
        if group:
            lines.append(f"{emoji} <b>{title}:</b>")
            for p in group:
                lines.append(f"#{p['number']} {esc(p['name'])} {esc(p['surname'])} "
                             f"{game.RARITY_EMOJI.get(p.get('rarity', 'бронза'), '')}")
            lines.append("")

    if bench:
        lines.append(f"🔄 <b>Запасные ({len(bench)} игроков):</b>")
        for p in bench:
            lines.append(f"#{p['number']} {esc(p['name'])} {esc(p['surname'])} ({p['position']}) "
                         f"{game.RARITY_EMOJI.get(p.get('rarity', 'бронза'), '')}")
    return "\n".join(lines)


def player_card_text(p: dict) -> str:
    s = p["stats"]
    role = duel_math.pick_role(p)
    return (
        f"🏒 <b>КАРТОЧКА ИГРОКА</b>\n\n"
        f"#{p['number']} <b>{esc(p['name'])} {esc(p['surname'])}</b>\n"
        f"📍 {p['position'].capitalize()} · "
        f"{duel_math.RARITY_LABEL.get(p.get('rarity', 'бронза'), '')}\n"
        f"🎭 Роль: {role}\n\n"
        f"📊 <b>Характеристики:</b>\n"
        f"🎯 Бросок: {s['бросок']}\n"
        f"🔄 Пас: {s['пас']}\n"
        f"⚡ Скорость: {s['скорость']}\n"
        f"💪 Сила: {s['сила']}\n"
        f"🫁 Выносливость: {s['выносливость']}\n\n"
        f"⭐ Рейтинг игрока: {duel_math.player_rating(p)}"
    )


async def main_menu_text(user: dict) -> str:
    return (
        f"🏒 <b>Добро пожаловать, {esc(user.get('name') or 'игрок')}!</b>\n\n"
        f"Ваша команда: <b>{esc(user.get('team_name') or '—')}</b>\n"
        f"Лига: <b>{esc(user.get('league') or 'не выбрана')}</b>\n\n"
        f"Выберите действие из меню ниже:"
    )


# ============================================================ старт и онбординг
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    user = await storage.get_user(message.from_user.id)
    if not user.get("team_name"):
        await state.set_state(Onboarding.team_name)
        await message.answer(
            "🏒 <b>Добро пожаловать в хоккейный менеджер!</b>\n\n"
            "Для начала введите название вашей команды (может быть любым):"
        )
        return
    await message.answer(await main_menu_text(user), reply_markup=kb_main())


@dp.message(Onboarding.team_name, F.text)
async def onboarding_team(message: types.Message, state: FSMContext):
    name = message.text.strip()[:32]          # храним как есть, экранируем при выводе
    await state.clear()
    user = await storage.update_user(
        message.from_user.id,
        team_name=name,
        name=message.from_user.first_name,
        team_id="red",
        countries=game.get_team("red")["countries"],
        created_at=datetime.now().isoformat(timespec="seconds"),
    )
    await message.answer(
        f"✅ Команда <b>{esc(name)}</b> создана!\n\n" + await main_menu_text(user),
        reply_markup=kb_main(),
    )


@dp.message(Command("menu"))
async def cmd_menu(message: types.Message):
    user = await storage.get_user(message.from_user.id)
    if not user.get("team_name"):
        await message.answer("Сначала напишите /start и задайте имя команды.")
        return
    await message.answer(await main_menu_text(user), reply_markup=kb_main())


# ============================================================ главное меню
@dp.callback_query(F.data == "menu:main")
async def cb_main(call: CallbackQuery, state: FSMContext):
    await state.clear()
    user = await storage.get_user(call.from_user.id)
    await call.message.edit_text(await main_menu_text(user), reply_markup=kb_main())
    await call.answer()


@dp.callback_query(F.data == "act:help")
async def cb_help(call: CallbackQuery):
    text = (
        "📋 <b>ПОМОЩЬ</b>\n\n"
        "🏒 <b>Сыграть матч</b> — матч идёт сам: 3 периода, эпизод каждые "
        f"{int(EPISODE_DELAY_SECONDS)} сек\n"
        f"   перерывы по {int(BREAK_SECONDS // 60)} мин, эпизоды приходят автоматически\n"
        "📋 <b>Состав команды</b> — просмотр составов команд\n"
        "🏆 <b>Лиги</b> — выбор лиги по составу команды\n"
        "🔄 <b>Коллекция</b> — игроки и общая статистика\n"
        "👤 <b>Профиль</b> — имя, команда, лига, статистика\n"
        "⭐ <b>Рейтинг</b> — рейтинг команд\n"
        "⚔️ <b>Дуэли</b> — 1 на 1 с игроком той же позиции\n\n"
        "🏆 <b>Доступные лиги:</b>\n"
        "• КХЛ — Кубок Гагарина (23 команды)\n"
        "• НХЛ — Кубок Стэнли (32 команды)\n"
        "• ВХЛ — Кубок Петрова (26 команд)\n"
        "• МХЛ — Кубок Харламова (30 команд)\n\n"
        "Команды: /start /menu /match /team /player /duel /help"
    )
    await call.message.edit_text(text, reply_markup=kb_main_back())
    await call.answer()


# ============================================================ состав команды
@dp.callback_query(F.data == "act:team")
async def cb_team_menu(call: CallbackQuery):
    await call.message.edit_text(
        "📋 <b>ВЫБЕРИТЕ КОМАНДУ</b>\n\nНажмите на команду для просмотра состава:",
        reply_markup=kb_teams("team:view"),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("team:view:"))
async def cb_team_view(call: CallbackQuery):
    team = game.get_team(call.data.split(":", 2)[2])
    if not team:
        await call.answer("Команда не найдена", show_alert=True)
        return
    await call.message.edit_text(roster_text(team), reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад к выбору команд", callback_data="act:team")],
            [InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")],
        ]))
    await call.answer()


# ============================================================ лиги
@dp.callback_query(F.data == "act:leagues")
async def cb_leagues(call: CallbackQuery):
    user = await storage.get_user(call.from_user.id)
    countries = user.get("countries") or ["RU"]
    allowed = available_leagues(countries)

    rows = []
    for name in LEAGUE_ORDER:
        info = LEAGUES[name]
        mark = "" if name in allowed else " 🔒"
        rows.append([InlineKeyboardButton(text=f"{info['emoji']} {name}{mark}",
                                          callback_data=f"league:pick:{name}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")])

    await call.message.edit_text(
        "🏆 <b>ВЫБЕРИТЕ ЛИГУ</b>\n\n"
        f"Состав команды: {esc(', '.join(countries))}\n"
        f"Доступно лиг: {len(allowed)}\n\n"
        "Нажмите на лигу, чтобы присоединиться:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("league:pick:"))
async def cb_league_pick(call: CallbackQuery):
    league = call.data.split(":", 2)[2]
    info = LEAGUES.get(league)
    user = await storage.get_user(call.from_user.id)
    if not info:
        await call.answer("Лига не найдена", show_alert=True)
        return
    if not info["countries"] & set(user.get("countries") or ["RU"]):
        await call.answer(
            f"🔒 Ваш состав не подходит для {league}.\nНужны страны: {info['countries_text']}",
            show_alert=True)
        return

    await storage.update_user(call.from_user.id, league=league)
    text = (
        f"🏒 <b>ЛИГА: {league}</b>\n\n"
        f"📋 {info['full']}\n\n"
        f"🏆 Главный приз: {info['prize']}\n"
        f"📊 Команды: {info['teams']}\n"
        f"🌍 Страны: {info['countries_text']}\n\n"
        f"✅ Вы успешно присоединились к лиге!"
    )
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад к лигам", callback_data="act:leagues")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")],
    ]))
    await call.answer()


# ============================================================ коллекция
@dp.callback_query(F.data == "act:collection")
async def cb_collection(call: CallbackQuery):
    await call.message.edit_text(
        "🔄 <b>КОЛЛЕКЦИЯ</b>\n\nВыберите раздел:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📋 Коллекция игроков", callback_data="coll:players")],
            [InlineKeyboardButton(text="📊 Общая статистика", callback_data="coll:stats")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]))
    await call.answer()


@dp.callback_query(F.data == "coll:players")
async def cb_coll_players(call: CallbackQuery):
    teams = game.get_teams()
    rows = []
    for t in teams:
        main_n, bench_n = len(game.main_squad(t)), len(game.bench(t))
        rows.append([InlineKeyboardButton(
            text=f"{t['emoji']} {t['name']}: основа {main_n} · запас {bench_n} · всего {main_n + bench_n}",
            callback_data=f"team:view:{t['id']}")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="act:collection")])
    await call.message.edit_text(
        "🔄 <b>КОЛЛЕКЦИЯ ИГРОКОВ</b>\n\nНажмите на команду, чтобы посмотреть состав:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data == "coll:stats")
async def cb_coll_stats(call: CallbackQuery):
    teams = game.get_teams()
    total = main = bench = 0
    rarity_count = {}
    for t in teams:
        m, b = len(game.main_squad(t)), len(game.bench(t))
        total += m + b
        main += m
        bench += b
        for p in t["players"]:
            r = p.get("rarity", "бронза")
            rarity_count[r] = rarity_count.get(r, 0) + 1

    text = (
        "📊 <b>ОБЩАЯ СТАТИСТИКА</b>\n\n"
        f"👥 Всего игроков у всех команд: <b>{total}</b>\n"
        f"🔴 В основном составе: <b>{main}</b>\n"
        f"🔄 В запасе: <b>{bench}</b>\n\n"
        "💎 <b>По редкости:</b>\n" +
        "\n".join(f"• {duel_math.RARITY_LABEL[k]}: {rarity_count.get(k, 0)}"
                  for k in duel_math.RARITIES)
    )
    await call.message.edit_text(text, reply_markup=kb_back("act:collection"))
    await call.answer()


# ============================================================ профиль
@dp.callback_query(F.data == "act:profile")
async def cb_profile(call: CallbackQuery):
    user = await storage.get_user(call.from_user.id)
    text = (
        "👤 <b>ПРОФИЛЬ</b>\n\n"
        f"📌 Имя: <b>{esc(user.get('name') or '—')}</b>\n"
        f"🏒 Команда: <b>{esc(user.get('team_name') or '—')}</b>\n"
        f"🏆 Лига: <b>{esc(user.get('league') or 'не выбрана')}</b>\n\n"
        "📊 <b>Статистика:</b>\n"
        f"🏒 Матчей: {user.get('matches', 0)}\n"
        f"🏆 Побед: {user.get('wins', 0)}\n"
        f"⚔️ Дуэлей: {user.get('duel_wins', 0) + user.get('duel_losses', 0)} "
        f"(побед {user.get('duel_wins', 0)})\n"
        f"⭐ Рейтинг: {user.get('rating', 1000)}"
    )
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Изменить имя", callback_data="profile:rename")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
    ]))
    await call.answer()


@dp.callback_query(F.data == "profile:rename")
async def cb_profile_rename(call: CallbackQuery, state: FSMContext):
    await state.set_state(ProfileStates.name)
    await call.message.edit_text("✏️ Введите новое имя (оно будет отображаться как ваш тег):")
    await call.answer()


@dp.message(ProfileStates.name, F.text)
async def profile_rename_done(message: types.Message, state: FSMContext):
    await state.clear()
    user = await storage.update_user(message.from_user.id, name=message.text.strip()[:32])
    await message.answer(
        f"✅ Имя изменено на <b>{esc(user['name'])}</b>!\n\n" + await main_menu_text(user),
        reply_markup=kb_main())


# ============================================================ рейтинг
@dp.callback_query(F.data == "act:rating")
async def cb_rating(call: CallbackQuery):
    teams = game.get_teams()
    rows = sorted(((t["name"], game.team_rating(t)) for t in teams),
                  key=lambda x: x[1], reverse=True)
    medals = ["🥇", "🥈", "🥉"]
    lines = ["⭐ <b>РЕЙТИНГ КОМАНД</b>", ""]
    for i, (name, rating) in enumerate(rows):
        lines.append(f"{medals[i] if i < len(medals) else '•'} {esc(name)} — {rating}")

    users = await storage.all_users()
    player_rows = sorted(
        ((u.get("team_name"), u.get("rating", 1000)) for u in users.values() if u.get("team_name")),
        key=lambda x: x[1], reverse=True)
    if player_rows:
        lines.append("")
        lines.append("👥 <b>Команды игроков:</b>")
        for i, (name, rating) in enumerate(player_rows[:10]):
            lines.append(f"{i + 1}. {esc(name)} — {rating}")

    await call.message.edit_text("\n".join(lines), reply_markup=kb_back())
    await call.answer()


# ============================================================ матч
@dp.callback_query(F.data == "act:play")
async def cb_play(call: CallbackQuery):
    uid = call.from_user.id
    if uid in active_matches and not active_matches[uid].done():
        await call.answer("⚠️ Матч уже идёт! Дождитесь окончания.", show_alert=True)
        return
    user = await storage.get_user(uid)
    if not user.get("team_name"):
        await call.answer("Сначала задайте имя команды через /start", show_alert=True)
        return

    teams = game.get_teams()
    my_team_id = user.get("team_id") or "red"
    my_comp = game.get_team(my_team_id)
    opponent = next((t for t in teams if t["id"] != my_team_id), teams[0])

    await call.message.edit_text(
        "🏒 <b>МАТЧ</b>\n\n"
        f"Ваша команда: <b>{esc(user['team_name'])}</b>\n"
        f"Состав: {my_comp['emoji']} {esc(my_comp['name'])} (рейтинг {game.team_rating(my_comp)})\n"
        f"Соперник: {opponent['emoji']} {esc(opponent['name'])} "
        f"(рейтинг {game.team_rating(opponent)})\n\n"
        f"⏱ Матч идёт автоматически: 3 периода, эпизод каждые {int(EPISODE_DELAY_SECONDS)} сек,\n"
        f"перерывы по {int(BREAK_SECONDS // 60)} мин.\n"
        "Эпизоды будут приходить автоматически.\n\n"
        "Нажмите кнопку, чтобы начать:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="▶️ Начать матч", callback_data=f"match:start:{opponent['id']}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
        ]))
    await call.answer()


@dp.callback_query(F.data.startswith("match:start:"))
async def cb_match_start(call: CallbackQuery):
    uid = call.from_user.id
    if uid in active_matches and not active_matches[uid].done():
        await call.answer("⚠️ Матч уже идёт!", show_alert=True)
        return

    user = await storage.get_user(uid)
    my_team_id = user.get("team_id") or "red"
    my_comp = dict(game.get_team(my_team_id))
    opp_comp = dict(game.get_team(call.data.split(":", 2)[2]))
    my_comp["name"] = esc(user.get("team_name") or "Моя команда")

    await call.message.edit_text("⏳ Матч начинается...", reply_markup=None)
    await call.answer()

    task = asyncio.create_task(run_match(call.message.chat.id, uid, my_comp, opp_comp, user))
    active_matches[uid] = task


async def run_match(chat_id: int, uid: int, my_team: dict, opp_team: dict, user: dict):
    """Проигрывает матч в реальном времени: минута за минутой."""
    engine = MatchEngine(my_team, opp_team)
    try:
        for ev in engine.run():
            etype = ev["type"]

            if etype == "episode":
                await bot.send_message(
                    chat_id, f"⏳ <b>Начался эпизод {ev['index']}!</b>")
                await asyncio.sleep(1)

            elif etype == "minute":
                await bot.send_message(chat_id, ev["text"])
                await asyncio.sleep(MINUTE_DELAY_SECONDS)

            elif etype == "break":
                mins = int(round(BREAK_SECONDS / 60))
                await bot.send_message(
                    chat_id,
                    f"⏸️ <b>ПЕРЕРЫВ {mins} МИНУТ</b>\n\nМатч продолжится автоматически.")
                await asyncio.sleep(BREAK_SECONDS)

            elif etype == "shootout":
                await bot.send_message(chat_id, ev["text"])
                await asyncio.sleep(3)

            else:  # start / period
                await bot.send_message(chat_id, ev["text"])
                await asyncio.sleep(2)

        # --- итоги и статистика ---
        await bot.send_message(chat_id, engine.summary())

        won = engine.winner == my_team["name"]
        ra = user.get("rating", 1000)
        rb = round(game.team_rating(opp_team) * 10)
        expected = 1 / (1 + 10 ** ((rb - ra) / 400))
        delta = round(32 * ((1 if won else 0) - expected))
        await storage.update_user(
            uid,
            matches=user.get("matches", 0) + 1,
            wins=user.get("wins", 0) + (1 if won else 0),
            rating=ra + delta,
        )
        await bot.send_message(
            chat_id,
            (f"📊 Статистика обновлена!\n"
             f"🏆 {'Победа!' if won else 'Поражение'} · "
             f"рейтинг {'+' if delta >= 0 else ''}{delta} → {ra + delta}\n\n"
             "Нажмите /menu, чтобы вернуться в главное меню."))
    except asyncio.CancelledError:
        await bot.send_message(chat_id, "⏹ Матч прерван.")
    except Exception as e:  # noqa
        log.exception("Ошибка в матче: %s", e)
        await bot.send_message(chat_id, esc(f"❌ Ошибка во время матча: {e}"))
    finally:
        active_matches.pop(uid, None)


# ============================================================ дуэли
@dp.callback_query(F.data == "act:duel")
async def cb_duel_menu(call: CallbackQuery):
    user = await storage.get_user(call.from_user.id)
    text = (
        "⚔️ <b>ДУЭЛИ</b>\n\n"
        "Дуэль — это поединок 1 на 1 между игроками одной позиции.\n"
        "Шанс победы зависит от редкости игрока и его характеристик.\n\n"
        f"📊 Ваши дуэли: побед {user.get('duel_wins', 0)}, "
        f"поражений {user.get('duel_losses', 0)}\n\n"
        "Выберите позицию для дуэли:"
    )
    rows = [
        [InlineKeyboardButton(text="🥅 Вратарь", callback_data="duel:pos:вратарь")],
        [InlineKeyboardButton(text="🛡️ Защитник", callback_data="duel:pos:защитник")],
        [InlineKeyboardButton(text="⚡ Нападающий", callback_data="duel:pos:нападающий")],
        [InlineKeyboardButton(text="🎲 Случайная позиция", callback_data="duel:rand")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu:main")],
    ]
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data == "duel:rand")
async def cb_duel_rand(call: CallbackQuery):
    pos = random.choice(["вратарь", "защитник", "нападающий"])
    await show_my_players(call, pos)


@dp.callback_query(F.data.startswith("duel:pos:"))
async def cb_duel_pos(call: CallbackQuery):
    await show_my_players(call, call.data.split(":", 2)[2])


async def show_my_players(call: CallbackQuery, position: str):
    user = await storage.get_user(call.from_user.id)
    comp = game.get_team(user.get("team_id") or "red")
    players = sorted([p for p in comp["players"] if p["position"] == position],
                     key=duel_math.player_rating, reverse=True)[:10]
    rows = [[InlineKeyboardButton(
        text=f"#{p['number']} {p['name']} {p['surname']} · {duel_math.player_rating(p)} "
             f"{game.RARITY_EMOJI.get(p.get('rarity', 'бронза'), '')}",
        callback_data=f"duel:me:{p['id']}")] for p in players]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="act:duel")])
    await call.message.edit_text(
        f"⚔️ <b>ВЫБЕРИТЕ СВОЕГО ИГРОКА</b>\n\nПозиция: {position}\n"
        f"Состав: {comp['emoji']} {esc(comp['name'])}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data.startswith("duel:me:"))
async def cb_duel_me(call: CallbackQuery):
    my_id = int(call.data.split(":", 2)[2])
    me = game.get_player_by_id(my_id)
    if not me:
        await call.answer("Игрок не найден", show_alert=True)
        return
    user = await storage.get_user(call.from_user.id)
    comp = game.get_team(user.get("team_id") or "red")
    opp = next(t for t in game.get_teams() if t["id"] != comp["id"])
    pool = sorted([p for p in opp["players"] if p["position"] == me["position"]],
                  key=duel_math.player_rating, reverse=True)[:10]
    rows = [[InlineKeyboardButton(
        text=f"#{p['number']} {p['name']} {p['surname']} · {duel_math.player_rating(p)} "
             f"{game.RARITY_EMOJI.get(p.get('rarity', 'бронза'), '')}",
        callback_data=f"duel:go:{my_id}:{p['id']}")] for p in pool]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"duel:pos:{me['position']}")])
    await call.message.edit_text(
        f"⚔️ <b>ВЫБЕРИТЕ СОПЕРНИКА</b>\n\n"
        f"Ваш игрок: #{me['number']} {esc(me['name'])} {esc(me['surname'])} "
        f"({duel_math.RARITY_LABEL.get(me.get('rarity', 'бронза'), '')})\n"
        f"Позиция: {me['position']}\n"
        f"Команда соперника: {opp['emoji']} {esc(opp['name'])}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@dp.callback_query(F.data.startswith("duel:go:"))
async def cb_duel_go(call: CallbackQuery):
    _, _, a_id, b_id = call.data.split(":")
    me = game.get_player_by_id(int(a_id))
    opp = game.get_player_by_id(int(b_id))
    if not me or not opp:
        await call.answer("Игрок не найден", show_alert=True)
        return

    chance = duel_math.duel_win_chance(me, opp)
    pct = round(chance * 100)
    winner, _ = duel_math.resolve_duel(me, opp)

    text = (
        "⚔️ <b>ДУЭЛЬ</b>\n\n"
        f"🔵 <b>{esc(me['name'])} {esc(me['surname'])}</b>\n"
        f"   {duel_math.RARITY_LABEL.get(me.get('rarity', 'бронза'), '')} · "
        f"рейтинг {duel_math.player_rating(me)}\n\n"
        f"🔴 <b>{esc(opp['name'])} {esc(opp['surname'])}</b>\n"
        f"   {duel_math.RARITY_LABEL.get(opp.get('rarity', 'бронза'), '')} · "
        f"рейтинг {duel_math.player_rating(opp)}\n\n"
        f"🎲 Шанс победы: <b>{pct}%</b>\n"
        f"{progress_bar(pct)}\n\n"
    )
    if winner is me:
        text += (f"🏆 <b>ПОБЕДА!</b> {esc(me['name'])} {esc(me['surname'])} "
                 f"обыгрывает {esc(opp['name'])} {esc(opp['surname'])}!")
        user = await storage.get_user(call.from_user.id)
        await storage.update_user(call.from_user.id, duel_wins=user.get("duel_wins", 0) + 1)
    else:
        text += (f"💥 <b>ПОРАЖЕНИЕ!</b> {esc(opp['name'])} {esc(opp['surname'])} "
                 f"оказался сильнее.")
        user = await storage.get_user(call.from_user.id)
        await storage.update_user(call.from_user.id, duel_losses=user.get("duel_losses", 0) + 1)

    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚔️ Ещё дуэль", callback_data="act:duel")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="menu:main")],
    ]))
    await call.answer()


# ============================================================ команды (совместимость)
@dp.message(Command("team"))
async def cmd_team(message: types.Message):
    teams = game.get_teams()
    text = "📋 <b>СОСТАВЫ КОМАНД</b>\n\n"
    for t in teams:
        text += (f"{t['emoji']} <b>{esc(t['name'])}</b> — "
                 f"{len(game.main_squad(t))} основа / {len(game.bench(t))} запас\n")
    text += "\nПодробнее — в меню «Состав команды»."
    await message.answer(text, reply_markup=kb_main())


@dp.message(Command("player"))
async def cmd_player(message: types.Message):
    if not message.text:
        return
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Укажите номер игрока. Пример: /player 10")
        return
    try:
        pid = int(args[1])
    except ValueError:
        await message.answer("Номер игрока должен быть числом. Пример: /player 10")
        return
    player = game.get_player_by_id(pid)
    if not player:
        await message.answer("Игрок не найден!")
        return
    await message.answer(player_card_text(player))


@dp.message(Command("match"))
async def cmd_match(message: types.Message):
    user = await storage.get_user(message.from_user.id)
    if not user.get("team_name"):
        await message.answer("Сначала напишите /start и задайте имя команды.")
        return
    await message.answer("Откройте меню /menu → «🏒 Сыграть матч».", reply_markup=kb_main())


@dp.message(Command("duel"))
async def cmd_duel(message: types.Message):
    await message.answer(
        "⚔️ Дуэли доступны в меню: /menu → «⚔️ Дуэли».\n"
        "Выберите позицию, своего игрока и соперника — бот покажет шанс победы.",
        reply_markup=kb_main())


@dp.message(Command("help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "📋 <b>Команды:</b>\n\n"
        "/start — главное меню\n"
        "/menu — главное меню\n"
        "/match — начать матч\n"
        "/team — составы команд\n"
        "/player [ID] — карточка игрока\n"
        "/duel — дуэли\n"
        "/help — помощь")


# ============================================================ запуск
async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())