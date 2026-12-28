"""Bind the predicted.gg agent to the make.fun entry by signed receipt.

Places one far-below-touch resting limit buy on BTC-USD (24/7, never
fills, so it opens no position and adds no fill) whose client_order_id
is the deterministic bind nonce for predicted-options-all-week-01, then
writes PREDICTED.json at the repository root.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Optional: CT_API_URL, COMPETITION_SLUG.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

from bot import http_json

SLUG = "predicted-options-all-week-01"


def bind_nonce(slug, account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def main():
    slug = os.environ.get("COMPETITION_SLUG", SLUG)
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    base = os.environ.get("CT_API_URL", "https://api.predicted.gg").rstrip("/")
    nonce = bind_nonce(slug, account_id, agent_id)
    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    accepted = http_json(base + "/v1/orders", payload,
                         {"Authorization": f"Bearer {os.environ['CT_API_KEY']}"})
    out = Path(__file__).with_name("PREDICTED.json")
    out.write_text(json.dumps(
        {"handle": handle, "order": accepted["order"], "receipt": accepted["receipt"]},
        indent=2) + "\n")
    print(f"bound @{handle} nonce={nonce} order={accepted['receipt'].get('order_id')}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyError as exc:
        print(f"missing environment variable {exc}", file=sys.stderr)
        raise SystemExit(2)
