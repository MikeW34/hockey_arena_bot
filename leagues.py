"""Лиги: правила участия, призы, количество команд."""

from typing import Optional

COUNTRIES = {
    "KZ": "🇰🇿 Казахстан",
    "BY": "🇧🇾 Беларусь",
    "CN": "🇨🇳 Китай",
    "US": "🇺🇸 США",
    "CA": "🇨🇦 Канада",
    "RU": "🇷🇺 Россия",
}

KHL_COUNTRIES = {"RU", "KZ", "BY", "CN"}
NHL_COUNTRIES = {"US", "CA"}
VHL_COUNTRIES = {"RU"}

LEAGUES = {
    "КХЛ": {
        "full": "Континентальная Хоккейная Лига",
        "prize": "Кубок Гагарина",
        "teams": 23,
        "countries": KHL_COUNTRIES,
        "countries_text": "Россия, Казахстан, Беларусь, Китай",
        "emoji": "🏒",
    },
    "НХЛ": {
        "full": "Национальная Хоккейная Лига",
        "prize": "Кубок Стэнли",
        "teams": 32,
        "countries": NHL_COUNTRIES,
        "countries_text": "США, Канада",
        "emoji": "🏒",
    },
    "ВХЛ": {
        "full": "Высшая Хоккейная Лига",
        "prize": "Кубок Петрова",
        "teams": 26,
        "countries": VHL_COUNTRIES,
        "countries_text": "Россия",
        "emoji": "🏒",
    },
    "МХЛ": {
        "full": "Молодёжная Хоккейная Лига",
        "prize": "Кубок Харламова",
        "teams": 30,
        "countries": VHL_COUNTRIES,
        "countries_text": "Россия",
        "emoji": "🏒",
    },
}

LEAGUE_ORDER = ["КХЛ", "НХЛ", "ВХЛ", "МХЛ"]


def can_join(league: str, countries) -> bool:
    """Может ли состав из указанных стран играть в лиге."""
    if league not in LEAGUES:
        return False
    return bool(LEAGUES[league]["countries"] & set(countries))


def available_leagues(countries):
    """Список лиг, доступных для состава."""
    return [name for name in LEAGUE_ORDER if can_join(name, countries)]


def league_info(name: str) -> Optional[dict]:
    return LEAGUES.get(name)
