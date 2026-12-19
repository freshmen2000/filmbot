"""КиноШоу: подсчёт очков (без Telegram — чтобы легко проверять).

Вариант «А»: каждый отвечает сам, команда получает 10 × (сумма очков участников / размер команды) — команды
разного размера на равных. Самая быстрая команда (или игрок), ответившая верно, получает +3.
"""
from dataclasses import dataclass, field

FAST_BONUS = 3
SCALE = 10
STAKES = (0, 25, 50)  # % очков, которые можно поставить в финале


def user_points(kind: str, right: bool, elapsed: float) -> int:
    """Очки одного ответа: «кадр по частям» — 3/2/1 в зависимости от того, на каком шаге ответил."""
    if not right:
        return 0
    if kind == "parts":
        return 3 if elapsed < 10 else 2 if elapsed < 20 else 1
    return 1


@dataclass
class Scoreboard:
    team_mode: bool
    teams: list[dict] = field(default_factory=list)      # [{"name", "color", "members": [uid]}]
    totals: dict = field(default_factory=dict)            # команда (индекс) или игрок (uid) → очки
    contrib: dict = field(default_factory=dict)           # uid → сырые очки (для MVP)
    fastest: dict = field(default_factory=dict)           # команда/игрок → сколько раз были быстрее всех
    names: dict = field(default_factory=dict)             # uid → имя

    def team_of(self, uid: int) -> int | None:
        return next((i for i, t in enumerate(self.teams) if uid in t["members"]), None)

    def score(self, answers: dict[int, tuple[int, float]], correct: int, kind: str) -> dict:
        """answers: uid → (вариант, секунд от начала). Начисляет очки за обычный вопрос. → {участник: +очки}."""
        pts = {uid: user_points(kind, opt == correct, t) for uid, (opt, t) in answers.items()}
        for uid, p in pts.items():
            self.contrib[uid] = self.contrib.get(uid, 0) + p
        right = sorted((t, uid) for uid, (opt, t) in answers.items() if opt == correct)
        gained: dict = {}
        if self.team_mode:
            for i, team in enumerate(self.teams):
                if team["members"]:
                    gained[i] = SCALE * sum(pts.get(u, 0) for u in team["members"]) / len(team["members"])
            first = next((self.team_of(uid) for _, uid in right if self.team_of(uid) is not None), None)
        else:
            gained = {uid: SCALE * p for uid, p in pts.items()}
            first = right[0][1] if right else None
        if first is not None:
            gained[first] = gained.get(first, 0) + FAST_BONUS
            self.fastest[first] = self.fastest.get(first, 0) + 1
        for key, g in gained.items():
            self.totals[key] = self.totals.get(key, 0) + g
        return gained

    def settle_stakes(self, answers: dict[int, tuple[int, float]], correct: int, bets: dict) -> dict:
        """Финал: ставка (в % от очков) удваивается при верном ответе и сгорает при неверном/молчании.
        Вызывать до score() этого же вопроса — ставка считается от очков на момент ставки.
        Команда отвечает верно, если верны хотя бы половина ответивших участников. → {участник: изменение}."""
        delta: dict = {}
        if self.team_mode:
            for i, team in enumerate(self.teams):
                given = [answers[u][0] for u in team["members"] if u in answers]
                right = bool(given) and 2 * sum(o == correct for o in given) >= len(given)
                delta[i] = self._stake(i, bets.get(i, 0), right)
        else:
            for uid in set(answers) | set(bets):
                right = uid in answers and answers[uid][0] == correct
                delta[uid] = self._stake(uid, bets.get(uid, 0), right)
        return delta

    def _stake(self, key, pct: int, right: bool) -> float:
        stake = self.totals.get(key, 0) * pct / 100
        change = stake if right else -stake
        self.totals[key] = self.totals.get(key, 0) + change
        return change

    def label(self, key) -> str:
        if self.team_mode:
            t = self.teams[key]
            return f"{t['color']} {t['name']}"
        return self.names.get(key, "Игрок")

    def table(self) -> list[tuple[str, int]]:
        keys = range(len(self.teams)) if self.team_mode else list(self.totals)
        rows = [(self.label(k), round(self.totals.get(k, 0))) for k in keys]
        return sorted(rows, key=lambda r: -r[1])

    def mvp(self) -> tuple[int, int] | None:
        if not self.contrib:
            return None
        uid = max(self.contrib, key=lambda u: self.contrib[u])
        return (uid, self.contrib[uid]) if self.contrib[uid] > 0 else None

    def fastest_label(self) -> str | None:
        if not self.fastest:
            return None
        key = max(self.fastest, key=lambda k: self.fastest[k])
        return f"{self.label(key)} ({self.fastest[key]})"
