"""Математика: рейтинги, вероятности голов, дуэли, апсеты."""

import random
from typing import Dict, Optional

# ---------------------------------------------------------------- редкость
RARITIES = ["бронза", "серебро", "золото", "легенда"]
RARITY_LABEL = {
    "бронза": "🥉 Бронза",
    "серебро": "🥈 Серебро",
    "золото": "🥇 Золото",
    "легенда": "💎 Легенда",
}
RARITY_WEIGHT = {"бронза": 1, "серебро": 2, "золото": 3, "легенда": 4}
# Базовый шанс победить игрока редкости X игроком редкости Y (таблица-«якорь»)
# строки — мой уровень, столбцы — уровень соперника
DUEL_TABLE = {
    "бронза":  {"бронза": 50, "серебро": 35, "золото": 22, "легенда": 12},
    "серебро": {"бронза": 65, "серебро": 50, "золото": 34, "легенда": 20},
    "золото":  {"бронза": 78, "серебро": 66, "золото": 50, "легенда": 32},
    "легенда": {"бронза": 88, "серебро": 80, "золото": 68, "легенда": 50},
}

# Какая характеристика решает дуэль по роли игрока
ROLE_STAT = {
    "снайпер": "бросок",
    "плеймейкер": "пас",
    "энфорсер": "сила",
    "талант-центр": "выносливость",
    "вратарь": "выносливость",
    "защитник": "сила",
    "нападающий": "бросок",
}


def player_rating(p: Dict) -> float:
    stats = p.get("stats", {})
    return round(sum(stats.values()) / len(stats), 1) if stats else 0.0


def team_rating(team: Dict) -> float:
    squad = [p for p in team.get("players", []) if p.get("is_main")]
    if not squad:
        return 0.0
    return round(sum(player_rating(p) for p in squad) / len(squad), 1)


# ---------------------------------------------------------------- дуэли
def duel_win_chance(a: Dict, b: Dict) -> float:
    """Шанс (0..1), что игрок A выиграет дуэль у игрока B."""
    ra, rb = a.get("rarity", "бронза"), b.get("rarity", "бронза")
    base = DUEL_TABLE[ra][rb] / 100.0

    # поправка на разницу характеристик (максимум ±12%)
    stat_a = a.get("stats", {})
    stat_b = b.get("stats", {})
    va = sum(stat_a.values()) / len(stat_a) if stat_a else 50
    vb = sum(stat_b.values()) / len(stat_b) if stat_b else 50
    base += (va - vb) / 100.0 * 0.12

    return max(0.03, min(0.95, base))


def resolve_duel(a: Dict, b: Dict, rng: Optional[random.Random] = None):
    rng = rng or random
    chance = duel_win_chance(a, b)
    winner = a if rng.random() < chance else b
    return winner, chance


# ---------------------------------------------------------------- матч
def goal_chance(attacker: Dict, goalie: Dict, defenders=None) -> float:
    """Шанс, что бросок нападающего станет голом."""
    shoot = attacker.get("stats", {}).get("бросок", 70)
    # вратарь: выносливость + сила как «сэйв-рейтинг»
    gk = goalie.get("stats", {})
    save = (gk.get("выносливость", 80) + gk.get("сила", 80)) / 2

    chance = 0.16 + (shoot - save) * 0.0035  # база ~16%

    if defenders:
        block = sum(d.get("stats", {}).get("сила", 70) for d in defenders) / len(defenders)
        chance -= (block - 70) * 0.0015

    # редкость атакующего чуть повышает шанс
    chance += RARITY_WEIGHT.get(attacker.get("rarity", "бронза"), 1) * 0.012

    return max(0.02, min(0.45, chance))


def beat_defender_chance(attacker: Dict, defender: Dict) -> float:
    """Шанс обыграть защитника 1-на-1 (дриблинг)."""
    spd = attacker.get("stats", {}).get("скорость", 70)
    dfn = (defender.get("stats", {}).get("сила", 70) + defender.get("stats", {}).get("скорость", 70)) / 2
    chance = 0.45 + (spd - dfn) * 0.004
    chance += (RARITY_WEIGHT.get(attacker.get("rarity", "бронза"), 1)
               - RARITY_WEIGHT.get(defender.get("rarity", "бронза"), 1)) * 0.05
    return max(0.05, min(0.90, chance))


def match_win_probability(rating_a: float, rating_b: float) -> float:
    """Вероятность победы команды A. Слабая команда сохраняет ~10-20% шанс."""
    if rating_a <= 0 and rating_b <= 0:
        return 0.5
    diff = rating_a - rating_b
    # логистическая кривая: разница 15 очков ≈ 0.70
    p = 1 / (1 + 10 ** (-diff / 30))
    # «пол» для андердога: не ниже 0.10 (1:10), не выше 0.90
    return max(0.10, min(0.90, p))


def expected_goals(prob: float, base: float = 3.0) -> float:
    """Ожидаемое число голов команды с учётом вероятности победы."""
    return base * (0.5 + prob)


def pick_role(player: Dict) -> str:
    """Определяет роль игрока по его лучшей характеристике."""
    stats = player.get("stats", {})
    if not stats:
        return "талант-центр"
    pos = player.get("position", "нападающий")
    if pos == "вратарь":
        return "вратарь"
    if pos == "защитник":
        return "защитник"
    best = max(stats, key=lambda k: stats[k])
    return {
        "бросок": "снайпер",
        "пас": "плеймейкер",
        "сила": "энфорсер",
        "скорость": "снайпер",
        "выносливость": "талант-центр",
    }.get(best, "талант-центр")

# ---------------------------------------------------------------- Пуассон
def _poisson_pmf(lam: float, kmax: int = 16):
    from math import exp, factorial
    return [exp(-lam) * lam ** k / factorial(k) for k in range(kmax)]


def poisson_win_prob(lam_a: float, lam_b: float, p_tie: float = 0.5) -> float:
    """Вероятность победы A при пуассоновских голах.
    Ничьи в основное время разрешаются с вероятностью p_tie (овертайм/буллиты)."""
    pa, pb = _poisson_pmf(lam_a), _poisson_pmf(lam_b)
    p = 0.0
    for i, x in enumerate(pa):
        for j, y in enumerate(pb):
            if i > j:
                p += x * y
            elif i == j:
                p += x * y * p_tie
    return p


def goal_ratio_for_prob(p: float) -> float:
    """Находит отношение ожидаемых голов r = λa/λb, дающее вероятность победы p."""
    p = max(0.05, min(0.95, p))
    lo, hi = 0.001, 50.0
    for _ in range(50):
        mid = (lo * hi) ** 0.5
        if poisson_win_prob(mid, 1.0, p_tie=p) < p:
            lo = mid
        else:
            hi = mid
    return (lo * hi) ** 0.5
