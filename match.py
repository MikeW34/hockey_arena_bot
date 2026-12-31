"""Движок матча: периоды по 20 минут, овертайм 3 на 3, буллиты, удаления, смены звеньев."""

import random

PERIODS = 3
MINUTES_PER_PERIOD = 20
MINUTES_TOTAL = PERIODS * MINUTES_PER_PERIOD
EPISODE_LENGTH = 5
EPISODES_TOTAL = MINUTES_TOTAL // EPISODE_LENGTH

OVERTIME_MINUTES = 5
SHOOTOUT_ROUNDS = 4
PENALTY_MINUTES = 2
CHANGE_CHANCE = 0.10

FLANGS = ["правый фланг", "левый фланг", "центр"]


def _full_name(p: dict) -> str:
    return f"{p['name']} {p['surname']}"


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
    """Генерирует матч по минутам: у каждой минуты есть события и игроки."""

    def __init__(self, home: dict, away: dict):
        self.home = home
        self.away = away
        self.teams = {home["name"]: home, away["name"]: away}
        self.score = {home["name"]: 0, away["name"]: 0}
        self.shots = {home["name"]: 0, away["name"]: 0}
        self.overtime = False
        self.shootout = None
        self.winner = None

        self._roster = {name: self._build_roster(t) for name, t in self.teams.items()}
        self._line = {name: 0 for name in self.teams}
        self._pair = {name: 0 for name in self.teams}

        self.zone = "neutral"          # neutral | slot
        self.puck_team = home["name"]
        self.puck_player = None
        self.pending_goal = None       # {"team", "scorer", "assist"}
        self.penalty = None            # {"team", "player", "minutes"}

        self._events: list[dict] = []
        self._build()

    # ------------------------------------------------------------------ состав
    @staticmethod
    def _build_roster(team: dict) -> dict:
        players = list(team.get("players") or [])
        goalies = sorted([p for p in players if p["position"] == "вратарь"],
                         key=_player_rating, reverse=True)
        defense = sorted([p for p in players if p["position"] == "защитник"],
                         key=_player_rating, reverse=True)
        forwards = sorted([p for p in players if p["position"] == "нападающий"],
                          key=_player_rating, reverse=True)
        if not goalies:
            goalies = players[:1]
        return {
            "goalie": goalies[0] if goalies else None,
            "defense": defense or players,
            "forwards": forwards or players,
            "all": players,
        }

    def _forwards_on_ice(self, team_name: str) -> list[dict]:
        fw = self._roster[team_name]["forwards"]
        start = (self._line[team_name] * 3) % max(len(fw), 1)
        line = [fw[(start + i) % len(fw)] for i in range(min(3, len(fw)))]
        if self.penalty and self.penalty["team"] == team_name and len(line) > 2:
            line = line[:2]                       # играет в меньшинстве
        return line

    def _defense_on_ice(self, team_name: str) -> list[dict]:
        df = self._roster[team_name]["defense"]
        start = (self._pair[team_name] * 2) % max(len(df), 1)
        pair = [df[(start + i) % len(df)] for i in range(min(2, len(df)))]
        if self.penalty and self.penalty["team"] == team_name and len(pair) > 1:
            pair = pair[:1]
        return pair

    def _goalie(self, team_name: str) -> dict:
        return self._roster[team_name]["goalie"]

    def _random_forward(self, team_name: str) -> dict:
        return random.choice(self._forwards_on_ice(team_name) or self._roster[team_name]["all"])

    def _random_defender(self, team_name: str) -> dict:
        return random.choice(self._defense_on_ice(team_name) or self._roster[team_name]["all"])

    # ------------------------------------------------------------------ атака
    def _attacking_team(self) -> tuple[str, str]:
        ph = _team_power(self.home)
        pa = _team_power(self.away)
        p_home = ph / (ph + pa) if (ph + pa) else 0.5
        if self.penalty:
            if self.penalty["team"] == self.home["name"]:
                p_home *= 0.6
            else:
                p_home = min(1.0, p_home * 1.4)
        if random.random() < p_home:
            return self.home["name"], self.away["name"]
        return self.away["name"], self.home["name"]

    def _score_line(self) -> str:
        h, a = self.home["name"], self.away["name"]
        return f"{self.score[h]} : {self.score[a]}"

    def _goal_text(self, team_name: str, scorer: dict, assist: dict | None = None) -> str:
        self.score[team_name] += 1
        self.shots[team_name] += 1
        extra = f" (передача — {_full_name(assist)})" if assist else ""
        return (f"🎯 <b>ГОЛ!</b> {_full_name(scorer)} забивает{extra}! "
                f"Счёт {self.home['name']} {self._score_line()} {self.away['name']}")

    # ------------------------------------------------------------------ минута
    def _penalty_step(self) -> str | None:
        """Отсчёт штрафа. Возвращает текст, когда штраф отбыт."""
        if not self.penalty:
            return None
        self.penalty["minutes"] -= 1
        if self.penalty["minutes"] <= 0:
            p = self.penalty
            self.penalty = None
            return (f"✅ {p['player']} выходит со скамейки штрафников — "
                    f"{p['team']} снова в полном составе.")
        return None

    def _minute_text(self, minute: int, three_on_three: bool = False) -> str:
        if self.pending_goal:
            g = self.pending_goal
            self.pending_goal = None
            text = self._goal_text(g["team"], g["scorer"], g["assist"])
            self.zone = "neutral"
            self.puck_team = g["team"]
            return text

        ended = self._penalty_step()
        if ended:
            return ended

        team, opp = self._attacking_team()
        self.puck_team = team
        goal_line = 0.13 if three_on_three else 0.075

        if self.zone == "slot":
            return self._slot_action(minute, team, opp, goal_line)
        return self._neutral_action(minute, team, opp)

    def _slot_action(self, minute: int, team: str, opp: str, goal_line: float) -> str:
        attacker = self.puck_player or self._random_forward(team)
        if attacker not in (self._roster[team]["forwards"] + self._roster[team]["defense"]):
            attacker = self._random_forward(team)
        goalie = self._goalie(opp)
        roll = random.random()

        # прострел
        if roll < 0.45:
            mate = self._random_forward(team)
            if mate is attacker:
                pool = [p for p in self._forwards_on_ice(team) if p is not attacker]
                mate = random.choice(pool) if pool else self._random_forward(team)
            if random.random() < 0.55:
                self.pending_goal = {"team": team, "scorer": mate, "assist": attacker}
                self.zone = "slot"
                self.puck_player = mate
                return (f"🏒 {_full_name(attacker)} простреливает на "
                        f"{_full_name(mate)} — шайба проходит!")
            defender = self._random_defender(opp)
            self.zone = "neutral"
            self.puck_team = opp
            self.puck_player = defender
            return f"🧤 {_full_name(defender)} перехватил прострел {_full_name(attacker)}."

        # бросок
        if roll < 0.78:
            self.shots[team] += 1
            if random.random() < goal_line + 0.05:
                text = self._goal_text(team, attacker)
                self.zone = "neutral"
                return text
            self.zone = "neutral"
            return (f"🎯 {_full_name(attacker)} бьёт в касание — вратарь "
                    f"{_full_name(goalie)} спасает ворота {opp}!")

        # пас партнёру или перехват
        mate = self._random_forward(team)
        if mate is attacker:
            mate = random.choice([p for p in self._forwards_on_ice(team)
                                  if p is not attacker] or [self._random_forward(team)])
        if random.random() < 0.5:
            self.zone = "slot"
            self.puck_player = mate
            return f"🔄 {_full_name(attacker)} отдаёт пас на {_full_name(mate)} в штрафную."
        defender = self._random_defender(opp)
        self.zone = "neutral"
        self.puck_team = opp
        self.puck_player = defender
        return f"🧤 {_full_name(defender)} перехватил передачу {_full_name(attacker)}."

    def _neutral_action(self, minute: int, team: str, opp: str) -> str:
        attacker = self._random_forward(team)
        mate = self._random_forward(team)
        if mate is attacker:
            pool = [p for p in self._forwards_on_ice(team) if p is not attacker]
            mate = random.choice(pool) if pool else self._random_forward(team)
        defender = self._random_defender(opp)
        goalie = self._goalie(opp)
        flank = random.choice(FLANGS)
        roll = random.random()

        # удаление
        if roll < 0.07 and not self.penalty:
            violator = self._random_forward(team) if random.random() < 0.6 else self._random_defender(team)
            self.penalty = {"team": team, "player": _full_name(violator),
                            "minutes": PENALTY_MINUTES + 1}
            self.zone = "neutral"
            self.puck_team = opp
            return (f"⚠️ <b>УДАЛЕНИЕ!</b> {_full_name(violator)} ({team}) — "
                    f"{PENALTY_MINUTES} минуты штрафа, игрок уходит на скамейку.\n"
                    f"{team} играет в меньшинстве!")

        # начало атаки
        if roll < 0.35:
            if random.random() < 0.5:
                self.zone = "slot"
                self.puck_player = mate
                return (f"⚡ {team} начинает атаку через {flank}; "
                        f"{_full_name(attacker)} ищет передачу на {_full_name(mate)}.")
            self.zone = "slot"
            self.puck_player = attacker
            return (f"⚡ {_full_name(attacker)} идёт в обводку через {flank} "
                    f"и входит в штрафную {opp}!")

        # перехват
        if roll < 0.50:
            self.zone = "neutral"
            self.puck_team = opp
            self.puck_player = defender
            return f"🧤 {_full_name(defender)} перехватил передачу {_full_name(attacker)}."

        # борьба за шайбу
        if roll < 0.63:
            self.zone = "slot"
            self.puck_player = attacker
            return (f"⚪ {_full_name(attacker)} выиграл борьбу у {_full_name(defender)} "
                    f"и получил шайбу в штрафной!")

        # силовой приём
        if roll < 0.74:
            return f"💥 {_full_name(defender)} встречает {_full_name(attacker)} силовым приёмом."

        # бросок с дистанции
        if roll < 0.84:
            self.shots[team] += 1
            return (f"🎯 Дальний бросок {_full_name(attacker)} — вратарь "
                    f"{_full_name(goalie)} спасает ворота {opp}!")

        # вбрасывание
        if roll < 0.94:
            return f"⏱ {_full_name(attacker)} выигрывает вбрасывание у {_full_name(mate)}."

        # вратарь накрывает шайбу
        return (f"🧤 Вратарь {_full_name(goalie)} накрывает шайбу после броска "
                f"{_full_name(attacker)}.")

    # ------------------------------------------------------------------ сборка
    def _lineup_text(self) -> str:
        lines = ["👥 <b>СОСТАВЫ НА МАТЧ</b>", ""]
        for team in (self.home, self.away):
            name = team["name"]
            r = self._roster[name]
            fw = self._forwards_on_ice(name)
            df = self._defense_on_ice(name)
            gk = r["goalie"]
            lines.append(f"{team['emoji']} <b>{name}</b> (рейтинг {round(_team_power(team))})")
            if gk:
                lines.append(f"🥅 Вратарь: #{gk['number']} {_full_name(gk)}")
            lines.append("🛡️ Защита: " + ", ".join(f"#{p['number']} {_full_name(p)}" for p in df))
            lines.append("⚡ Звено: " + ", ".join(f"#{p['number']} {_full_name(p)}" for p in fw))
            lines.append("")
        return "\n".join(lines).strip()

    def _change_text(self) -> str | None:
        team = random.choice([self.home, self.away])
        name = team["name"]
        r = self._roster[name]
        if len(r["forwards"]) <= 3:
            return None
        self._line[name] = (self._line[name] + 1) % max(1, (len(r["forwards"]) // 3))
        self._pair[name] = (self._pair[name] + 1) % max(1, (len(r["defense"]) // 2))
        fw = self._forwards_on_ice(name)
        df = self._defense_on_ice(name)
        return (f"🔄 <b>Смена звеньев {name}:</b> на лёд выходят "
                + ", ".join(f"#{p['number']} {_full_name(p)}" for p in fw + df))

    def _build(self):
        self._events.append({
            "type": "start",
            "text": (f"🏒 <b>МАТЧ НАЧАЛСЯ!</b>\n\n"
                     f"{self.home['emoji']} <b>{self.home['name']}</b>\n"
                     f"{self.away['emoji']} <b>{self.away['name']}</b>\n\n"
                     f"⏱ 3 периода по 20 минут · эпизод каждые {EPISODE_LENGTH} минут"),
        })
        self._events.append({"type": "lineup", "text": self._lineup_text()})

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
                if random.random() < CHANGE_CHANCE and not self.pending_goal:
                    change = self._change_text()
                    if change:
                        self._events.append({"type": "change", "text": change})
                self._events.append({
                    "type": "minute",
                    "minute": minute,
                    "period": period,
                    "text": f"<b>{minute}'</b> {self._minute_text(minute)}",
                })

            if period < PERIODS:
                self._events.append({"type": "break", "text": "⏸️ ПЕРЕРЫВ"})

        # --- овертайм: 5 минут, 3 на 3, до первого гола
        if self.score[self.home["name"]] == self.score[self.away["name"]]:
            self.overtime = True
            self._events.append({
                "type": "period",
                "text": "🔥 <b>ОВЕРТАЙМ!</b>\n\n5 минут, 3 на 3 — до первого гола.",
            })
            for _ in range(OVERTIME_MINUTES):
                minute += 1
                self._events.append({
                    "type": "minute",
                    "minute": minute,
                    "period": PERIODS + 1,
                    "text": f"<b>{minute}'</b> {self._minute_text(minute, three_on_three=True)}",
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
            for team_name, opp_name in ((home_name, away_name), (away_name, home_name)):
                shooter = self._random_forward(team_name)
                goalie = self._goalie(opp_name)
                chance = 0.30 + (_player_rating(shooter) - _player_rating(goalie)) / 200
                chance = max(0.15, min(0.65, chance))
                if random.random() < chance:
                    goals[team_name] += 1
                    line = (f"🎯 Буллит {round_no}: {_full_name(shooter)} ({team_name}) — "
                            f"<b>ГОЛ!</b>")
                else:
                    line = (f"🧤 Буллит {round_no}: {_full_name(shooter)} ({team_name}) — "
                            f"вратарь {_full_name(goalie)} спасает!")

                self._events.append({
                    "type": "shootout",
                    "text": (f"{line}\nСчёт буллитов: {home_name} {goals[home_name]} : "
                             f"{goals[away_name]} {away_name}"),
                })

            if round_no >= SHOOTOUT_ROUNDS and goals[home_name] != goals[away_name]:
                decided = True

        winner = home_name if goals[home_name] > goals[away_name] else away_name
        self.shootout = {"home": goals[home_name], "away": goals[away_name], "winner": winner}
        self._events.append({
            "type": "shootout",
            "text": (f"🏆 <b>ПОБЕДА ПО БУЛЛИТАМ!</b>\n"
                     f"{winner} выигрывает серию {goals[home_name]} : {goals[away_name]}"),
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