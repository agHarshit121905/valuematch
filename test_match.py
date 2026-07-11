"""End-to-end test: two WS clients play a full 5-round match against each other."""
import asyncio
import json
import urllib.request
import websockets

BASE = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000"


def create_match():
    req = urllib.request.Request(f"{BASE}/api/match", method="POST")
    with urllib.request.urlopen(req) as r:
        return json.load(r)


async def recv_until(ws, types, timeout=5):
    """Receive messages until one of the wanted types arrives; return it."""
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
        msg = json.loads(raw)
        if msg["type"] in types:
            return msg


async def player(code, name, guesses, results):
    async with websockets.connect(f"{WS}/ws/{code}") as ws:
        await ws.send(json.dumps({"type": "hello", "name": name}))
        joined = await recv_until(ws, {"joined"})
        results[name] = {"pid": joined["pid"], "rounds": []}

        for i in range(5):
            rnd = await recv_until(ws, {"round"})
            # Lock in a guess for this round
            await ws.send(json.dumps({"type": "lock", "guess": guesses[i]}))
            reveal = await recv_until(ws, {"reveal"})
            results[name]["rounds"].append({
                "shown": rnd["name"],
                "actual": reveal["actual"],
                "you_pts": reveal["you"]["points"],
                "you_total": reveal["you"]["total"],
            })
            # Acknowledge to advance
            await ws.send(json.dumps({"type": "next"}))

        final = await recv_until(ws, {"final"})
        results[name]["final"] = {
            "winner": final["winner"],
            "totals": final["totals"],
        }


async def main():
    match = create_match()
    code = match["code"]
    print(f"Created match {code}, rounds={match['rounds']}")

    results = {}
    # Alice guesses aggressively high, Bob guesses moderate
    alice_guesses = [200, 150, 120, 90, 60]
    bob_guesses = [100, 80, 60, 50, 40]

    await asyncio.gather(
        player(code, "Alice", alice_guesses, results),
        player(code, "Bob", bob_guesses, results),
    )

    for name in ["Alice", "Bob"]:
        r = results[name]
        print(f"\n{name} (pid={r['pid']}):")
        for i, rd in enumerate(r["rounds"]):
            print(f"  R{i+1}: {rd['shown']:22} actual €{rd['actual']}m  +{rd['you_pts']}  (total {rd['you_total']})")
        print(f"  FINAL totals: {r['final']['totals']}  winner_pid: {r['final']['winner']}")

    # Sanity checks
    a_final = results["Alice"]["final"]
    b_final = results["Bob"]["final"]
    assert a_final["totals"] == b_final["totals"], "both should see same totals"
    print("\n✓ Both clients agree on final totals")
    print("✓ Full 5-round real-time match completed successfully")


asyncio.run(main())
