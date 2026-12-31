"""Движок матча: генерирует ленту событий по эпизодам.

Матч разбит на 3 периода. В каждом периоде — 8 эпизодов, распределённых
по виртуальным минутам (1, 3, 5, 8, 11, 14, 17, 19). Реальное время
периода и перерывов задаётся в config.py.

Движок ничего не знает о Telegram: он просто отдаёт события через генератор
`run()`, а bot.py их отправляет и выдерживает паузы.
"""

import random
from typing import Dict, Iterator, List, Optional

import duel_math
from config import VIRTUAL_MINUTES

PERIOD_COUNT = 3


class MatchEngine:
    def __init__(self, team_a: Dict, team_b: Dict, rng: Optional[random.Random] = None):
        self.rng = rng or random.Random()
        self.team_a = team_a
        self.team_b = team_b
        self.name_a = team_a.get("name", "Команда A")
        self.name_b = team_b.get("name", "Команда B")

        self.rating_a = duel_math.team_rating(team_a)
        self.rating_b = duel_math.team_rating(team_b)
        self.p_win_a = duel_math.match_win_probability(self.rating_a, self.rating_b)

        self.lineup_a = self._lineup(team_a)
        self.lineup_b = self._lineup(team_b)

        # Калибровка: подгоняем ожидаемые голы так, чтобы вероятность победы
        # совпадала с match_win_probability (слабая команда сохраняет шанс ~1:10).
        self.scale_a, self.scale_b = self._calibrate()

        self.score_a = 0
        self.score_b = 0
        self.shootout_a = 0
        self.shootout_b = 0
        self.period = 0
        self.minute = 0
        self.in_overtime = False
        self.in_shootout = False
        self.finished = False
        self.winner: Optional[str] = None

        self.goals: List[Dict] = []      # кто забил
        self.penalties: List[Dict] = []

    # ------------------------------------------------------------ состав
    def _lineup(self, team: Dict) -> Dict:
        players = team.get("players", [])
        main = [p for p in players if p.get("is_main")] or players
        gk = [p for p in main if p.get("position") == "вратарь"]
        df = [p for p in main if "защитник" in p.get("position", "")]
        fw = [p for p in main if "нападающий" in p.get("position", "")]
        # если основа неполная — добираем из остальных
        rest = [p for p in players if p not in main]
        def fill(lst, pool, n):
            while len(lst) < n and pool:
                lst.append(pool.pop(0))
            return lst
        gk = fill(gk, rest[:], 1)
        df = fill(df, rest[:], 2)
        fw = fill(fw, rest[:], 3)
        return {"gk": gk[0] if gk else None, "df": df, "fw": fw}

    def _calibrate(self):
        """Подбирает множители к шансу гола для каждой команды."""
        def avg_chance(side):
            line = self._line(side)
            gk = self._line("b" if side == "a" else "a")["gk"]
            gk = gk if gk else {"stats": {}}
            fw = line["fw"] or line["df"] or [{"stats": {}}]
            vals = [duel_math.goal_chance(f, gk) for f in fw]
            return sum(vals) / len(vals) if vals else 0.1

        def avg_duel(side):
            # как часто форварды стороны обыгрывают защитников соперника
            mine = self._line(side)["fw"] or [{"stats": {}}]
            theirs = self._line("b" if side == "a" else "a")["df"] or [{"stats": {}}]
            vals = [duel_math.beat_defender_chance(a, d) for a in mine for d in theirs]
            return sum(vals) / len(vals) if vals else 0.5

        ca, cb = avg_chance("a"), avg_chance("b")
        da, db = avg_duel("a"), avg_duel("b")
        p = self.p_win_a
        w_a, w_b = max(p, 0.05), max(1 - p, 0.05)
        r = duel_math.goal_ratio_for_prob(p)
        # больше побед в дуэлях -> больше бросков, это тоже учитываем
        x = r * (w_b * cb * db) / (w_a * ca * da)
        s_a = x ** 0.5
        s_b = 1 / s_a
        return s_a, s_b

    def _scaled_chance(self, side: str, attacker, goalie, defenders) -> float:
        base = duel_math.goal_chance(attacker, goalie, defenders)
        scale = self.scale_a if side == "a" else self.scale_b
        return max(0.01, min(0.75, base * scale))

    # ------------------------------------------------------------ утилиты
    def _attack_weight(self, side: str) -> float:
        return self.p_win_a if side == "a" else 1 - self.p_win_a

    def _team_name(self, side: str) -> str:
        return self.name_a if side == "a" else self.name_b

    def _line(self, side: str) -> Dict:
        return self.lineup_a if side == "a" else self.lineup_b

    def _skater(self, side: str, position: Optional[str] = None) -> Dict:
        ln = self._line(side)
        pool = ln["fw"] if position in (None, "нападающий") else ln["df"]
        if not pool:
            pool = ln["fw"] + ln["df"]
        return self.rng.choice(pool) if pool else {"name": "Игрок", "surname": "", "stats": {}}

    def _defenders(self, side: str) -> List[Dict]:
        return self._line(side)["df"]

    def _goalie(self, side: str) -> Dict:
        gk = self._line(side)["gk"]
        return gk if gk else {"name": "Вратарь", "surname": "", "stats": {}}

    @staticmethod
    def _pname(p: Dict) -> str:
        return f"{p.get('name', '')} {p.get('surname', '')}".strip()

    def _score_str(self) -> str:
        return f"{self.name_a} {self.score_a} - {self.score_b} {self.name_b}"

    # ------------------------------------------------------------ события
    def _event(self, text: str) -> Dict:
        return {
            "type": "event",
            "period": self.period,
            "minute": self.minute,
            "text": text,
            "score_a": self.score_a,
            "score_b": self.score_b,
        }

    def _generate_episode(self, minute: int) -> List[str]:
        """Возвращает строки одного эпизода (виртуальная минута)."""
        lines: List[str] = []
        side = "a" if self.rng.random() < self._attack_weight("a") else "b"
        other = "b" if side == "a" else "a"
        team = self._team_name(side)

        attacker = self._skater(side)
        defender = self._skater(other, "защитник")
        goalie = self._goalie(other)

        lines.append(f"{minute}' {team} начинает атаку; шайба у {self._pname(attacker)}")

        # 1-2 дополнительных действия в эпизоде
        for _ in range(self.rng.randint(2, 3)):
            action = self.rng.choices(
                ["pass", "duel", "shot", "hit", "penalty"],
                weights=[24, 20, 38, 10, 8],
            )[0]

            if action == "pass":
                partner = self._skater(side)
                if partner is attacker:
                    partner = self._skater(side)
                lines.append(f"{minute}' {self._pname(attacker)} отдаёт пас на {self._pname(partner)}")
                attacker = partner

            elif action == "duel":
                lines.append(f"{minute}' ⚔️ Дуэль между {self._pname(attacker)} и {self._pname(defender)}")
                if self.rng.random() < duel_math.beat_defender_chance(attacker, defender):
                    lines.append(f"{minute}' {self._pname(attacker)} обыгрывает защитника!")
                else:
                    lines.append(f"{minute}' {self._pname(defender)} отбирает шайбу")
                    side, other = other, side
                    attacker = self._skater(side)
                    defender = self._skater(other, "защитник")
                    goalie = self._goalie(other)
                    lines.append(f"{minute}' {self._team_name(side)} начинает контратаку")

            elif action == "hit":
                hitter = self._skater(side, "защитник")
                lines.append(f"{minute}' 💥 Силовой приём от {self._pname(hitter)}")

            elif action == "penalty":
                p = self._skater(side)
                minutes = self.rng.choices([2, 4, 5, 10], weights=[70, 15, 12, 3])[0]
                self.penalties.append({"player": p, "minutes": minutes, "side": side})
                lines.append(f"{minute}' ⛔ {self._pname(p)} ({team}) — {minutes} минут штрафа")
                break

            elif action == "shot":
                chance = self._scaled_chance(side, attacker, goalie, self._defenders(other))
                if self.rng.random() < chance:
                    self._add_goal(side, attacker)
                    lines.append(
                        f"{minute}' 🥅 ГОЛ! {self._pname(attacker)} забивает! ({team}) "
                        f"Счёт: {self.score_a} - {self.score_b}"
                    )
                else:
                    lines.append(
                        f"{minute}' 🎯 Бросок {self._pname(attacker)} — {self._pname(goalie)} отбивает!"
                    )
        return lines

    def _add_goal(self, side: str, player: Dict):
        if side == "a":
            self.score_a += 1
        else:
            self.score_b += 1
        self.goals.append({"side": side, "player": player, "minute": self.minute,
                           "period": self.period})

    # ------------------------------------------------------------ генератор
    def run(self) -> Iterator[Dict]:
        # --- старт матча ---
        yield {
            "type": "match_start",
            "period": 0,
            "minute": 0,
            "text": (f"🏒 <b>МАТЧ НАЧАЛСЯ!</b>\n\n"
                     f"{self.name_a} 🆚 {self.name_b}\n"
                     f"📊 Рейтинг: {self.rating_a} — {self.rating_b}\n"
                     f"📍 Начальное вбрасывание на центральной точке"),
            "score_a": 0, "score_b": 0,
        }

        for period in range(1, PERIOD_COUNT + 1):
            self.period = period
            yield {
                "type": "period_start", "period": period, "minute": 0,
                "text": f"🔴 <b>НАЧАЛО {period}-ГО ПЕРИОДА</b>\n\nВбрасывание в центре.",
                "score_a": self.score_a, "score_b": self.score_b,
            }

            for i, minute in enumerate(VIRTUAL_MINUTES, start=1):
                self.minute = minute
                lines = self._generate_episode(minute)
                yield {
                    "type": "episode",
                    "period": period,
                    "minute": minute,
                    "index": i,
                    "total": len(VIRTUAL_MINUTES),
                    "lines": lines,
                    "text": "\n".join(lines),
                    "score_a": self.score_a,
                    "score_b": self.score_b,
                }

            yield {
                "type": "period_end", "period": period, "minute": 20,
                "text": (f"🔴🔴 <b>КОНЕЦ {period}-ГО ПЕРИОДА!</b>\n\n"
                         f"📊 Общий счёт: {self._score_str()}"),
                "score_a": self.score_a, "score_b": self.score_b,
            }

            if period < PERIOD_COUNT:
                yield {
                    "type": "break", "period": period, "minute": 20,
                    "text": ("⏸️ <b>ПЕРЕРЫВ 15 МИНУТ</b>\n\n"
                             "Матч продолжится автоматически."),
                    "score_a": self.score_a, "score_b": self.score_b,
                }

        # --- овертайм ---
        if self.score_a == self.score_b:
            self.in_overtime = True
            self.period = 4
            yield {
                "type": "overtime_start", "period": 4, "minute": 0,
                "text": ("⚡ <b>ОВЕРТАЙМ 3 НА 3!</b>\n\n"
                         "Играем 5 минут до первого гола."),
                "score_a": self.score_a, "score_b": self.score_b,
            }
            yield from self._run_overtime()
            self.in_overtime = False

        # --- буллиты ---
        if self.score_a == self.score_b:
            yield from self._run_shootout()

        # --- финал ---
        self.finished = True
        if self.score_a > self.score_b or self.shootout_a > self.shootout_b:
            self.winner = self.name_a
        else:
            self.winner = self.name_b
        yield {
            "type": "final", "period": self.period, "minute": 0,
            "text": (f"🏁 <b>МАТЧ ОКОНЧЕН!</b>\n\n"
                     f"📊 Финальный счёт: {self._score_str()}\n"
                     f"🏆 Победитель: <b>{self.winner}</b>"),
            "score_a": self.score_a, "score_b": self.score_b,
        }

    def _run_overtime(self) -> Iterator[Dict]:
        for minute in range(1, 6):
            self.minute = minute
            side = "a" if self.rng.random() < self._attack_weight("a") else "b"
            other = "b" if side == "a" else "a"
            attacker = self._skater(side)
            goalie = self._goalie(other)
            lines = [f"{minute}' {self._team_name(side)} атакует; шайба у {self._pname(attacker)}"]
            if self.rng.random() < self._scaled_chance(side, attacker, goalie, None) * 1.6:
                self._add_goal(side, attacker)
                lines.append(f"{minute}' 🥅 <b>ЗОЛОТОЙ ГОЛ!</b> {self._pname(attacker)} забивает!")
                yield {"type": "episode", "period": 4, "minute": minute, "index": minute,
                       "total": 5, "lines": lines, "text": "\n".join(lines),
                       "score_a": self.score_a, "score_b": self.score_b}
                return
            lines.append(f"{minute}' 🎯 Бросок — вратарь спасает")
            yield {"type": "episode", "period": 4, "minute": minute, "index": minute,
                   "total": 5, "lines": lines, "text": "\n".join(lines),
                   "score_a": self.score_a, "score_b": self.score_b}

    def _run_shootout(self) -> Iterator[Dict]:
        self.in_shootout = True
        yield {"type": "shootout_start", "period": 4, "minute": 0,
               "text": "⚡ <b>СЕРИЯ БУЛЛИТОВ!</b>", "score_a": self.score_a, "score_b": self.score_b}
        for i in range(1, 4):
            for side in ("a", "b"):
                attacker = self._skater(side)
                goalie = self._goalie("b" if side == "a" else "a")
                # шанс буллита зависит от силы команды
                base = 0.30 + (self.p_win_a - 0.5) * 0.30
                success = self.rng.random() < (base if side == "a" else 0.60 - base)
                if success:
                    if side == "a":
                        self.shootout_a += 1
                    else:
                        self.shootout_b += 1
                    text = f"🎯 Буллит {i}: {self._pname(attacker)} ({self._team_name(side)}) — ГОЛ!"
                else:
                    text = f"❌ Буллит {i}: {self._pname(attacker)} ({self._team_name(side)}) — мимо"
                yield {"type": "episode", "period": 4, "minute": 0, "index": i, "total": 3,
                       "lines": [text], "text": text,
                       "score_a": self.score_a, "score_b": self.score_b}
        yield {"type": "episode", "period": 4, "minute": 0, "index": 3, "total": 3,
               "lines": [f"🏆 Буллиты: {self.shootout_a} - {self.shootout_b}"],
               "text": f"🏆 <b>Буллиты: {self.shootout_a} - {self.shootout_b}</b>",
               "score_a": self.score_a, "score_b": self.score_b}
        self.in_shootout = False

    # ------------------------------------------------------------ итоги
    def summary(self) -> str:
        text = f"🏒 <b>ИТОГИ МАТЧА</b>\n\n"
        text += f"⚔️ {self.name_a} vs {self.name_b}\n"
        text += f"📊 <b>{self.score_a} - {self.score_b}</b>\n"
        if self.shootout_a or self.shootout_b:
            text += f"🎯 Буллиты: {self.shootout_a} - {self.shootout_b}\n"
        text += f"\n🏆 Победитель: <b>{self.winner}</b>\n"
        text += f"\n📈 Рейтинг команд:\n• {self.name_a}: {self.rating_a}\n• {self.name_b}: {self.rating_b}\n"
        if self.goals:
            text += "\n🥅 <b>Заброшенные шайбы:</b>\n"
            for g in self.goals:
                p = self._pname(g["player"])
                text += f"• {g['minute']}' {p} ({self._team_name(g['side'])})\n"
        return text
