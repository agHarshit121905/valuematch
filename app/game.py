"""
Game logic for ValueMatch — real-time 1v1 football market-value guessing.

A Room holds two players, a fixed set of 5 mystery players, and per-round
guesses. All market values live here on the server and are only revealed to
clients once BOTH players have locked in their guess for a round.
"""

import json
import random
import string
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

ROUNDS = 5
VALUE_MAX = 200  # slider ceiling (€m)


def _load_players():
    """Load the player pool from data/players.json (list of dicts)."""
    path = Path(__file__).parent.parent / "data" / "players.json"
    with open(path, encoding="utf-8") as f:
        return json.load(f)


PLAYERS = _load_players()


def score_guess(guess: float, actual: float) -> int:
    """Closeness score: 100 at a perfect guess, decaying with distance, floored at 0."""
    return max(0, 100 - round(abs(guess - actual) * 1.5))


def new_code(n: int = 5) -> str:
    """Short human-friendly room code, e.g. 'K7QP2'."""
    alphabet = string.ascii_uppercase + string.digits
    # Avoid ambiguous chars
    alphabet = alphabet.translate(str.maketrans("", "", "O0I1"))
    return "".join(random.choice(alphabet) for _ in range(n))


@dataclass
class PlayerConn:
    """One connected human. `ws` is the live WebSocket (set by the server layer)."""
    pid: str                       # server-assigned id (slot token)
    name: str = "Player"
    ws: object = None              # starlette WebSocket, or None if disconnected
    ready: bool = False
    total: int = 0
    guesses: list = field(default_factory=list)   # [{guess, actual, points}]


@dataclass
class Room:
    code: str
    lineup: list                   # 5 player dicts (with hidden 'value')
    players: dict = field(default_factory=dict)   # pid -> PlayerConn
    round_idx: int = -1            # -1 = not started
    locks: dict = field(default_factory=dict)     # pid -> guess (this round)
    created: float = field(default_factory=time.time)
    finished: bool = False

    # ---- membership -------------------------------------------------------
    def slots_open(self) -> bool:
        return len(self.players) < 2

    def add_player(self, pid: str, name: str) -> PlayerConn:
        pc = PlayerConn(pid=pid, name=name or "Player")
        self.players[pid] = pc
        return pc

    def other(self, pid: str) -> Optional[PlayerConn]:
        for k, v in self.players.items():
            if k != pid:
                return v
        return None

    def both_connected(self) -> bool:
        return len(self.players) == 2 and all(p.ws for p in self.players.values())

    # ---- round flow -------------------------------------------------------
    def current_player(self) -> Optional[dict]:
        if 0 <= self.round_idx < len(self.lineup):
            return self.lineup[self.round_idx]
        return None

    def public_card(self) -> dict:
        """The info sent to clients for the current round — NO value."""
        p = self.current_player()
        return {
            "name": p["name"],
            "club": p["club"],
            "pos": p["pos"],
            "age": p["age"],
            "round": self.round_idx + 1,
            "total_rounds": ROUNDS,
        }

    def all_locked(self) -> bool:
        return len(self.locks) == 2

    def resolve_round(self) -> dict:
        """Score both guesses for the current round and return a result payload."""
        p = self.current_player()
        actual = p["value"]
        results = {}
        for pid, guess in self.locks.items():
            pts = score_guess(guess, actual)
            pc = self.players[pid]
            pc.total += pts
            pc.guesses.append({"guess": guess, "actual": actual, "points": pts})
            results[pid] = {"guess": guess, "points": pts, "total": pc.total}
        return {
            "actual": actual,
            "name": p["name"],
            "results": results,
        }

    def advance(self) -> bool:
        """Move to the next round. Returns False if the match is over."""
        self.locks = {}
        for p in self.players.values():
            p.ready = False
        if self.round_idx + 1 >= ROUNDS:
            self.finished = True
            return False
        self.round_idx += 1
        return True

    def scoreboard(self) -> dict:
        return {pid: p.total for pid, p in self.players.items()}

    def final_summary(self) -> dict:
        rows = []
        for i in range(ROUNDS):
            row = {"name": self.lineup[i]["name"], "value": self.lineup[i]["value"], "byPlayer": {}}
            for pid, p in self.players.items():
                if i < len(p.guesses):
                    row["byPlayer"][pid] = p.guesses[i]
            rows.append(row)
        totals = self.scoreboard()
        winner = None
        if len(totals) == 2:
            (p1, s1), (p2, s2) = list(totals.items())
            if s1 > s2:
                winner = p1
            elif s2 > s1:
                winner = p2
        return {"rows": rows, "totals": totals, "winner": winner}


def make_lineup() -> list:
    """Pick ROUNDS distinct players at random for a match."""
    return random.sample(PLAYERS, ROUNDS)
