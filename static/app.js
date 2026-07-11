// ValueMatch client — connects to the FastAPI WebSocket and drives the UI.

const $ = (id) => document.getElementById(id);
const screens = ["home", "lobby", "game", "final"];
function show(name) {
  screens.forEach((s) => {
    const el = $(s);
    const hide = s !== name;
    el.classList.toggle("hidden", hide);
    if (!hide) el.classList.add("fade");
  });
}

let ws = null;
let myPid = null;
let myName = "Player";
let valueMax = 200;
let totalRounds = 5;
let locked = false;

function wsUrl(code) {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${location.host}/ws/${code}`;
}

function connect(code, asHost) {
  ws = new WebSocket(wsUrl(code));
  ws.onopen = () => ws.send(JSON.stringify({ type: "hello", name: myName }));
  ws.onmessage = (ev) => handle(JSON.parse(ev.data), code, asHost);
  ws.onclose = () => {
    if (!$("final").classList.contains("hidden")) return;
    setStatus("gameStatus", "Connection closed.");
  };
  ws.onerror = () => setStatus("homeStatus", "Connection error. Try again.");
}

function setStatus(id, text) {
  const el = $(id);
  if (el) el.textContent = text || "";
}

// --- message router -------------------------------------------------------
function handle(msg, code, asHost) {
  switch (msg.type) {
    case "joined": myPid = msg.pid; break;
    case "state":
      if (msg.opponent) $("oppName").textContent = msg.opponent;
      if (msg.status === "waiting" && asHost)
        setStatus("lobbyStatus", "");
      break;
    case "round": onRound(msg); break;
    case "opponent_locked": setStatus("gameStatus", "Rival has locked in — your move."); break;
    case "waiting_opponent": setStatus("gameStatus", "Locked. Waiting on your rival…"); break;
    case "reveal": onReveal(msg); break;
    case "final": onFinal(msg); break;
    case "opponent_left":
      setStatus("gameStatus", "Your rival left the match.");
      $("console").classList.add("hidden");
      break;
    case "error":
      setStatus("homeStatus", msg.msg || "Error");
      show("home");
      break;
  }
}

// --- pips helper ----------------------------------------------------------
function renderPips(current) {
  const wrap = $("pips");
  wrap.innerHTML = "";
  for (let i = 1; i <= totalRounds; i++) {
    const p = document.createElement("div");
    p.className = "pip" + (i < current ? " done" : i === current ? " now" : "");
    wrap.appendChild(p);
  }
}

// --- round start ----------------------------------------------------------
function onRound(msg) {
  show("game");
  totalRounds = msg.total_rounds;
  locked = false;
  $("youName").textContent = myName;
  $("roundEyebrow").textContent = `Valuation ${msg.round} of ${msg.total_rounds}`;
  renderPips(msg.round);
  $("pName").textContent = msg.name;
  $("pMeta").innerHTML =
    `<span class="meta"><b>${msg.club}</b></span>` +
    `<span class="meta">${posLabel(msg.pos)}</span>` +
    `<span class="meta">age <b>${msg.age}</b></span>`;
  $("console").classList.remove("hidden");
  $("revealArea").classList.add("hidden");
  const s = $("slider");
  s.disabled = false;
  s.value = 75;
  updateReadout(75);
  $("lockBtn").disabled = false;
  $("lockBtn").textContent = "Lock in valuation";
  setStatus("gameStatus", "");
}

function posLabel(pos) {
  const m = { FW: "Forward", MF: "Midfield", DF: "Defender", GK: "Keeper" };
  return m[pos] || pos;
}

function updateReadout(v) {
  $("readoutNum").textContent = v;
  const pct = (v / valueMax) * 100;
  $("slider").style.setProperty("--fill", pct + "%");
}

// --- reveal ---------------------------------------------------------------
function onReveal(msg) {
  const you = msg.you || { guess: 0, points: 0, total: 0 };
  const opp = msg.opp || { guess: 0, points: 0, total: 0 };
  $("console").classList.add("hidden");
  $("youScore").textContent = you.total;
  $("oppScore").textContent = opp.total;

  const youWin = you.points >= opp.points;
  const oppName = $("oppName").textContent;
  const dy = you.guess - msg.actual;
  const doo = opp.guess - msg.actual;
  const fmtDelta = (d) => (d === 0 ? "spot on" : (d > 0 ? "+" : "−") + "€" + Math.abs(d) + "M");

  const area = $("revealArea");
  area.classList.remove("hidden");
  area.classList.add("fade");
  area.innerHTML = `
    <div class="actual-line">Market value</div>
    <div class="actual-val"><span class="cur">€</span>${msg.actual}<span style="font-size:22px;color:var(--muted);">M</span></div>
    <div class="cmp">
      <div class="side ${youWin ? "win" : ""}">
        ${youWin ? '<span class="crown">👑</span>' : ""}
        <div class="who">You</div>
        <div class="guess">€${you.guess}M</div>
        <div class="delta">${fmtDelta(dy)}</div>
        <div class="pts">+${you.points}</div>
      </div>
      <div class="side ${!youWin ? "win" : ""}">
        ${!youWin ? '<span class="crown">👑</span>' : ""}
        <div class="who">${oppName}</div>
        <div class="guess">€${opp.guess}M</div>
        <div class="delta">${fmtDelta(doo)}</div>
        <div class="pts">+${opp.points}</div>
      </div>
    </div>
    <button id="nextBtn" class="mt">${msg.last ? "See final result" : "Next valuation"}</button>
  `;
  $("nextBtn").onclick = () => {
    ws.send(JSON.stringify({ type: "next" }));
    $("nextBtn").disabled = true;
    $("nextBtn").textContent = "Waiting on rival…";
  };
}

// --- final ----------------------------------------------------------------
function onFinal(msg) {
  show("final");
  const totals = msg.totals || {};
  const ids = Object.keys(totals);
  const myTotal = totals[myPid] ?? 0;
  const oppId = ids.find((i) => i !== myPid);
  const oppTotal = oppId ? totals[oppId] : 0;
  const oppName = $("oppName").textContent;

  let verdict, color, crest;
  if (myTotal > oppTotal) { verdict = "You win"; color = "var(--gold)"; crest = "🏆"; }
  else if (oppTotal > myTotal) { verdict = "You lose"; color = "var(--red)"; crest = "💸"; }
  else { verdict = "Dead heat"; color = "var(--muted)"; crest = "🤝"; }

  let rows = "";
  (msg.rows || []).forEach((r) => {
    const y = r.byPlayer[myPid] || {};
    const o = oppId ? (r.byPlayer[oppId] || {}) : {};
    const yWin = (y.points ?? 0) >= (o.points ?? 0);
    rows += `<tr>
      <td class="pl">${r.name}</td>
      <td class="val">€${r.value}M</td>
      <td class="mono" style="${yWin ? "color:var(--gold)" : ""}">€${y.guess ?? "–"}M · ${y.points ?? 0}</td>
      <td class="mono" style="${!yWin ? "color:var(--gold)" : ""}">€${o.guess ?? "–"}M · ${o.points ?? 0}</td>
    </tr>`;
  });

  $("final").innerHTML = `
    <div class="final-crest" style="font-size:34px">${crest}</div>
    <div class="final-verdict" style="color:${color}">${verdict}</div>
    <div class="final-score">You ${myTotal} · ${oppName} ${oppTotal}</div>
    <table>
      <thead><tr><th>Player</th><th>Value</th><th>You</th><th>${oppName}</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
    <div class="btn-row">
      <button id="rematchBtn">Rematch</button>
      <button id="homeBtn" class="ghost">Home</button>
    </div>
  `;
  $("rematchBtn").onclick = () => {
    ws.send(JSON.stringify({ type: "rematch" }));
    $("rematchBtn").disabled = true;
    $("rematchBtn").textContent = "Waiting on rival…";
  };
  $("homeBtn").onclick = () => location.reload();
}

// --- home actions ---------------------------------------------------------
$("createBtn").onclick = async () => {
  myName = promptName();
  setStatus("homeStatus", "Opening match…");
  try {
    const res = await fetch("/api/match", { method: "POST" });
    const data = await res.json();
    valueMax = data.valueMax || 200;
    totalRounds = data.rounds || 5;
    const link = `${location.origin}/?join=${data.code}`;
    $("shareLink").value = link;
    $("lobbyCode").textContent = data.code;
    show("lobby");
    connect(data.code, true);
  } catch (e) {
    setStatus("homeStatus", "Could not open match.");
  }
};

$("joinBtn").onclick = () => {
  const code = $("codeInput").value.trim().toUpperCase();
  if (!code) { setStatus("homeStatus", "Enter a code first."); return; }
  myName = promptName();
  joinByCode(code);
};

async function joinByCode(code) {
  setStatus("homeStatus", "Joining…");
  try {
    const res = await fetch(`/api/match/${code}/exists`);
    if (!res.ok) { setStatus("homeStatus", "No match with that code."); return; }
    const info = await res.json();
    if (!info.open) { setStatus("homeStatus", "That match is already full."); return; }
    connect(code, false);
  } catch (e) {
    setStatus("homeStatus", "Could not join.");
  }
}

function promptName() {
  const saved = (getSavedName() || "").trim();
  if (saved) return saved.slice(0, 20);
  const entered = prompt("Manager name?") || "Player";
  const clean = entered.trim().slice(0, 20) || "Player";
  try { localStorage.setItem("vm_name", clean); } catch (e) {}
  return clean;
}
function getSavedName() {
  try { return localStorage.getItem("vm_name"); } catch (e) { return null; }
}

$("copyBtn").onclick = async () => {
  const link = $("shareLink").value;
  let ok = false;
  // Primary: async clipboard API (works on https + localhost).
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(link);
      ok = true;
    }
  } catch (e) { ok = false; }
  // Fallback: select the whole field and use execCommand (works on http origins).
  if (!ok) {
    const el = $("shareLink");
    el.focus();
    el.setSelectionRange(0, el.value.length);   // select ENTIRE value
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    el.setSelectionRange(el.value.length, el.value.length); // deselect
  }
  $("copyBtn").textContent = ok ? "Copied" : "Copy failed";
  setTimeout(() => ($("copyBtn").textContent = "Copy"), 1500);
};

// --- slider ---------------------------------------------------------------
$("slider").addEventListener("input", (e) => updateReadout(parseInt(e.target.value)));

$("lockBtn").onclick = () => {
  if (locked) return;
  locked = true;
  const guess = parseInt($("slider").value);
  ws.send(JSON.stringify({ type: "lock", guess }));
  $("slider").disabled = true;
  $("lockBtn").disabled = true;
  $("lockBtn").textContent = "Locked ✓";
};

// --- auto-join from ?join=CODE -------------------------------------------
(function initFromUrl() {
  const params = new URLSearchParams(location.search);
  const code = params.get("join");
  if (code) {
    $("codeInput").value = code.toUpperCase();
    myName = promptName();
    joinByCode(code.toUpperCase());
  }
})();
