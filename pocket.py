"""Adaptateur Pocket Option (BinaryOptionsToolsV2). Toute la lib est isolée ici."""
import asyncio
import logging
import time
from datetime import datetime

log = logging.getLogger("pocket")

try:
    from BinaryOptionsToolsV2.pocketoption import PocketOptionAsync
except Exception:  # lib absente : le bot démarre quand même
    PocketOptionAsync = None


def _ts(v):
    if isinstance(v, datetime):
        t = v.timestamp()
    else:
        try:
            t = float(v)
        except (TypeError, ValueError):
            t = datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    return t / 1000.0 if t > 1e11 else t  # millisecondes -> secondes


class PocketClient:
    def __init__(self, ssid):
        self.ssid = ssid
        self.api = None
        self.offset = None  # décalage horaire détecté entre les bougies de Pocket et l'heure du serveur

    @property
    def connected(self):
        return self.api is not None

    async def _open(self):
        if PocketOptionAsync is None:
            raise RuntimeError("BinaryOptionsToolsV2 n'est pas installé")
        self.api = PocketOptionAsync(self.ssid)
        await asyncio.sleep(5)

    async def connect(self):
        await self._open()
        try:
            await asyncio.wait_for(self.api.balance(), 25)
        except asyncio.TimeoutError:
            self.api = None
            raise RuntimeError("Pocket Option ne répond pas : SSID invalide ou expiré, ou connexion bloquée depuis le serveur")

    async def _raw(self, asset, count):
        try:
            return await asyncio.wait_for(self.api.get_candles(asset, 60, count * 60), 25)
        except asyncio.TimeoutError:
            adv = getattr(self.api, "get_candles_advanced", None)
            if adv is None:
                raise
            end, out = int(time.time()), []  # repli : historique demandé par blocs d'1 h
            for i in range(max(1, -(-count // 60))):
                out += await asyncio.wait_for(adv(asset, 60, end - i * 3600, 3600), 25)
            return out

    @staticmethod
    def _t(c):
        return _ts(c.get("time", c.get("timestamp")))

    async def candles(self, asset, count=180):
        raw = await self._raw(asset, count)
        if self.offset is None and raw:
            diff = max(self._t(c) for c in raw) - time.time()  # la bougie en cours ne peut pas être dans le futur
            self.offset = round(diff / 900) * 900 if diff > 450 else round(diff / 60) * 60 if diff > 90 else 0
            if self.offset:
                log.warning("décalage horaire des bougies détecté : %ss", self.offset)
        off = self.offset or 0
        out = {}
        for c in raw:
            t = int(self._t(c) - off) // 60 * 60
            out[t] = {"t": t, "o": float(c["open"]), "h": float(c["high"]),
                      "l": float(c["low"]), "c": float(c["close"])}
        return [out[k] for k in sorted(out)]

    async def diagnose(self):
        import config as C
        ss = (self.ssid or "").strip()
        lines = [f"SSID : {len(ss)} caractères · format complet 42[\"auth\"… : {'OUI' if ss.startswith('42[' + chr(34) + 'auth') else 'NON'} · démo : {'OUI' if C.SSID_IS_DEMO else 'NON/inconnu'}"]

        async def step(name, coro, t=30):
            t0 = time.time()
            try:
                r = await asyncio.wait_for(coro, t)
                lines.append(f"✅ {name} : {time.time() - t0:.1f}s → {str(r)[:50]}")
            except Exception as e:
                lines.append(f"❌ {name} : {type(e).__name__} {str(e)[:80] or '(délai dépassé)'} après {time.time() - t0:.0f}s")

        async def n(c):
            return f"{len(await c)} bougies"

        if not self.connected:
            await step("ouverture", self._open())
        if not self.connected:
            return "\n".join(lines)
        await step("solde", self.api.balance())
        await step("payout EURUSD_otc", self.api.payout("EURUSD_otc"))
        await step("bougies 1 h", n(self.api.get_candles("EURUSD_otc", 60, 3600)))
        await step("bougies 3 h", n(self.api.get_candles("EURUSD_otc", 60, 10800)))
        await step("bougies 3 h (repli)", n(self._raw("EURUSD_otc", 180)))
        try:
            raw = await asyncio.wait_for(self.api.get_candles("EURUSD_otc", 60, 3600), 30)
            ts = [self._t(c) for c in raw]
            lines.append(f"dernière bougie brute : {str(raw[-1])[:150]}")
            lines.append(f"première : {str(raw[0])[:110]}")
            lines.append(f"heure du serveur : {time.time():.0f} · bougie la plus récente : {max(ts):.0f} · écart : {max(ts) - time.time():+.0f}s · décalage appliqué : {self.offset}")
        except Exception as e:
            lines.append(f"❌ lecture brute : {type(e).__name__} {str(e)[:80]}")
        return "\n".join(lines)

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
