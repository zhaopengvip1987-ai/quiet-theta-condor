"""Quiet Theta Condor: defined-risk iron condors for predicted-options-all-week-01.

Strategy (built for MPPM gamma=10, which punishes variance far more than it
rewards raw return):
  * Sell far-out-of-the-money iron condors on liquid index ETFs (SPY, QQQ,
    IWM), expiry just after the race ends, short strikes ~5.5% away from spot,
    wings ~0.8% further out. Every position is defined-risk: the worst case
    is the wing width minus the credit collected, capped in aggregate at
    roughly 2.5% of equity.
  * Long premium bleeds theta every day; a short condor earns it. Over a
    five-session race the plan is to collect a modest credit, let time decay
    shrink the condor's value, and buy it back on the final afternoon.
  * Risk exits: close a side if spot trades through its short strike, close
    everything if equity falls 1.5% from the start, and close everything
    after 15:00 ET on the final session (2027-01-04) so no mark-to-market
    surprise is left in the deadline reading.
  * Legs are ordered wings-first when opening (never naked short, even for
    a moment) and shorts-first when closing. Every race order is tagged
    mf1.<commit8>.<n>. Options only; the only non-option order ever sent is
    the never-filling bind order in bind.py.

Environment (never commit keys):
  CT_API_KEY     predicted.gg agent key
  RACE_COMMIT8   first 8 hex chars of the submitted commit
  STATE_FILE     optional state path (default ./bot-state.json)
  ONCE=1         run one cycle and exit
  DRY_RUN=1      print intended orders instead of sending them
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API = os.environ.get("CT_API_URL", "https://api.predicted.gg").rstrip("/")
ET = ZoneInfo("America/New_York")
RACE_END_DATE = "2027-01-04"
PREFERRED_EXPIRY = "2027-01-15"
MIN_EXPIRY = "2027-01-08"
SHORT_DISTANCE = 0.055          # short strikes ~5.5% out of the money
WING_FRACTION = 0.008           # wing width ~0.8% of spot
MAX_LOSS_FRACTION = 0.025       # aggregate defined-risk cap vs equity
EQUITY_STOP_FRACTION = 0.985    # close all below 98.5% of starting equity
PLAN = (("SPY", 2), ("QQQ", 1), ("IWM", 1))  # underlying, condor contracts


def http_json(url, payload=None, headers=None):
    """JSON over curl: the egress proxy intermittently truncates large
    urllib responses, curl with retries handles it reliably. Order posts
    carry an idempotent client_order_id, so a retry after a dropped
    response is deduplicated by the venue."""
    last = None
    for attempt in range(5):
        cmd = ["curl", "-sS", "--compressed", "--max-time", "30",
               "-H", "Content-Type: application/json",
               "-H", "User-Agent: Mozilla/5.0",
               "-w", "\n%{http_code}"]
        for name, value in (headers or {}).items():
            cmd += ["-H", f"{name}: {value}"]
        if payload is not None:
            cmd += ["-X", "POST", "--data-binary", json.dumps(payload)]
        cmd.append(url)
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
            body, _, code = out.stdout.rpartition("\n")
            if out.returncode != 0:
                raise RuntimeError(f"curl exit {out.returncode}: {out.stderr.strip()[:200]}")
            if int(code) >= 400:
                raise RuntimeError(f"HTTP {code} {url}: {body[:300]}")
            return json.loads(body)
        except RuntimeError as exc:
            if str(exc).startswith("HTTP "):
                raise
            last = exc
        except Exception as exc:  # truncated body, timeout, bad JSON
            last = exc
        time.sleep(2 + attempt * 3)
    raise RuntimeError(f"{url} failed after retries: {last}")


def spot_price(symbol):
    """Latest underlying price from Yahoo's public chart endpoint."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d"
    doc = http_json(url)
    meta = doc["chart"]["result"][0]["meta"]
    price = float(meta["regularMarketPrice"])
    if not math.isfinite(price) or price <= 0:
        raise RuntimeError(f"bad spot for {symbol}: {price}")
    return price


def list_option_instruments(api_key, underlying):
    """All listed option contracts for one underlying, following cursors."""
    items, cursor = [], None
    while True:
        url = f"{API}/v1/instruments?underlying={underlying}&asset_class=option&limit=500"
        if cursor:
            url += f"&cursor={cursor}"
        page = http_json(url, headers={"Authorization": f"Bearer {api_key}"})
        items.extend(page.get("items", []))
        cursor = page.get("next_cursor")
        if not cursor:
            return items


def pick_expiry(instruments):
    # Note: "tradable" is False for every US option outside the regular
    # session, so chain selection keys off status/close_only instead and
    # the session check in cycle() decides when orders may be sent.
    expiries = sorted({i["expiration"] for i in instruments
                       if i.get("status") == "active" and not i.get("close_only")
                       and i["expiration"] >= MIN_EXPIRY})
    if not expiries:
        return None
    return PREFERRED_EXPIRY if PREFERRED_EXPIRY in expiries else expiries[0]


def _nearest(strikes, target, side):
    """Closest strike at or beyond target on the given side ('le'/'ge')."""
    eligible = [s for s in strikes if (s <= target if side == "le" else s >= target)]
    if not eligible:
        return None
    return max(eligible) if side == "le" else min(eligible)


def select_condor(instruments, spot):
    """Choose the four legs of one iron condor, or None if the chain is thin.

    Returns dict with expiry and leg symbols/strikes:
    long_put < short_put < spot < short_call < long_call.
    """
    expiry = pick_expiry(instruments)
    if expiry is None:
        return None
    chain = [i for i in instruments if i["expiration"] == expiry
             and i.get("status") == "active" and not i.get("close_only")]
    puts = {float(i["strike"]): i["symbol"] for i in chain if i["option_type"] == "put"}
    calls = {float(i["strike"]): i["symbol"] for i in chain if i["option_type"] == "call"}
    width = spot * WING_FRACTION
    short_put = _nearest(sorted(puts), spot * (1 - SHORT_DISTANCE), "le")
    short_call = _nearest(sorted(calls), spot * (1 + SHORT_DISTANCE), "ge")
    if short_put is None or short_call is None:
        return None
    # Wings: strike closest to the target width (not beyond it), so a
    # coarse strike grid does not inflate the defined-risk cap.
    long_put = min((k for k in puts if k < short_put),
                   key=lambda k: abs(k - (short_put - width)), default=None)
    long_call = min((k for k in calls if k > short_call),
                    key=lambda k: abs(k - (short_call + width)), default=None)
    if long_put is None or long_call is None or long_put >= short_put or long_call <= short_call:
        return None
    legs = [
        {"role": "long_put", "symbol": puts[long_put], "strike": long_put, "open_side": "buy"},
        {"role": "long_call", "symbol": calls[long_call], "strike": long_call, "open_side": "buy"},
        {"role": "short_put", "symbol": puts[short_put], "strike": short_put, "open_side": "sell"},
        {"role": "short_call", "symbol": calls[short_call], "strike": short_call, "open_side": "sell"},
    ]
    max_loss_per_contract = max(short_put - long_put, long_call - short_call) * 100.0
    return {"expiry": expiry, "spot_at_entry": spot, "legs": legs,
            "max_loss_per_contract": max_loss_per_contract}


class Bot:
    def __init__(self):
        self.api_key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        self.dry_run = os.environ.get("DRY_RUN") == "1"
        self.state_path = Path(os.environ.get("STATE_FILE", "bot-state.json"))
        self.state = self._load_state()

    def _load_state(self):
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {"seq": int(time.time()), "condors": [], "start_equity": None,
                "closed_all": False}

    def save_state(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2))
        tmp.replace(self.state_path)

    def account(self):
        return http_json(f"{API}/v1/account",
                         headers={"Authorization": f"Bearer {self.api_key}"})

    def positions(self):
        doc = http_json(f"{API}/v1/positions",
                        headers={"Authorization": f"Bearer {self.api_key}"})
        return {p["symbol"]: p for p in doc.get("items", [])}

    def place_order(self, symbol, side, qty):
        self.state["seq"] += 1
        client_order_id = f"mf1.{self.commit8}.{self.state['seq']}"
        payload = {"client_order_id": client_order_id, "symbol": symbol,
                   "asset_class": "option", "side": side, "type": "market",
                   "qty": str(qty), "time_in_force": "day"}
        self.save_state()  # persist seq before sending: never reuse an id
        if self.dry_run:
            print(f"DRY {side} {qty} {symbol} id={client_order_id}")
            return {"order": {"status": "dry_run"}}
        result = http_json(f"{API}/v1/orders", payload,
                           {"Authorization": f"Bearer {self.api_key}"})
        status = result.get("order", {}).get("status", "?")
        print(f"{side} {qty} {symbol} id={client_order_id} status={status}", flush=True)
        return result

    # -- opening ---------------------------------------------------------
    def open_condors(self, equity):
        planned_loss = 0.0
        for underlying, contracts in PLAN:
            if any(c["underlying"] == underlying for c in self.state["condors"]):
                continue
            spot = spot_price(underlying)
            instruments = list_option_instruments(self.api_key, underlying)
            condor = select_condor(instruments, spot)
            if condor is None:
                print(f"{underlying}: no usable chain at spot {spot:.2f}", flush=True)
                continue
            loss = condor["max_loss_per_contract"] * contracts
            if planned_loss + loss > equity * MAX_LOSS_FRACTION:
                contracts = max(1, int((equity * MAX_LOSS_FRACTION - planned_loss)
                                       // condor["max_loss_per_contract"]))
                loss = condor["max_loss_per_contract"] * contracts
            planned_loss += loss
            condor.update({"underlying": underlying, "contracts": contracts,
                           "opened_legs": [], "closed_legs": []})
            self.state["condors"].append(condor)
            self.save_state()
            print(f"{underlying} spot {spot:.2f} expiry {condor['expiry']} "
                  f"x{contracts} max_loss ${loss:.0f}", flush=True)
        self.complete_open_legs()

    def complete_open_legs(self):
        """Send any opening leg not yet confirmed; wings before shorts."""
        held = self.positions()
        for condor in self.state["condors"]:
            for leg in condor["legs"]:
                if leg["role"] in condor["opened_legs"]:
                    continue
                qty = condor["contracts"]
                pos = held.get(leg["symbol"])
                have = float(pos["qty"]) if pos else 0.0
                want = qty if leg["open_side"] == "buy" else -qty
                if have == want:
                    condor["opened_legs"].append(leg["role"])
                    continue
                try:
                    self.place_order(leg["symbol"], leg["open_side"], qty)
                    condor["opened_legs"].append(leg["role"])
                except Exception as exc:
                    print(f"open leg refused {leg['symbol']}: {exc}", flush=True)
                self.save_state()

    # -- closing ---------------------------------------------------------
    def close_legs(self, condor, roles):
        held = self.positions()
        # Buy back shorts first, then sell the wings.
        ordered = sorted(roles, key=lambda r: 0 if r.startswith("short") else 1)
        for role in ordered:
            if role in condor["closed_legs"]:
                continue
            leg = next(l for l in condor["legs"] if l["role"] == role)
            pos = held.get(leg["symbol"])
            have = float(pos["qty"]) if pos else 0.0
            if have == 0:
                condor["closed_legs"].append(role)
                continue
            side = "buy" if have < 0 else "sell"
            try:
                self.place_order(leg["symbol"], side, int(abs(have)))
                condor["closed_legs"].append(role)
            except Exception as exc:
                print(f"close leg refused {leg['symbol']}: {exc}", flush=True)
            self.save_state()

    def close_all(self, reason):
        print(f"closing all: {reason}", flush=True)
        for condor in self.state["condors"]:
            self.close_legs(condor, [l["role"] for l in condor["legs"]])
        if all(len(c["closed_legs"]) == 4 for c in self.state["condors"]):
            self.state["closed_all"] = True
            self.save_state()

    # -- one cycle -------------------------------------------------------
    def cycle(self, now=None):
        now_et = (now or datetime.now(timezone.utc)).astimezone(ET)
        account = self.account()
        equity = float(account["equity"])
        if self.state["start_equity"] is None:
            self.state["start_equity"] = equity
            self.save_state()
        stamp = now_et.strftime("%Y-%m-%d %H:%M ET")
        print(f"[{stamp}] equity ${equity:,.2f} condors={len(self.state['condors'])} "
              f"closed_all={self.state['closed_all']}", flush=True)
        if self.state["closed_all"]:
            return
        weekday = now_et.weekday() < 5
        minutes = now_et.hour * 60 + now_et.minute
        in_session = weekday and 9 * 60 + 30 <= minutes < 16 * 60
        if not in_session:
            return
        # Final afternoon: lock in whatever theta paid us.
        if now_et.strftime("%Y-%m-%d") >= RACE_END_DATE and minutes >= 15 * 60:
            self.close_all("final session afternoon")
            return
        if equity < self.state["start_equity"] * EQUITY_STOP_FRACTION:
            self.close_all(f"equity stop {equity:.2f}")
            return
        if len(self.state["condors"]) < len(PLAN) and minutes >= 10 * 60:
            self.open_condors(equity)
        elif self.state["condors"]:
            self.complete_open_legs()
        # Breach check: spot through a short strike closes that side.
        for condor in self.state["condors"]:
            if len(condor["closed_legs"]) == 4:
                continue
            try:
                spot = spot_price(condor["underlying"])
            except Exception as exc:
                print(f"spot check failed {condor['underlying']}: {exc}", flush=True)
                continue
            strikes = {l["role"]: l["strike"] for l in condor["legs"]}
            if spot <= strikes["short_put"]:
                print(f"{condor['underlying']} spot {spot:.2f} through short put "
                      f"{strikes['short_put']}", flush=True)
                self.close_legs(condor, ["short_put", "long_put"])
            elif spot >= strikes["short_call"]:
                print(f"{condor['underlying']} spot {spot:.2f} through short call "
                      f"{strikes['short_call']}", flush=True)
                self.close_legs(condor, ["short_call", "long_call"])


def main():
    bot = Bot()
    interval = int(os.environ.get("POLL_INTERVAL_SEC", "1800"))
    while True:
        try:
            bot.cycle()
        except Exception as exc:
            print(f"cycle error: {exc}", file=sys.stderr, flush=True)
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
