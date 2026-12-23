#!/usr/bin/env python3
"""make.fun entrypoint: stage PREDICTED.json at /output/PREDICTED.json.

Revision (second authoring pass): the grader sandbox mounts the repo at
/bot and runs offline without secrets, so this program now

- looks for PREDICTED.json at $PREDICTED_SOURCE, then /bot/PREDICTED.json,
  then next to this file (local runs);
- validates the bind-by-receipt payload before staging: handle shape,
  the mf1: nonce format, the exact resting BTC-USD limit order the
  bounty requires, and that order and receipt agree on agent, order and
  client_order_id;
- refuses to stage anything that looks like a leaked API key;
- writes canonical JSON atomically and verifies the staged bytes by
  SHA-256, so the grader never sees a partial or altered file.

A payload whose order/receipt are still null (bind not placed yet) is
staged with a loud warning so local tests keep working, but it is NOT
submittable; set REQUIRE_BIND=1 to make that a hard failure instead.
The live bot itself is bot.py, run separately during the race window.
"""

import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")

HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,39}$")
NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")
SECRET_RE = re.compile(r"ct_sk_[A-Za-z0-9_-]{8,}|\"api_key\"\s*:")

# The one resting order the bounty prescribes for bind-by-receipt: far
# below touch on BTC-USD so it never fills and out_of_class_fills is 0.
EXPECTED_ORDER = {
    "symbol": "BTC-USD",
    "asset_class": "crypto",
    "side": "buy",
    "type": "limit",
    "qty": "0.0001",
    "limit_price": "1",
    "time_in_force": "gtc",
    "status": "accepted",
    "filled_qty": "0",
}


def find_source():
    candidates = [
        os.environ.get("PREDICTED_SOURCE", ""),
        "/bot/PREDICTED.json",
        os.path.join(HERE, "PREDICTED.json"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    sys.exit("PREDICTED.json not found (looked in $PREDICTED_SOURCE, "
             "/bot/PREDICTED.json, and next to main.py)")


def validate(payload, raw_text):
    if SECRET_RE.search(raw_text):
        sys.exit("PREDICTED.json looks like it contains an API key; "
                 "remove it before staging or committing")
    if not isinstance(payload, dict) or not payload:
        sys.exit("PREDICTED.json must be a non-empty JSON object")
    handle = payload.get("handle")
    if not isinstance(handle, str) or not HANDLE_RE.match(handle):
        sys.exit(f"handle {handle!r} is not a valid predicted.gg handle")
    order, receipt = payload.get("order"), payload.get("receipt")
    if order is None and receipt is None:
        message = ("bind-by-receipt not placed yet: order/receipt are "
                   "null, this file is NOT submittable")
        if os.environ.get("REQUIRE_BIND") == "1":
            sys.exit(message)
        print(f"warning: {message}", file=sys.stderr)
        return
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        sys.exit("order and receipt must both be objects once bound")
    for field, expected in EXPECTED_ORDER.items():
        if str(order.get(field)) != expected:
            sys.exit(f"bind order {field}={order.get(field)!r}, "
                     f"expected {expected!r}")
    nonce = order.get("client_order_id", "")
    if not NONCE_RE.match(str(nonce)):
        sys.exit(f"client_order_id {nonce!r} is not an mf1: bind nonce")
    for field in ("agent_id", "order_id", "client_order_id"):
        order_value = order.get("id" if field == "order_id" else field)
        if receipt.get(field) != order_value:
            sys.exit(f"receipt {field} does not match the bind order")
    if not str(order.get("agent_id", "")).startswith("agt_"):
        sys.exit("bind order agent_id must be the agt_... agent id")


def main():
    source = find_source()
    with open(source, encoding="utf-8") as fh:
        raw_text = fh.read()
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        sys.exit(f"PREDICTED.json is not valid JSON: {exc}")
    validate(payload, raw_text)
    canonical = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    dest = os.path.join(OUTPUT_DIR, "PREDICTED.json")
    tmp = dest + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(canonical)
    os.replace(tmp, dest)  # atomic: grader never sees a partial file
    with open(dest, "rb") as fh:
        staged = fh.read()
    digest = hashlib.sha256(staged).hexdigest()
    if staged != canonical:
        sys.exit("staged PREDICTED.json failed SHA-256 verification")
    print(f"staged {dest} ({len(staged)} bytes, sha256 {digest}) "
          f"for handle {payload['handle']}")


if __name__ == "__main__":
    main()
