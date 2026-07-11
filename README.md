# ValueMatch ⚽

Real-time 1v1 football market-value guessing game. Two players connect to a
shared room, guess players' market values round by round, and the closest guess
each round scores more. Live head-to-head over WebSockets.

## How it plays
1. Player A clicks **Create a match** → gets a shareable link + a 5-char code.
2. Player B opens the link (or enters the code) → both connect live.
3. Each of 5 rounds shows a mystery player (club, position, age — **not** the value).
4. Both drag a slider to guess the market value and lock in.
5. Once **both** have locked, the true value is revealed and each player scores by
   closeness: `100 − |guess − actual| × 1.5`, floored at 0.
6. Highest total after 5 rounds wins. Rematch keeps both players in the room.

## Architecture

```
Browser (static/)  ──REST──▶  POST /api/match          create room, get code
      │                       GET  /api/match/{c}/exists
      │
      └──WebSocket──▶  /ws/{code}   ── server-authoritative game loop
                                       (app/main.py + app/game.py)
```

- **Server holds all values.** Market values live only in `Room.lineup` on the
  server and are sent to clients *after* both players lock a round — so the
  answers can't be read from the network tab, and neither player can see the
  other's guess early. This is the core anti-cheat property.
- **Rooms are in-memory** (`ROOMS` dict), keyed by code. One process, no DB —
  intentionally simple for v1. See *Scaling* below.
- **Message protocol** is documented at the top of `app/main.py`.

## Project layout
```
valuematch/
├── app/
│   ├── main.py        FastAPI app, WebSocket endpoint, room manager
│   ├── game.py        Room/PlayerConn dataclasses, scoring, round flow
│   └── __init__.py
├── data/
│   └── players.json   player pool (name, club, pos, age, value)
├── static/
│   ├── index.html     single-page client
│   └── app.js         WebSocket client + UI logic
├── requirements.txt
├── render.yaml        Render deploy config
└── test_match.py      end-to-end two-client match test
```

## Run locally
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
# open http://127.0.0.1:8000 in two browser tabs (or two devices)
```

To test the full flow headlessly:
```bash
uvicorn app.main:app &          # start server
python test_match.py            # two WS clients play a full match
```

## Run with Docker (local)
```bash
# one-command dev (with live reload via docker-compose):
docker compose up --build
# open http://127.0.0.1:8000

# or plain Docker:
docker build -t valuematch .
docker run -p 8000:8000 valuematch
```
The image is Python 3.12-slim, runs as a non-root user, and binds to `$PORT`
(defaults to 8000). `docker-compose.yml` mounts the source for live editing;
drop the `volumes` + `command` override for a production-style run.

## Deploy

### Render (Docker)
1. Push this repo to GitHub.
2. On Render: **New → Web Service**, point it at the repo. `render.yaml` sets
   `runtime: docker`, so Render builds from the `Dockerfile` and injects `$PORT`.
3. WebSockets work on Render web services out of the box — no extra config.

> Free tier sleeps after inactivity and may drop long-idle WebSocket
> connections. Fine for demoing; use a paid instance for always-on.

### Anywhere else
Because it's a standard container, the same image runs on Fly.io
(`fly launch` detects the Dockerfile), Railway, Google Cloud Run, or any VPS
with Docker. Just ensure the platform forwards WebSocket upgrades (most do by
default) and passes a `$PORT` (or hardcode `--port 8000`).

## Extending the player pool
`data/players.json` is a flat list:
```json
{ "name": "...", "club": "...", "pos": "FW|MF|DF|GK", "age": 00, "value": 000 }
```
Values are in €m. Aim for 150–300 well-known players so pairings rarely repeat.
Transfermarkt is the usual source (via a Kaggle export or their scraper repos).

## Scaling notes (roadmap)
- **Redis for rooms** — swap the in-memory `ROOMS` dict for Redis so multiple
  server processes/instances can share room state.
- **Reconnection** — the `_reconnect_ok` hook in `main.py` is a placeholder;
  add a per-slot token so a dropped player can rejoin the same slot.
- **Public matchmaking queue** — a `/api/queue` endpoint that pairs two waiting
  players into a room (the "play a stranger" mode).
- **Persistence + leaderboard** — store finished matches in Postgres, add ELO.
- **The you-vs-model solo mode** — a trained market-value regressor as a bot
  opponent (predicts from stats; visibly fallible, so it's fair not rigged).

## Design decisions worth noting (for interviews)
- Closest-guess scoring over Higher/Lower: yields a *margin* per round, so
  head-to-head rarely ties across 5 rounds.
- Server-authoritative reveal: the client is never trusted with the answer.
- Stateless-ish REST for room creation + stateful WS for play: keeps the
  matchmaking surface simple and the realtime surface focused.
