"""Auto-trade réservé aux IDs de AUTO_USERS. Chaque utilisateur a son propre SSID (chiffré sur disque)."""
import asyncio
import base64
import hashlib
import logging
from cryptography.fernet import Fernet
import config as C
from pocket import PocketClient
from storage import load, save
from utils import sleep_until

log = logging.getLogger("auto")
_f = Fernet(base64.urlsafe_b64encode(hashlib.sha256(C.SECRET_KEY.encode()).digest()))
DEFAULTS = {"enabled": False, "amount": 1.0, "mg": 2, "mult": 2.0, "stop": 0.0}


class AutoTrader:
    def __init__(self, bot):
        self.bot = bot
        self.users = load("users.json", {})
        self.clients = {}
        self.pnl = {}
        self.halted = set()

    def allowed(self, uid):
        return uid in C.AUTO_USERS

    def get(self, uid):
        u = dict(DEFAULTS)
        u.update(self.users.get(str(uid), {}))
        return u

    def update(self, uid, **kw):
        u = self.users.setdefault(str(uid), {})
        u.update(kw)
        save("users.json", self.users)

    def set_ssid(self, uid, ssid):
        self.update(uid, ssid=_f.encrypt(ssid.encode()).decode())
        self.clients.pop(uid, None)

    def _ssid(self, uid):
        raw = self.users.get(str(uid), {}).get("ssid")
        return _f.decrypt(raw.encode()).decode() if raw else None

    async def _client(self, uid):
        cli = self.clients.get(uid)
        if cli is None or not cli.connected:
            cli = PocketClient(self._ssid(uid))
            await cli.connect()
            self.clients[uid] = cli
        return cli

    def session_begin(self):
        self.pnl, self.halted = {}, set()

    def _eligible(self, k):
        out = []
        for uid in C.AUTO_USERS:
            u = self.get(uid)
            if u["enabled"] and self.users.get(str(uid), {}).get("ssid") and k <= u["mg"] and uid not in self.halted:
                out.append(uid)
        return out

    async def stage(self, sig, k, start):
        """Lancé par le moteur quand l'étape k du signal est encore en jeu."""
        elig = self._eligible(k)
        if not elig:
            return
        await sleep_until(start)
        await asyncio.gather(*[self._trade(uid, sig, k) for uid in elig])

    async def _trade(self, uid, sig, k):
        u = self.get(uid)
        amount = round(u["amount"] * (u["mult"] ** k), 2)
        try:
            cli = await self._client(uid)
            tid = await cli.trade(sig.asset, sig.direction, amount)
            res, profit = await cli.result(tid)
        except BaseException as e:
            if isinstance(e, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                raise
            log.exception("trade %s", uid)
            await self.bot.send_message(uid, f"⚠️ SIGNAL{sig.n} : trade impossible ({e})")
            return
        if C.DEBUG_RESULTS and uid == C.ADMIN_ID:
            try:
                await self.bot.send_message(uid, f"🔎 SIGNAL{sig.n} étape {k} · trade réel Pocket : {res} ({profit})")
            except Exception:
                pass
        delta = (profit or 0.0) if res == "win" else (-amount if res == "loss" else 0.0)
        self.pnl[uid] = self.pnl.get(uid, 0.0) + delta
        if u["stop"] > 0 and self.pnl[uid] <= -u["stop"]:
            self.halted.add(uid)
            await self.bot.send_message(uid, f"🛑 STOP atteint ({self.pnl[uid]:+.2f}). Auto-trade suspendu jusqu'à la prochaine session.")

    async def session_end(self):
        for uid, p in self.pnl.items():
            try:
                bal = await (await self._client(uid)).balance()
                extra = f"\n💰 SOLDE : {bal}"
            except Exception:
                extra = ""
            await self.bot.send_message(uid, f"🏆 AUTO-TRADE — SESSION TERMINÉE\n🎯 RÉSULTAT : {p:+.2f}{extra}")
