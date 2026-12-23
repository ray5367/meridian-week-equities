#!/usr/bin/env python3
"""Meridian Week Equities - live US equities bot for predicted-stocks-week-01.

Stdlib only. Runs on the entrant's own machine against https://api.predicted.gg
(paper). The make.fun sandbox never runs this file; it only copies
PREDICTED.json via main.py.

Strategy (MPPM gamma=10 aware, five NYSE sessions):
  - Rank a liquid US universe by 20d + 5d momentum (public Yahoo chart feed),
    keep positive-momentum names only, weight by inverse 20d volatility.
  - Small gross exposure (default $15k of the $100k paper account): gamma=10
    penalises variance quadratically, so a steady small positive day beats a
    lottery ticket. Cash is the default state.
  - Entry is chunked (top 6 names x 2 chunks = 12 tagged orders) so the
    >=10 window-fill gate is met on the first session, every order tagged
    mf1.<commit8>.<n> with a persistent local counter.
  - One basket per session: enter near the open, manage TP/SL during the
    session, close flat before the bell so overnight gap variance never
    enters a daily split. Next session re-ranks momentum from scratch.
  - Risk exits: per-name stop -2.5% / take-profit +3.5% vs avg cost,
    portfolio day stop -0.35% of equity and day take-profit +0.45% of
    equity (close everything, stay flat for the rest of that session).

Env:
  CT_API_KEY               predicted.gg agent key (or PREDICTED_SECRET_FILE
                           pointing at a JSON file holding {"api_key": ...})
  RACE_COMMIT8             first 8 hex chars of the submitted commit
  PREDICTED_API_URL        default https://api.predicted.gg
  STATE_FILE               counter/state path (default ./bot-state.json)
  TARGET_EXPOSURE_USD      default 15000
  DRY_RUN=1                print orders, send nothing

Usage:
  python3 bot.py status
  python3 bot.py enter     # chunked momentum-basket entry (regular session)
  python3 bot.py manage    # one TP/SL pass; enters if flat early in session
  python3 bot.py close     # sell every open stock position, tagged
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UNIVERSE = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META",
            "AVGO", "JPM", "V", "MA", "COST", "WMT", "LLY", "XOM"]
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")
TOP_N = 6
CHUNKS = 2
NAME_STOP = -0.025
NAME_TAKE = 0.035
DAY_STOP = -0.0035
DAY_TAKE = 0.0045
# NYSE calendar for the race week (UTC): regular 14:30-21:00,
# 2026-12-24 early close 18:00, 2026-12-25 closed.
EARLY_CLOSE = {date(2026, 12, 24): 18 * 60}
CLOSED_DAYS = {date(2026, 12, 25)}


def api_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PREDICTED_SECRET_FILE", "").strip()
    if path:
        return str(json.loads(Path(path).read_text())["api_key"])
    raise SystemExit("set CT_API_KEY or PREDICTED_SECRET_FILE")


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(API + path, data=data, method=method, headers={
        "Accept": "application/json", "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key()}",
        "User-Agent": "meridian-week-equities/1.0 (python-stdlib)"})
    for attempt in range(4):
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} {method} {path}: "
                               f"{exc.read().decode(errors='replace')[:400]}") from exc
        except Exception:
            if attempt == 3 or method != "GET":
                raise
            time.sleep(2)
    raise RuntimeError("unreachable")


# ---------- external prices (Yahoo chart, public) ----------

def yahoo(symbol: str) -> dict:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?interval=1d&range=3mo&includePrePost=true")
    req = Request(url, headers={"User-Agent": "Mozilla/5.0",
                                "Accept": "application/json"})
    with urlopen(req, timeout=20) as resp:
        doc = json.loads(resp.read().decode())
    result = doc["chart"]["result"][0]
    meta = result["meta"]
    closes = [c for c in result["indicators"]["quote"][0]["close"] if c]
    price = float(meta.get("fulldayPrice") or meta["regularMarketPrice"])
    return {"price": price, "closes": closes}


def momentum_score(closes: list[float]) -> tuple[float, float]:
    """Return (score, daily vol) from daily closes; score blends 20d/5d."""
    mom20 = closes[-1] / closes[-21] - 1.0
    mom5 = closes[-1] / closes[-6] - 1.0
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - 20, len(closes))]
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets)) or 0.01
    return mom20 + 0.5 * mom5, vol


def rank_universe() -> list[dict]:
    rows = []
    for sym in UNIVERSE:
        try:
            q = yahoo(sym)
        except Exception as exc:  # one bad symbol must not kill the basket
            print(f"skip {sym}: {exc}", file=sys.stderr)
            continue
        if len(q["closes"]) < 22:
            continue
        score, vol = momentum_score(q["closes"])
        rows.append({"symbol": sym, "price": q["price"],
                     "score": score, "vol": vol})
    rows.sort(key=lambda r: r["score"], reverse=True)
    return rows


def basket_weights(rows: list[dict], top_n: int = TOP_N) -> list[dict]:
    """Positive-momentum top names, inverse-vol weights, per-name cap 30%."""
    picks = [r for r in rows if r["score"] > 0][:top_n]
    if not picks:
        return []
    raw = [1.0 / max(r["vol"], 0.004) for r in picks]
    total = sum(raw)
    out = []
    for r, w in zip(picks, raw):
        out.append({**r, "weight": min(w / total, 0.30)})
    scale = sum(p["weight"] for p in out)
    for p in out:
        p["weight"] /= scale
    return out


# ---------- session guard ----------

def session(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    if now.weekday() >= 5 or now.date() in CLOSED_DAYS:
        return "closed"
    mins = now.hour * 60 + now.minute
    close = EARLY_CLOSE.get(now.date(), 21 * 60)
    if 14 * 60 + 30 <= mins < close:
        return "regular"
    return "closed"


def minutes_to_close(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    close = EARLY_CLOSE.get(now.date(), 21 * 60)
    return close - (now.hour * 60 + now.minute)


# ---------- persistent tagged counter / day state ----------

class State:
    def __init__(self, path: Path):
        self.path = path
        self.data = {"counter": 0, "orders": [], "day": None,
                     "day_start_equity": None, "stopped_day": None}
        if path.exists():
            self.data.update(json.loads(path.read_text()))

    def next_id(self, commit8: str) -> str:
        self.data["counter"] += 1
        self.save()
        return f"mf1.{commit8}.{self.data['counter']}"

    def record(self, entry: dict) -> None:
        self.data["orders"].append(entry)
        self.save()

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, indent=2) + "\n")


def state_path() -> Path:
    return Path(os.environ.get("STATE_FILE", "bot-state.json"))


def commit8() -> str:
    value = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not COMMIT8_RE.match(value):
        raise SystemExit("set RACE_COMMIT8 to the submitted commit's first 8 hex")
    return value


def dry_run() -> bool:
    return os.environ.get("DRY_RUN", "") == "1"


# ---------- account helpers ----------

def account() -> dict:
    doc = call("GET", "/v1/account")
    return doc.get("account", doc)


def positions() -> list[dict]:
    doc = call("GET", "/v1/positions")
    items = doc.get("items", doc.get("positions", []))
    return [p for p in items
            if p.get("asset_class") == "stock" and float(p.get("qty", 0)) != 0]


def exposure() -> float:
    return sum(abs(float(p.get("market_value", 0))) for p in positions())


# ---------- order placement (always tagged) ----------

def place(state: State, *, symbol: str, side: str,
          notional: float | None = None, qty: float | None = None) -> dict:
    order: dict = {"client_order_id": state.next_id(commit8()),
                   "symbol": symbol, "asset_class": "stock", "side": side,
                   "type": "market", "time_in_force": "day"}
    if qty is not None:
        order["qty"] = f"{qty:.6f}"
    else:
        order["notional"] = f"{notional:.2f}"
    print(json.dumps({"dry_run": dry_run(), **order}))
    if dry_run():
        return {"order": {**order, "status": "dry_run"}}
    try:
        accepted = call("POST", "/v1/orders", order)
    except Exception as exc:
        # A dropped response does not mean a dropped order: the venue may
        # have filled it. Record the tag as unknown and let the next
        # status/manage pass reconcile from positions, never resend blind.
        state.record({"client_order_id": order["client_order_id"],
                      "symbol": symbol, "side": side,
                      "notional": None if notional is None else round(notional, 2),
                      "qty": order.get("qty"), "order_id": None,
                      "status": f"unknown:{type(exc).__name__}",
                      "at": datetime.now(timezone.utc).isoformat()})
        print(f"order {order['client_order_id']} outcome unknown: {exc}",
              file=sys.stderr)
        return {"order": {**order, "status": "unknown"}}
    state.record({"client_order_id": order["client_order_id"],
                  "symbol": symbol, "side": side,
                  "notional": None if notional is None else round(notional, 2),
                  "qty": order.get("qty"),
                  "order_id": accepted.get("order", {}).get("id"),
                  "status": accepted.get("order", {}).get("status"),
                  "at": datetime.now(timezone.utc).isoformat()})
    return accepted


def tradable(symbol: str) -> bool:
    try:
        doc = call("GET", f"/v1/instruments/{symbol}")
        item = doc.get("instrument", doc)
        return item.get("status") == "active" and item.get("asset_class") == "stock"
    except Exception as exc:
        print(f"instrument check {symbol}: {exc}", file=sys.stderr)
        return False


# ---------- modes ----------

def cmd_status() -> int:
    print("session", session(), "minutes_to_close", minutes_to_close())
    acct = account()
    print("account", {k: acct.get(k) for k in
                      ("cash", "equity", "long_market_value",
                       "realized_pnl", "unrealized_pnl", "fees_total")})
    print("positions", json.dumps(positions(), indent=2))
    return 0


def cmd_enter(state: State) -> int:
    if session() != "regular":
        print(f"session is {session()}, not regular; refusing entry")
        return 2
    if minutes_to_close() < 45:
        print("too close to the bell for a new basket")
        return 2
    target = float(os.environ.get("TARGET_EXPOSURE_USD", "15000"))
    if exposure() > target * 0.5:
        print(f"exposure ${exposure():,.0f} already on; not adding")
        return 0
    picks = basket_weights(rank_universe())
    if len(picks) < 3:
        print("fewer than 3 positive-momentum names; staying in cash")
        return 0
    today = datetime.now(timezone.utc).date().isoformat()
    state.data["day"] = today
    state.data["day_start_equity"] = float(account()["equity"])
    state.save()
    for pick in picks:
        if not tradable(pick["symbol"]):
            print(f"skip {pick['symbol']}: not tradable stock")
            continue
        chunk = target * pick["weight"] / CHUNKS
        for _ in range(CHUNKS):
            place(state, symbol=pick["symbol"], side="buy", notional=chunk)
    return 0


def close_all(state: State, reason: str) -> int:
    print(f"close_all: {reason}")
    for pos in positions():
        qty = float(pos["qty"])
        if abs(qty) < 0.000001:
            continue  # dust below 6dp qty precision cannot be closed
        side = "sell" if qty > 0 else "buy"
        place(state, symbol=pos["symbol"], side=side,
              qty=math.floor(abs(qty) * 1e6) / 1e6)
    return 0


def cmd_manage(state: State) -> int:
    if session() != "regular":
        print(f"session is {session()}; nothing to manage")
        return 0
    today = datetime.now(timezone.utc).date().isoformat()
    if state.data.get("stopped_day") == today:
        print("stopped for today after day stop/take; staying flat")
        return 0
    if not positions():
        if minutes_to_close() > 120:
            print("flat early in session; entering basket")
            return cmd_enter(state)
        print("flat; too late to enter")
        return 0
    if minutes_to_close() <= 25:
        return close_all(state, "flat before the bell")
    equity = float(account()["equity"])
    start = state.data.get("day_start_equity")
    if start:
        day_ret = equity / float(start) - 1.0
        if day_ret <= DAY_STOP or day_ret >= DAY_TAKE:
            state.data["stopped_day"] = today
            state.save()
            return close_all(state, f"day return {day_ret:+.3%} hit band")
    for pos in positions():
        qty = float(pos["qty"])
        avg = float(pos.get("avg_cost") or 0)
        mark = float(pos.get("mark_price") or 0)
        if qty <= 0 or avg <= 0 or mark <= 0 or abs(qty) < 0.000001:
            continue
        ret = mark / avg - 1.0
        if ret <= NAME_STOP or ret >= NAME_TAKE:
            print(f"{pos['symbol']} {ret:+.2%} vs avg cost; closing name")
            place(state, symbol=pos["symbol"], side="sell",
                  qty=math.floor(qty * 1e6) / 1e6)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["status", "enter", "manage", "close"])
    args = parser.parse_args()
    state = State(state_path())
    if args.mode == "status":
        return cmd_status()
    if args.mode == "enter":
        return cmd_enter(state)
    if args.mode == "manage":
        return cmd_manage(state)
    return close_all(state, "manual close")


if __name__ == "__main__":
    raise SystemExit(main())
