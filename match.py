"""Движок матча: 3 периода по 20 минут, овертайм 3 на 3, буллиты."""

import random

PERIODS = 3
MINUTES_PER_PERIOD = 20
MINUTES_TOTAL = PERIODS * MINUTES_PER_PERIOD
EPISODE_LENGTH = 5
EPISODES_TOTAL = MINUTES_TOTAL // EPISODE_LENGTH

OVERTIME_MINUTES = 5
SHOOTOUT_ROUNDS = 4

FLANGS = ["правый фланг", "левый фланг", "центр"]


def _full_name(p: dict) -> str:
    return f"{p['name']} {p['surname']}"


def _pick(team: dict, position: str | None = None) -> dict:
    pool = [p for p in team["players"] if position is None or p["position"] == position]
    if not pool:
        pool = team["players"]
    return random.choice(pool)


def _player_rating(p: dict) -> float:
    s = p.get("stats") or {}
    keys = ("бросок", "пас", "скорость", "сила", "выносливость")
    vals = [float(s.get(k, 50)) for k in keys]
    return sum(vals) / len(vals)


def _team_power(team: dict) -> float:
    players = team.get("players") or []
    if not players:
        return 50.0
    return sum(_player_rating(p) for p in players) / len(players)


class MatchEngine:
    """Генерирует матч по минутам и хранит счёт."""

    def __init__(self, home: dict, away: dict):
        self.home = home
        self.away = away
        self.score = {home["name"]: 0, away["name"]: 0}
        self.shots = {home["name"]: 0, away["name"]: 0}
        self.overtime = False
        self.shootout = None          # {"home": голы, "away": голы, "winner": имя}
        self.winner = None
        self._events: list[dict] = []
        self._build()

    # ------------------------------------------------------------------ события
    def _attacking_team(self) -> tuple[dict, dict]:
        ph, pa = _team_power(self.home), _team_power(self.away)
        p_home = ph / (ph + pa) if (ph + pa) else 0.5
        if random.random() < p_home:
            return self.home, self.away
        return self.away, self.home

    def _commentary(self, minute: int, team: dict, opp: dict,
                    three_on_three: bool = False) -> str:
        """Одна минута игры — одна строка комментария."""
        roll = random.random()
        attacker = _pick(team, "нападающий")
        defender = _pick(team, "защитник")
        opp_def = _pick(opp, "защитник")
        opp_gk = _pick(opp, "вратарь")
        gk = _pick(team, "вратарь")
        flank = random.choice(FLANGS)
        goal_line = 0.13 if three_on_three else 0.075

        if roll < goal_line:
            self.score[team["name"]] += 1
            self.shots[team["name"]] += 1
            return (f"🎯 <b>ГОЛ!</b> {_full_name(attacker)} забивает! "
                    f"Счёт {self.home['name']} {self.score[self.home['name']]} : "
                    f"{self.score[self.away['name']]} {self.away['name']}")
        if roll < goal_line + 0.12:
            self.shots[team["name"]] += 1
            return (f"🥅 Бросок {_full_name(attacker)} — вратарь "
                    f"{_full_name(opp_gk)} спасает!")
        if roll < goal_line + 0.22:
            return (f"✅ Прострел прошёл — {_full_name(attacker)} борется с "
                    f"{_full_name(opp_def)}!")
        if roll < goal_line + 0.32:
            return "🚫 Пас перехвачен защитой на подступах к штрафной!"
        if roll < goal_line + 0.42:
            return (f"⚪ {_full_name(attacker)} выиграл борьбу у "
                    f"{_full_name(opp_def)} и получил шайбу в штрафной!")
        if roll < goal_line + 0.58:
            return (f"⚡ {team['name']} начинает атаку через {flank}, "
                    f"шайба у {_full_name(attacker)}.")
        if roll < goal_line + 0.68:
            return (f"💥 Силовой приём: {_full_name(defender)} против "
                    f"{_full_name(attacker)}.")
        if roll < goal_line + 0.76:
            return (f"⚠️ Удаление: {_full_name(defender)} ({team['name']}) — "
                    f"2 минуты штрафа.")
        if roll < goal_line + 0.86:
            return f"⏱ {_full_name(attacker)} выигрывает вбрасывание."
        return (f"🧤 {_full_name(gk)} отбивает шайбу после броска "
                f"{_full_name(attacker)}.")

    def _build(self):
        self._events.append({
            "type": "start",
            "text": (f"🏒 <b>МАТЧ НАЧАЛСЯ!</b>\n\n"
                     f"{self.home['emoji']} <b>{self.home['name']}</b>\n"
                     f"{self.away['emoji']} <b>{self.away['name']}</b>\n\n"
                     f"⏱ 3 периода по 20 минут · эпизод каждые {EPISODE_LENGTH} минут"),
        })

        minute = 0
        for period in range(1, PERIODS + 1):
            self._events.append({
                "type": "period",
                "text": f"▶️ <b>Начался {period}-й период!</b>",
            })
            for _ in range(MINUTES_PER_PERIOD):
                minute += 1
                if (minute - 1) % EPISODE_LENGTH == 0:
                    self._events.append({
                        "type": "episode",
                        "index": (minute - 1) // EPISODE_LENGTH + 1,
                        "total": EPISODES_TOTAL,
                        "minute": minute,
                    })
                team, opp = self._attacking_team()
                self._events.append({
                    "type": "minute",
                    "minute": minute,
                    "period": period,
                    "text": f"<b>{minute}'</b> {self._commentary(minute, team, opp)}",
                })

            if period < PERIODS:
                self._events.append({"type": "break", "text": "⏸️ ПЕРЕРЫВ"})

        # --- овертайм: 5 минут, 3 на 3, до первого гола
        if self.score[self.home["name"]] == self.score[self.away["name"]]:
            self.overtime = True
            self._events.append({
                "type": "period",
                "text": (f"🔥 <b>ОВЕРТАЙМ!</b>\n\n"
                         f"5 минут, 3 на 3 — до первого гола."),
            })
            for _ in range(OVERTIME_MINUTES):
                minute += 1
                team, opp = self._attacking_team()
                text = self._commentary(minute, team, opp, three_on_three=True)
                self._events.append({
                    "type": "minute",
                    "minute": minute,
                    "period": PERIODS + 1,
                    "text": f"<b>{minute}'</b> {text}",
                })
                if self.score[self.home["name"]] != self.score[self.away["name"]]:
                    break

        # --- буллиты
        if self.score[self.home["name"]] == self.score[self.away["name"]]:
            self._shootout()

        self.winner = (self.shootout or {}).get("winner") or max(
            self.score, key=lambda n: self.score[n])

    # ------------------------------------------------------------------ буллиты
    def _shootout(self):
        home_name, away_name = self.home["name"], self.away["name"]
        goals = {home_name: 0, away_name: 0}
        self._events.append({
            "type": "period",
            "text": (f"🥊 <b>БУЛЛИТЫ!</b>\n\n"
                     f"По {SHOOTOUT_ROUNDS} броска каждой команде."),
        })

        round_no = 0
        decided = False
        while not decided:
            round_no += 1
            for team, opp in ((self.home, self.away), (self.away, self.home)):
                shooter = _pick(team, "нападающий")
                goalie = _pick(opp, "вратарь")
                chance = 0.30 + (_player_rating(shooter) - _player_rating(goalie)) / 200
                chance = max(0.15, min(0.65, chance))
                if random.random() < chance:
                    goals[team["name"]] += 1
                    line = (f"🎯 Буллит {round_no}: {_full_name(shooter)} "
                            f"({team['name']}) — <b>ГОЛ!</b>")
                else:
                    line = (f"🧤 Буллит {round_no}: {_full_name(shooter)} "
                            f"({team['name']}) — вратарь {_full_name(goalie)} спасает!")

                self._events.append({
                    "type": "shootout",
                    "text": (f"{line}\n"
                             f"Счёт буллитов: {home_name} {goals[home_name]} : "
                             f"{goals[away_name]} {away_name}"),
                })

            # решение — только после того, как обе команды сделали бросок
            if round_no >= SHOOTOUT_ROUNDS and goals[home_name] != goals[away_name]:
                decided = True

        winner = home_name if goals[home_name] > goals[away_name] else away_name
        self.shootout = {"home": goals[home_name], "away": goals[away_name],
                         "winner": winner}
        self._events.append({
            "type": "shootout",
            "text": (f"🏆 <b>ПОБЕДА ПО БУЛЛИТАМ!</b>\n"
                     f"{winner} выигрывает серию "
                     f"{goals[home_name]} : {goals[away_name]}"),
        })

    # ------------------------------------------------------------------ выдача
    def run(self):
        for ev in self._events:
            yield ev

    def summary(self) -> str:
        h, a = self.home["name"], self.away["name"]
        lines = [
            "🏁 <b>МАТЧ ЗАВЕРШЁН!</b>",
            "",
            f"{self.home['emoji']} <b>{h}</b> {self.score[h]} : {self.score[a]} "
            f"<b>{a}</b> {self.away['emoji']}",
        ]
        if self.shootout:
            lines.append(f"🥊 Буллиты: {self.shootout['home']} : {self.shootout['away']}")
        if self.overtime:
            lines.append("🔥 Овертайм: 5 минут, 3 на 3")
        lines += [
            "",
            f"📊 Броски: {self.shots[h]} — {self.shots[a]}",
            f"🏆 Победитель: <b>{self.winner}</b>",
        ]
        return "\n".join(lines)