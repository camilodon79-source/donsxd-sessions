"""Adaptateur Pocket Option (BinaryOptionsToolsV2). Toute la lib est isolée ici."""
import asyncio
import logging
from datetime import datetime

log = logging.getLogger("pocket")

try:
    from BinaryOptionsToolsV2.pocketoption import PocketOptionAsync
except Exception:  # lib absente : le bot démarre quand même
    PocketOptionAsync = None


def _ts(v):
    if isinstance(v, datetime):
        return v.timestamp()
    try:
        return float(v)
    except (TypeError, ValueError):
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


class PocketClient:
    def __init__(self, ssid):
        self.ssid = ssid
        self.api = None

    @property
    def connected(self):
        return self.api is not None

    async def connect(self):
        if PocketOptionAsync is None:
            raise RuntimeError("BinaryOptionsToolsV2 n'est pas installé")
        self.api = PocketOptionAsync(self.ssid)
        await asyncio.sleep(5)

    async def candles(self, asset, count=180):
        raw = await asyncio.wait_for(self.api.get_candles(asset, 60, count * 60), 20)
        out = {}
        for c in raw:
            t = int(_ts(c.get("time", c.get("timestamp")))) // 60 * 60
            out[t] = {"t": t, "o": float(c["open"]), "h": float(c["high"]),
                      "l": float(c["low"]), "c": float(c["close"])}
        return [out[k] for k in sorted(out)]

    async def payout(self, asset):
        try:
            p = await asyncio.wait_for(self.api.payout(asset), 10)
        except Exception:
            return None
        if p is None:
            return None
        p = float(p)
        return p * 100 if p <= 1.5 else p

    async def balance(self):
        return await self.api.balance()

    async def trade(self, asset, direction, amount):
        fn = self.api.buy if direction == "call" else self.api.sell
        res = await fn(asset=asset, amount=amount, time=60, check_win=False)
        return res[0] if isinstance(res, (tuple, list)) else res

    async def result(self, trade_id):
        r = await self.api.check_win(trade_id)
        if isinstance(r, dict):
            res = str(r.get("result", "")).lower()
            profit = r.get("profit")
        elif isinstance(r, (tuple, list)):
            profit, res = r[0], str(r[1]).lower()
        else:
            res, profit = str(r).lower(), None
        res = "win" if "win" in res else "loss" if "loss" in res or "lose" in res else "draw"
        try:
            profit = float(profit) if profit is not None else None
        except (TypeError, ValueError):
            profit = None
        return res, profit
