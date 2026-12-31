"""Простое JSON-хранилище пользователей (data/users.json)."""

import asyncio
import json
import os
from typing import Dict, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
USERS_FILE = os.path.join(DATA_DIR, "users.json")

_lock = asyncio.Lock()
_cache: Optional[Dict[str, dict]] = None


def _default_user(user_id: int) -> dict:
    return {
        "user_id": user_id,
        "name": None,
        "team_name": None,
        "league": None,
        "team_id": None,        # состав-основа (red / black)
        "countries": ["RU"],
        "matches": 0,
        "wins": 0,
        "rating": 1000,
        "duel_wins": 0,
        "duel_losses": 0,
        "created_at": None,
    }


def _ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _load_sync() -> Dict[str, dict]:
    global _cache
    if _cache is not None:
        return _cache
    _ensure_dir()
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                _cache = json.load(f)
        except (json.JSONDecodeError, OSError):
            _cache = {}
    else:
        _cache = {}
    return _cache


def _save_sync():
    _ensure_dir()
    tmp = USERS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_cache or {}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, USERS_FILE)


def _get_sync(user_id: int) -> dict:
    data = _load_sync()
    key = str(user_id)
    if key not in data:
        data[key] = _default_user(user_id)
    return data[key]


async def get_user(user_id: int) -> dict:
    async with _lock:
        return dict(_get_sync(user_id))


async def update_user(user_id: int, **fields) -> dict:
    async with _lock:
        user = _get_sync(user_id)
        user.update(fields)
        _save_sync()
        return dict(user)


async def all_users() -> Dict[str, dict]:
    async with _lock:
        return {k: dict(v) for k, v in _load_sync().items()}


async def get_user_sync(user_id: int) -> dict:
    """Без блокировки — только для чтения из уже загруженного кэша."""
    return dict(_get_sync(user_id))
