"""Загрузка команд и игроков из teams.json."""

import json
import os
from typing import Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

RARITY_EMOJI = {
    "бронза": "🥉",
    "серебро": "🥈",
    "золото": "🥇",
    "легенда": "💎",
}

POSITION_EMOJI = {
    "вратарь": "🥅",
    "защитник": "🛡️",
    "нападающий": "⚡",
}


def _load() -> List[Dict]:
    with open(os.path.join(BASE_DIR, "teams.json"), "r", encoding="utf-8") as f:
        return json.load(f)["teams"]


def get_teams() -> List[Dict]:
    return _load()


def get_team(team_id: str) -> Optional[Dict]:
    for team in _load():
        if team["id"] == team_id:
            return team
    return None


def get_all_players() -> List[Dict]:
    players = []
    for team in _load():
        for p in team["players"]:
            p = dict(p)
            p["team_id"] = team["id"]
            p["team_name"] = team["name"]
            players.append(p)
    return players


def get_player_by_id(player_id: int) -> Optional[Dict]:
    for p in get_all_players():
        if p["id"] == player_id:
            return p
    return None


def get_players_by_position(position: str) -> List[Dict]:
    return [p for p in get_all_players() if p["position"] == position]


def main_squad(team: Dict) -> List[Dict]:
    return [p for p in team["players"] if p.get("is_main")]


def bench(team: Dict) -> List[Dict]:
    return [p for p in team["players"] if not p.get("is_main")]


def team_rating(team: Dict) -> float:
    """Рейтинг команды = среднее рейтингов шести игроков основы."""
    squad = main_squad(team)
    if not squad:
        return 0.0
    return round(sum(player_rating(p) for p in squad) / len(squad), 1)


def player_rating(player: Dict) -> float:
    stats = player.get("stats", {})
    if not stats:
        return 0.0
    return round(sum(stats.values()) / len(stats), 1)
