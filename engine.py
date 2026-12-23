from __future__ import annotations
import asyncio
import io
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
import config as C
import messages as M
from analysis import analyse
from memory import Memory
from storage import load, save
from utils import now, sleep_until

log = logging.getLogger("engine")


@dataclass
class Signal:
    n: int
    asset: str
    direction: str
    entry: datetime
    score: int = 0
    conf: list = field(default_factory=list)
    msg_id: int | None = None


class Engine:
    def __init__(self, bot, pocket, auto):
        self.bot, self.pocket, self.auto = bot, pocket, auto
        self.task = None
        self.target = C.CHANNEL_ID
        self.pending = None
        self.records = load("stats.json", [])
        self.mem = Memory()
        self.cool = {}

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    @property
    def use_trade(self):
        return C.RESULT_MODE == "trade" or (C.RESULT_MODE == "auto" and C.SSID_IS_DEMO)

    def start(self, label, test=False):
        if self.running:
            return False
        self.target = C.ADMIN_ID if test else C.CHANNEL_ID
        self.task = asyncio.create_task(self._session(label))
        return True

    def stop(self):
        if self.running:
            self.task.cancel()
            return True
        return False

    def restore(self, data):
        self.records = data.get("stats", [])
        save("stats.json", self.records)
        self.mem.restore(data.get("memoire", []))

    async def _backup(self):
        data = json.dumps({"stats": self.records, "memoire": self.mem.rows}, ensure_ascii=False).encode()
        try:
            await self.bot.send_document(
                C.ADMIN_ID, document=io.BytesIO(data), filename="donsxd-backup.json",
                caption="💾 Sauvegarde des stats et de la mémoire. Après un redéploiement, renvoie ce fichier avec la légende /restaurer")
        except Exception:
            log.exception("backup")

    # ------------------------------------------------------------------ session
    @staticmethod
    def _thr(since_min, elapsed_min):
        """Seuil de score : démarre à MIN_SCORE, baisse chaque minute sans signal, tombe au plancher si la session traîne."""
        if elapsed_min > C.SESSION_TARGET_MIN:
            return C.MIN_SCORE_FLOOR
        return max(C.MIN_SCORE_FLOOR, C.MIN_SCORE - C.SCORE_DECAY * since_min)

    async def _session(self, label):
        results, n = [], 0
        started = now()
        deadline = started + timedelta(minutes=C.SESSION_MAX_MIN)
        last_ok = started
        self.auto.session_begin()
        try:
            await self._connect()
            while n < C.SIGNALS_PER_SESSION and now() < deadline:
                await sleep_until(self._next_scan())
                since = (now() - last_ok).total_seconds() / 60
                elapsed = (now() - started).total_seconds() / 60
                thr = self._thr(since, elapsed)
                try:
                    cand = await self._find(thr)
                except Exception as e:
                    log.exception("scan")
                    await self._warn(f"Scan impossible : {type(e).__name__}: {e}")
                    await asyncio.sleep(5)
                    try:
                        await self._connect(force=True)
                    except Exception as e2:
                        await self._warn(f"Reconnexion impossible : {type(e2).__name__}: {e2}")
                    continue
                if not cand:
                    if since >= C.NO_SIGNAL_TIMEOUT_MIN:
                        choice = await self._ask_admin(n, label)
                        if choice == "stop":
                            break
                        if isinstance(choice, datetime):
                            deadline += max(timedelta(0), choice - now())
                            await sleep_until(choice)
                        last_ok = now()
                    continue
                n += 1
                results.append(await self._run_signal(n, cand, label))
                last_ok = now()
        except Exception as e:
            log.exception("session")
            await self._warn(f"Erreur dans la session : {type(e).__name__}: {e}", force=True)
        finally:
            if results:
                await self.bot.send_message(self.target, M.bilan_text(label, results), parse_mode="HTML")
                await self.auto.session_end()
                await self._backup()

    @staticmethod
    def _next_scan():
        t = now()
        s = t.replace(second=2, microsecond=0)
        return s if t < s else s + timedelta(minutes=1)

    async def _connect(self, force=False):
        if force or not self.pocket.connected:
            await asyncio.wait_for(self.pocket.connect(), 40)

    # ------------------------------------------------------------------ scan
    async def _scan_all(self):
        """1) payout de toutes les paires (rapide)  2) bougies des meilleures seulement, une par une."""
        res, pays = {}, {}
        for a in C.PAIRS:
            try:
                pays[a] = await self.pocket.payout(a)
            except Exception:
                pays[a] = None
        ok = [a for a in C.PAIRS if pays[a] is None or pays[a] >= C.MIN_PAYOUT]
        ok.sort(key=lambda a: -(pays[a] or 0))
        top = ok[:getattr(C, "SCAN_TOP", 6)]
        for a in C.PAIRS:
            if a not in top:
                p = pays[a]
                why = f"payout {p:.0f} % trop bas" if p is not None and p < C.MIN_PAYOUT else "hors des meilleurs payouts"
                res[a] = ({"ok": False, "score": 0, "edge": 0, "confl": 0, "direction": None, "conf": [why]}, None)
        sem = asyncio.Semaphore(1)  # la lib Pocket s'embrouille si les demandes sont simultanées

        async def one(asset):
            async with sem:
                try:
                    cs = await self.pocket.candles(asset, C.CANDLES)
                    cs = [c for c in cs if c["t"] + 60 <= time.time()]
                    res[asset] = (analyse(cs), None)
                except Exception as e:
                    res[asset] = (None, f"{type(e).__name__}: {str(e) or 'délai dépassé'}")

        await asyncio.gather(*[one(a) for a in top])
        return res

    async def _find(self, thr):
        res = await self._scan_all()
        errs = [e for _, e in res.values() if e]
        if len(errs) == len(C.PAIRS):
            raise RuntimeError(errs[0])
        t = now()
        good = []
        for a, (r, e) in res.items():
            if not r or not r["ok"] or r["confl"] < C.MIN_CONFLUENCE or r["edge"] < C.MIN_EDGE:
                continue
            if self.cool.get(a, t) > t or self.mem.blocked(a):
                continue
            adj = r["score"] + self.mem.bonus(a, r)
            if adj >= thr:
                good.append(dict(r, asset=a, adj=adj))
        return max(good, key=lambda r: r["adj"]) if good else None

    async def scan_report(self):
        await self._connect()
        t0 = time.time()
        res = await self._scan_all()
        dur = time.time() - t0
        rows = sorted(res.items(), key=lambda kv: -(kv[1][0]["score"] if kv[1][0] else -1))
        errs = sum(1 for _, e in res.values() if e)
        lines = [f"SCAN · seuil {C.MIN_SCORE} → {C.MIN_SCORE_FLOOR} · confluence ≥ {C.MIN_CONFLUENCE} · erreurs : {errs}/{len(rows)} · durée {dur:.0f}s"]
        for a, (r, e) in rows[:10]:
            if e:
                lines.append(f"{C.display_name(a)} : ERREUR {e[:80]}")
            else:
                d = {"call": "ACHAT", "put": "VENTE"}.get(r["direction"], "")
                lines.append(f"{C.display_name(a)} : {r['score']}/100 · conf {r['confl']} · écart {r['edge']} {d} {'/'.join(r['conf'])[:40]}")
        return "\n".join(lines)

    async def _warn(self, text, force=False):
        t = time.time()
        if force or t - getattr(self, "_last_warn", 0) > 300:
            self._last_warn = t
            try:
                await self.bot.send_message(C.ADMIN_ID, "⚠️ " + text)
            except Exception:
                pass

    async def _dbg(self, text):
        if C.DEBUG_RESULTS:
            try:
                await self.bot.send_message(C.ADMIN_ID, "🔎 " + text)
            except Exception:
                pass

    # ------------------------------------------------------------------ signal
    async def _run_signal(self, n, cand, label):
        t = now()
        entry = t.replace(second=0, microsecond=0) + timedelta(minutes=1)
        if (entry - t).total_seconds() < 25:
            entry += timedelta(minutes=1)
        sig = Signal(n, cand["asset"], cand["direction"], entry, cand["score"], cand["conf"])
        step = timedelta(minutes=C.MG_STEP_MINUTES)
        mg_times = [entry + step * (i + 1) for i in range(C.MG_COUNT)]
        m = await self.bot.send_message(
            self.target, M.signal_text(n, sig.asset, entry, sig.direction, mg_times), parse_mode="HTML")
        sig.msg_id = m.message_id
        await self._dbg(f"SIGNAL{n} annoncé à {now().strftime('%Hh%M:%S')} pour {M.hhmm(entry)} · score {sig.score} "
                        f"(ajusté {cand['adj']:.0f}) · {'/'.join(sig.conf)}")

        stage = -1
        for k in range(C.MG_COUNT + 1):
            start = entry + step * k
            asyncio.create_task(self.auto.stage(sig, k, start))
            won, info = await (self._trade_won if self.use_trade else self._candle_won)(sig.asset, start, sig.direction)
            await self._dbg(f"SIGNAL{n} étape {k} (attendue {M.hhmm(start)}) · {C.display_name(sig.asset)} "
                            f"{'ACHAT' if sig.direction == 'call' else 'VENTE'}\n{info} → {'GAGNÉ' if won else 'perdu'}")
            if won:
                stage = k
                break
        # silence tant que ça n'a pas gagné ; message seulement sur victoire ou perte totale
        await self.bot.send_message(
            self.target, M.result_text(n, stage), parse_mode="HTML", reply_to_message_id=sig.msg_id)
        self.records.append({"day": now().strftime("%Y-%m-%d"), "n": n, "asset": sig.asset,
                             "dir": sig.direction, "stage": stage, "score": sig.score})
        save("stats.json", self.records[-2000:])
        self.mem.add(sig.asset, sig.direction, sig.conf, stage)
        if stage != 0:  # paire mise au repos après un signal non direct
            self.cool[sig.asset] = now() + timedelta(minutes=30 if stage < 0 else 15)
        return stage

    async def _candle_won(self, asset, start, direction):
        """Lecture des bougies (moins fiable : Pocket compare le prix d'entrée exact, pas ouverture/clôture)."""
        await sleep_until(start + timedelta(seconds=62))
        ts = int(start.timestamp())
        for _ in range(8):
            try:
                for c in await self.pocket.candles(asset, 10):
                    if c["t"] == ts:
                        dt = datetime.fromtimestamp(c["t"], C.TZ)
                        info = f"bougie lue {M.hhmm(dt)} · ouverture {c['o']} · clôture {c['c']}"
                        return c["c"] != c["o"] and (c["c"] > c["o"]) == (direction == "call"), info
            except Exception:
                log.exception("candle_won")
            await asyncio.sleep(3)
        return False, "bougie introuvable"

    async def _trade_won(self, asset, start, direction):
        """Résultat lu sur un vrai trade de mise minimale (compte DÉMO) : la règle exacte de Pocket Option."""
        await sleep_until(start)
        try:
            tid = await self.pocket.trade(asset, direction, C.RESULT_STAKE)
            res, profit = await self.pocket.result(tid)
        except Exception as ex:
            log.exception("trade_won")
            won, info = await self._candle_won(asset, start, direction)
            return won, f"trade impossible ({type(ex).__name__}: {ex}) → lecture bougie : {info}"
        info = f"trade démo {C.RESULT_STAKE:g}$ : {res} ({profit})"
        if C.DEBUG_RESULTS:
            _, cinfo = await self._candle_won(asset, start, direction)
            info += f" | {cinfo}"
        return res == "win", info

    # ------------------------------------------------------------------ marché défavorable
    async def _ask_admin(self, n, label):
        t = now()
        latest = t.replace(hour=int(C.SESSION_LATEST[:2]), minute=int(C.SESSION_LATEST[3:]), second=0, microsecond=0)
        first = t.replace(second=0, microsecond=0) + timedelta(minutes=30 - t.minute % 30)
        if first - t < timedelta(minutes=10):
            first += timedelta(minutes=30)
        times = [x for x in (first + timedelta(minutes=30 * i) for i in range(4)) if x <= latest]
        rows = [[InlineKeyboardButton(f"⏰ {M.hhmm(x)}", callback_data=f"opt:{int(x.timestamp())}") for x in times[i:i + 2]]
                for i in range(0, len(times), 2)]
        rows.append([InlineKeyboardButton("⏳ Continuer", callback_data="opt:go"),
                     InlineKeyboardButton("🛑 Terminer", callback_data="opt:stop")])
        self.pending = asyncio.get_running_loop().create_future()
        await self.bot.send_message(
            C.ADMIN_ID,
            f"⚠️ <b>MARCHÉ PEU FAVORABLE</b>\nAucune bonne position depuis {C.NO_SIGNAL_TIMEOUT_MIN} min "
            f"(session {label} · {n}/{C.SIGNALS_PER_SESSION}).\nChoisis une heure pour reprendre :",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
        try:
            return await asyncio.wait_for(self.pending, 900)
        except asyncio.TimeoutError:
            return None
