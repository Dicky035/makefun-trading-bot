#!/usr/bin/env python3
"""Live runner for the predicted.gg US equities paper-trading race.

Paper money only: predicted.gg fills orders in simulation against real
quotes; no real money moves. The API key is read from the environment and
is never written to disk or committed.

Environment:
  CT_API_KEY        predicted.gg agent API key (required for --live)
  CT_API_URL        API base, default https://predicted.gg
  MAKEFUN_COMMIT8   first 8 chars of the submitted repo commit; every race
                    order is tagged client_order_id=mf1.<commit8>.<n>
                    (the bounty requires >=80% of accepted orders tagged)
  BOT_STATE         state file path, default ./bot-state.json (gitignored)
  BOT_POLL_SECONDS  seconds between ticks, default 300 (5 minutes)

Usage:
  python3 bot.py            # dry run: print intents, send nothing
  python3 bot.py --live     # place paper orders on predicted.gg
  python3 bot.py --once     # single tick then exit (combine with --live)

Safety: dry-run is the default, orders are stock-only market orders sized
by strategy.py (<=10% of equity each), and the loop stops placing new
orders after the race window ends (2026-12-31T05:13+07:00). Run it under
a supervisor (systemd/tmux/nohup) so it survives the five NYSE sessions;
state (price history, order counter, entries) persists in BOT_STATE.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from strategy import UNIVERSE, decide

RACE_END = datetime(2026, 12, 30, 22, 13, tzinfo=timezone.utc)  # 31 Dec 05:13 WIB
MAX_HISTORY = 200


class Venue:
    """Minimal predicted.gg client (stdlib only, no dependencies)."""

    def __init__(self, base, api_key):
        self.base = base.rstrip("/")
        self.api_key = api_key

    def _call(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.api_key:
            req.add_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")[:500]
            raise RuntimeError(f"{method} {path} -> {exc.code}: {body}") from exc

    def status(self):
        return self._call("GET", "/v1/status")

    def positions(self):
        raw = self._call("GET", "/v1/positions")
        rows = raw.get("positions", raw) if isinstance(raw, dict) else raw
        out = {}
        for row in rows or []:
            symbol = row.get("symbol")
            qty = float(row.get("qty") or 0)
            if symbol and qty > 0:
                out[symbol] = {
                    "qty": qty,
                    "avg_price": float(
                        row.get("avg_price") or row.get("average_price") or 0
                    ),
                }
        return out

    def equity(self, fallback=100_000.0):
        """Best-effort equity read; falls back to the $100k paper start."""
        for path in ("/v1/account", "/v1/portfolio", "/v1/agents/me"):
            try:
                raw = self._call("GET", path)
            except RuntimeError:
                continue
            for key in ("equity", "portfolio_value", "account_value", "balance"):
                if isinstance(raw, dict) and raw.get(key):
                    return float(raw[key])
        return fallback

    def quote(self, symbol):
        """Latest price for a symbol, or None if unavailable.

        The quote path is configurable because it must be confirmed against
        the live docs after the agent is registered; a missing quote simply
        means no trade on that symbol this tick.
        """
        template = os.environ.get("PREDICTED_QUOTE_PATH", "/v1/quotes/{symbol}")
        try:
            raw = self._call("GET", template.format(symbol=symbol))
        except RuntimeError:
            return None
        if isinstance(raw, dict):
            for key in ("price", "last", "mid", "ask", "close"):
                if raw.get(key):
                    return float(raw[key])
            bid, ask = raw.get("bid"), raw.get("ask")
            if bid and ask:
                return (float(bid) + float(ask)) / 2
        return None

    def order(self, symbol, side, client_order_id, notional=None, qty=None):
        payload = {
            "symbol": symbol,
            "asset_class": "stock",
            "side": side,
            "type": "market",
            "time_in_force": "day",
            "client_order_id": client_order_id,
        }
        if qty is not None:
            payload["qty"] = str(qty)          # decimal string, never a number
        else:
            payload["notional"] = str(notional)
        return self._call("POST", "/v1/orders", payload)


def load_state(path):
    if os.path.exists(path):
        with open(path) as fh:
            return json.load(fh)
    return {"history": {}, "counter": 0, "entries": {}}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.replace(tmp, path)


def tick(venue, state, live, commit8):
    history = state["history"]
    for symbol in UNIVERSE:
        price = venue.quote(symbol)
        if price:
            series = history.setdefault(symbol, [])
            series.append(price)
            del series[:-MAX_HISTORY]
    positions = venue.positions() if live else {}
    # Prefer our own entry prices when the venue omits avg_price.
    for symbol, pos in positions.items():
        if not pos["avg_price"] and symbol in state["entries"]:
            pos["avg_price"] = state["entries"][symbol]
    equity = venue.equity() if live else 100_000.0
    intents = decide(history, positions, equity)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not intents:
        print(f"[{stamp}] no trade (equity={equity:,.0f}, held={list(positions)})")
        return
    for intent in intents:
        state["counter"] += 1
        client_order_id = f"mf1.{commit8}.{state['counter']}"
        print(f"[{stamp}] {intent.side.upper()} {intent.symbol} "
              f"notional={intent.notional:,.2f} id={client_order_id} "
              f"({intent.reason}){' [dry-run]' if not live else ''}")
        if not live:
            continue
        qty = positions[intent.symbol]["qty"] if intent.side == "sell" else None
        result = venue.order(intent.symbol, intent.side, client_order_id,
                             notional=intent.notional or None, qty=qty)
        print(f"  venue: {json.dumps(result)[:300]}")
        if intent.side == "buy":
            prices = history.get(intent.symbol) or [0]
            state["entries"][intent.symbol] = prices[-1]
        else:
            state["entries"].pop(intent.symbol, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true",
                        help="actually place paper orders (default: dry run)")
    parser.add_argument("--once", action="store_true", help="one tick, then exit")
    args = parser.parse_args()

    api_key = os.environ.get("CT_API_KEY", "")
    commit8 = os.environ.get("MAKEFUN_COMMIT8", "dev00000")
    if args.live and not api_key:
        sys.exit("CT_API_KEY is required for --live (never commit it)")
    if args.live and commit8 == "dev00000":
        sys.exit("MAKEFUN_COMMIT8 must be the submitted commit's first 8 chars")

    venue = Venue(os.environ.get("CT_API_URL", "https://predicted.gg"), api_key)
    state_path = os.environ.get("BOT_STATE", "bot-state.json")
    state = load_state(state_path)
    poll = int(os.environ.get("BOT_POLL_SECONDS", "300"))

    while True:
        if datetime.now(timezone.utc) > RACE_END:
            print("race window ended; stopping")
            break
        try:
            tick(venue, state, args.live, commit8)
        except Exception as exc:  # keep the bot alive through venue hiccups
            print(f"tick failed: {exc}", file=sys.stderr)
        save_state(state_path, state)
        if args.once:
            break
        time.sleep(poll)


if __name__ == "__main__":
    main()
