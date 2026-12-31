"""Движок матча: 3 периода по 20 минут, цепи атак по минутам, овертайм, буллиты."""

import random

PERIODS = 3
MINUTES_PER_PERIOD = 20
MINUTES_TOTAL = PERIODS * MINUTES_PER_PERIOD
EPISODE_LENGTH = 5
EPISODES_TOTAL = MINUTES_TOTAL // EPISODE_LENGTH

OVERTIME_MINUTES = 5
SHOOTOUT_ROUNDS = 4
PENALTY_MINUTES = 2
CHANGE_CHANCE = 0.08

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
    """Генерирует матч по минутам цепочками атак."""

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

        self.penalty = None
        self.chain = {"stage": "start"}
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
            line = line[:2]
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
        pool = self._forwards_on_ice(team_name) or self._roster[team_name]["all"]
        return random.choice(pool)

    def _random_defender(self, team_name: str) -> dict:
        pool = self._defense_on_ice(team_name) or self._roster[team_name]["all"]
        return random.choice(pool)

    def _other_forward(self, team_name: str, avoid: dict) -> dict:
        pool = [p for p in self._forwards_on_ice(team_name) if p is not avoid]
        if not pool:
            pool = [p for p in self._roster[team_name]["all"] if p is not avoid] or self._roster[team_name]["all"]
        return random.choice(pool)

    # ------------------------------------------------------------------ атака
    def _attacking_team(self, prefer: str | None = None) -> tuple[str, str]:
        home_name, away_name = self.home["name"], self.away["name"]
        if prefer in (home_name, away_name):
            return (prefer, away_name) if prefer == home_name else (prefer, home_name)
        ph = _team_power(self.home)
        pa = _team_power(self.away)
        p_home = ph / (ph + pa) if (ph + pa) else 0.5
        if self.penalty:
            if self.penalty["team"] == home_name:
                p_home *= 0.6
            else:
                p_home = min(1.0, p_home * 1.4)
        if random.random() < p_home:
            return home_name, away_name
        return away_name, home_name

    def _score_line(self) -> str:
        h, a = self.home["name"], self.away["name"]
        return f"{self.score[h]} : {self.score[a]}"

    def _goal_text(self, team_name: str, scorer: dict, goalie: dict | None = None) -> str:
        self.score[team_name] += 1
        self.shots[team_name] += 1
        extra = f" Вратарь {_full_name(goalie)} был бессилен." if goalie else ""
        return (f"🎯 <b>ГОЛ!</b> {_full_name(scorer)} забивает!{extra} "
                f"Счёт {self.home['name']} {self._score_line()} {self.away['name']}")

    # ------------------------------------------------------------------ штраф
    def _penalty_step(self) -> str | None:
        if not self.penalty:
            return None
        self.penalty["minutes"] -= 1
        if self.penalty["minutes"] <= 0:
            p = self.penalty
            self.penalty = None
            return (f"✅ {p['player']} выходит со скамейки штрафников — "
                    f"{p['team']} снова в полном составе.")
        return None

    # ------------------------------------------------------------------ минута
    def _new_attack(self, prefer: str | None = None) -> str:
        team, opp = self._attacking_team(prefer)
        flank = random.choice(FLANGS)
        puck = self._random_forward(team)
        self.chain = {"stage": "pass", "team": team, "opp": opp,
                      "puck": puck, "flank": flank}
        return f"⚡ {team} начинает атаку через {flank}; шайба у {_full_name(puck)}."

    def _turnover(self, opp: str, victim: dict) -> str:
        d = self._random_defender(opp)
        self.chain = {"stage": "start", "prefer": opp}
        return f"🧤 {_full_name(d)} отобрал шайбу у {_full_name(victim)}."

    def _step(self, three_on_three: bool = False) -> str:
        ended = self._penalty_step()
        if ended:
            return ended

        stage = self.chain.get("stage", "start")

        if stage == "start":
            if not self.penalty and random.random() < 0.05:
                team, opp = self._attacking_team(self.chain.get("prefer"))
                violator = (self._random_forward(team) if random.random() < 0.6
                            else self._random_defender(team))
                self.penalty = {"team": team, "player": _full_name(violator),
                                "minutes": PENALTY_MINUTES + 1}
                self.chain = {"stage": "start", "prefer": opp}
                return (f"⚠️ <b>УДАЛЕНИЕ!</b> {_full_name(violator)} ({team}) — "
                        f"{PENALTY_MINUTES} минуты штрафа, игрок уходит на скамейку.\n"
                        f"{team} играет в меньшинстве!")
            return self._new_attack(self.chain.get("prefer"))

        team, opp = self.chain["team"], self.chain["opp"]
        puck = self.chain["puck"]

        if stage == "pass":
            mate = self._other_forward(team, puck)
            if random.random() < 0.10:
                return self._turnover(opp, puck)
            self.chain.update({"stage": "duel", "puck": mate})
            return (f"⚽ {_full_name(puck)} переводит шайбу на фланг "
                    f"{_full_name(mate)}, тот принимает и идёт в обводку.")

        if stage == "duel":
            d = self._random_defender(opp)
            if random.random() < 0.62:
                self.chain["stage"] = "goalie"
                return (f"💥 {_full_name(puck)} обыгрывает {_full_name(d)} и выходит "
                        f"один на один с вратарём!")
            return self._turnover(opp, puck)

        if stage == "goalie":
            g = self._goalie(opp)
            self.chain["stage"] = "shot"
            return f"🧤 Вратарь {_full_name(g)} выбегает навстречу {_full_name(puck)}!"

        # stage == "shot"
        g = self._goalie(opp)
        self.shots[team] += 1
        self.chain = {"stage": "start", "prefer": opp}
        chance = 0.55 if three_on_three else 0.40
        if random.random() < chance:
            return self._goal_text(team, puck, g)
        return (f"🎯 {_full_name(puck)} наносит сильный удар — вратарь "
                f"{_full_name(g)} спасает ворота {opp}!")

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
            self.chain = {"stage": "start"}
            for _ in range(MINUTES_PER_PERIOD):
                minute += 1
                if (minute - 1) % EPISODE_LENGTH == 0:
                    self._events.append({
                        "type": "episode",
                        "index": (minute - 1) // EPISODE_LENGTH + 1,
                        "total": EPISODES_TOTAL,
                        "minute": minute,
                    })
                if random.random() < CHANGE_CHANCE:
                    change = self._change_text()
                    if change:
                        self._events.append({"type": "change", "text": change})
                self._events.append({
                    "type": "minute",
                    "minute": minute,
                    "period": period,
                    "text": f"<b>{minute}'</b> {self._step()}",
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
            self.chain = {"stage": "start"}
            for _ in range(OVERTIME_MINUTES):
                minute += 1
                self._events.append({
                    "type": "minute",
                    "minute": minute,
                    "period": PERIODS + 1,
                    "text": f"<b>{minute}'</b> {self._step(three_on_three=True)}",
                })
                if self.score[self.home["name"]] != self.score[self.away["name"]]:
                    break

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
            "text": f"🥊 <b>БУЛЛИТЫ!</b>\n\nПо {SHOOTOUT_ROUNDS} броска каждой команде.",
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