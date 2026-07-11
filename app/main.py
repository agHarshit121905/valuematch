"""
ValueMatch server — FastAPI + WebSockets.

Real-time 1v1: two players connect to a room by code, guess football players'
market values round by round, and the server (which alone holds the true
values) reveals + scores each round once both have locked in.

WebSocket protocol
------------------
Client -> server:
  {"type": "hello", "name": "Alice"}          register display name on connect
  {"type": "lock",  "guess": 75}              lock this round's guess (€m)
  {"type": "next"}                            acknowledge, request next round
  {"type": "rematch"}                         request a new match (both must)

Server -> client:
  {"type": "joined", "pid": "...", "code": "K7QP2", "you": "Alice"}
  {"type": "state",  "status": "waiting"|"ready", "opponent": name|null}
  {"type": "round",  ...public_card...}       new round begins (no value)
  {"type": "waiting_opponent"}                you locked, waiting on them
  {"type": "reveal", "actual": .., "results": {...}}   both locked -> scored
  {"type": "final",  ...summary...}
  {"type": "opponent_left"}
  {"type": "error",  "msg": "..."}
"""

import asyncio
import uuid
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from .game import Room, new_code, make_lineup, ROUNDS, VALUE_MAX

app = FastAPI(title="ValueMatch")

# In-memory room registry. Fine for a single-process v1 deploy.
# For horizontal scaling this would move to Redis (see README).
ROOMS: dict[str, Room] = {}
LOCK = asyncio.Lock()


# --------------------------------------------------------------------------
# REST: create a room, return its code + join link fragment
# --------------------------------------------------------------------------
@app.post("/api/match")
async def create_match():
    async with LOCK:
        code = new_code()
        while code in ROOMS:
            code = new_code()
        ROOMS[code] = Room(code=code, lineup=make_lineup())
    return {"code": code, "rounds": ROUNDS, "valueMax": VALUE_MAX}


@app.get("/api/match/{code}/exists")
async def match_exists(code: str):
    code = code.upper()
    room = ROOMS.get(code)
    if not room:
        return JSONResponse({"exists": False}, status_code=404)
    return {"exists": True, "open": room.slots_open(), "finished": room.finished}


# --------------------------------------------------------------------------
# WebSocket helpers
# --------------------------------------------------------------------------
async def send(pc, payload: dict):
    """Safe send to one player connection."""
    if pc and pc.ws:
        try:
            await pc.ws.send_json(payload)
        except Exception:
            pass


async def broadcast(room: Room, payload: dict):
    for pc in list(room.players.values()):
        await send(pc, payload)


async def start_round(room: Room):
    """Begin (or resume) the current round: push the public card to both."""
    card = room.public_card()
    await broadcast(room, {"type": "round", **card})


async def maybe_start_match(room: Room):
    """Once both players are connected, kick off round 1."""
    if room.both_connected() and room.round_idx == -1:
        room.round_idx = 0
        await broadcast(room, {"type": "state", "status": "ready",
                               "opponent": None})
        # tell each player who their opponent is
        for pid, pc in room.players.items():
            opp = room.other(pid)
            await send(pc, {"type": "state", "status": "ready",
                            "opponent": opp.name if opp else None})
        await asyncio.sleep(0.4)
        await start_round(room)


# --------------------------------------------------------------------------
# WebSocket endpoint
# --------------------------------------------------------------------------
@app.websocket("/ws/{code}")
async def ws_endpoint(ws: WebSocket, code: str):
    code = code.upper()
    await ws.accept()

    room = ROOMS.get(code)
    if not room:
        await ws.send_json({"type": "error", "msg": "Room not found"})
        await ws.close()
        return
    if not room.slots_open() and code not in _reconnect_ok(room):
        await ws.send_json({"type": "error", "msg": "Room is full"})
        await ws.close()
        return

    pid = uuid.uuid4().hex[:8]
    # Read the hello (name) — with a short grace fallback.
    name = "Player"
    try:
        first = await asyncio.wait_for(ws.receive_json(), timeout=5.0)
        if first.get("type") == "hello":
            name = (first.get("name") or "Player")[:20]
    except Exception:
        pass

    async with LOCK:
        if not room.slots_open():
            await ws.send_json({"type": "error", "msg": "Room is full"})
            await ws.close()
            return
        pc = room.add_player(pid, name)
        pc.ws = ws

    await send(pc, {"type": "joined", "pid": pid, "code": code, "you": name})

    # Notify both of current membership
    opp = room.other(pid)
    await send(pc, {"type": "state",
                    "status": "ready" if room.both_connected() else "waiting",
                    "opponent": opp.name if opp else None})
    if opp:
        await send(opp, {"type": "state", "status": "ready",
                         "opponent": pc.name})

    await maybe_start_match(room)

    try:
        while True:
            msg = await ws.receive_json()
            mtype = msg.get("type")

            if mtype == "lock":
                await handle_lock(room, pid, msg)
            elif mtype == "next":
                await handle_next(room, pid)
            elif mtype == "rematch":
                await handle_rematch(room, pid)

    except WebSocketDisconnect:
        await handle_disconnect(room, pid)
    except Exception:
        await handle_disconnect(room, pid)


def _reconnect_ok(room: Room):
    # Placeholder hook for reconnection support; currently no reconnect.
    return set()


# --------------------------------------------------------------------------
# Message handlers
# --------------------------------------------------------------------------
async def handle_lock(room: Room, pid: str, msg: dict):
    if room.finished or room.round_idx < 0:
        return
    if pid in room.locks:
        return  # already locked this round
    try:
        guess = float(msg.get("guess"))
    except (TypeError, ValueError):
        return
    guess = max(0, min(VALUE_MAX, guess))
    room.locks[pid] = guess

    pc = room.players[pid]
    opp = room.other(pid)

    if room.all_locked():
        result = room.resolve_round()
        is_last = room.round_idx + 1 >= ROUNDS
        # Push reveal to both, tagged so each sees "you"/"them" correctly.
        for p_id, p in room.players.items():
            await send(p, {
                "type": "reveal",
                "actual": result["actual"],
                "name": result["name"],
                "last": is_last,
                "you": result["results"].get(p_id),
                "opp": result["results"].get(room.other(p_id).pid if room.other(p_id) else None),
            })
    else:
        await send(pc, {"type": "waiting_opponent"})
        await send(opp, {"type": "opponent_locked"})


async def handle_next(room: Room, pid: str):
    if room.round_idx < 0:
        return
    pc = room.players[pid]
    pc.ready = True
    # Only advance when both have acknowledged the reveal.
    if all(p.ready for p in room.players.values()) and len(room.players) == 2:
        more = room.advance()
        if more:
            await start_round(room)
        else:
            await broadcast(room, {"type": "final", **room.final_summary()})


async def handle_rematch(room: Room, pid: str):
    pc = room.players[pid]
    pc.ready = True
    if all(p.ready for p in room.players.values()) and len(room.players) == 2:
        # Reset the room with a fresh lineup, keep both players.
        room.lineup = make_lineup()
        room.round_idx = 0
        room.locks = {}
        room.finished = False
        for p in room.players.values():
            p.total = 0
            p.guesses = []
            p.ready = False
        await broadcast(room, {"type": "state", "status": "ready",
                               "opponent": None})
        await asyncio.sleep(0.3)
        await start_round(room)


async def handle_disconnect(room: Room, pid: str):
    if pid in room.players:
        del room.players[pid]
    opp = room.other(pid) if room.players else None
    if opp:
        await send(opp, {"type": "opponent_left"})
    # Clean up empty rooms.
    if not room.players:
        ROOMS.pop(room.code, None)


# --------------------------------------------------------------------------
# Static frontend
# --------------------------------------------------------------------------
STATIC_DIR = Path(__file__).parent.parent / "static"


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/health")
async def health():
    return {"ok": True, "rooms": len(ROOMS)}
