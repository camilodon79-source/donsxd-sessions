from __future__ import annotations
import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
import config as C
import messages as M
from analysis import analyse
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

    @property
    def running(self):
        return self.task is not None and not self.task.done()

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

    # ------------------------------------------------------------------ session
    async def _session(self, label):
        results, n = [], 0
        deadline = now() + timedelta(minutes=C.SESSION_MAX_MIN)
        last_ok = now()
        self.auto.session_begin()
        try:
            await self._connect()
            while n < C.SIGNALS_PER_SESSION and now() < deadline:
                await sleep_until(self._next_scan())
                waited = (now() - last_ok).total_seconds() / 60
                thr = max(C.MIN_SCORE_FLOOR, C.MIN_SCORE - 5 * int(waited))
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
                    if now() - last_ok >= timedelta(minutes=C.NO_SIGNAL_TIMEOUT_MIN):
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
        except Exception:
            log.exception("session")
            await self._warn("Erreur dans la session (voir logs Render)", force=True)
        finally:
            if results:
                await self.bot.send_message(self.target, M.bilan_text(label, results), parse_mode="HTML")
                await self.auto.session_end()

    @staticmethod
    def _next_scan():
        t = now()
        s = t.replace(second=2, microsecond=0)
        return s if t < s else s + timedelta(minutes=1)

    async def _connect(self, force=False):
        if force or not self.pocket.connected:
            await asyncio.wait_for(self.pocket.connect(), 40)

    async def _scan_all(self):
        sem = asyncio.Semaphore(4)
        res = {}

        async def one(asset):
            async with sem:
                try:
                    if C.MIN_PAYOUT:
                        p = await self.pocket.payout(asset)
                        if p is not None and p < C.MIN_PAYOUT:
                            res[asset] = ({"ok": False, "score": 0, "direction": None, "conf": [f"payout {p:.0f} %"]}, None)
                            return
                    cs = await self.pocket.candles(asset, C.CANDLES)
                    cs = [c for c in cs if c["t"] + 60 <= time.time()]
                    res[asset] = (analyse(cs), None)
                except Exception as e:
                    res[asset] = (None, f"{type(e).__name__}: {e}")

        await asyncio.gather(*[one(a) for a in C.PAIRS])
        return res

    async def _find(self, thr):
        res = await self._scan_all()
        errs = [e for _, e in res.values() if e]
        if len(errs) == len(C.PAIRS):
            raise RuntimeError(errs[0])
        good = [dict(r, asset=a) for a, (r, e) in res.items() if r and r["ok"] and r["score"] >= thr]
        return max(good, key=lambda r: r["score"]) if good else None

    async def scan_report(self):
        await self._connect()
        res = await self._scan_all()
        rows = sorted(res.items(), key=lambda kv: -(kv[1][0]["score"] if kv[1][0] else -1))
        errs = sum(1 for _, e in res.values() if e)
        lines = [f"SCAN · seuil {C.MIN_SCORE} (plancher {C.MIN_SCORE_FLOOR}) · erreurs : {errs}/{len(rows)}"]
        for a, (r, e) in rows[:10]:
            if e:
                lines.append(f"{C.display_name(a)} : ERREUR {e[:80]}")
            else:
                lines.append(f"{C.display_name(a)} : {r['score']}/100 {'✅' if r['ok'] else '·'} {r['direction'] or ''} {'/'.join(r['conf'])[:40]}")
        return "\n".join(lines)

    async def _warn(self, text, force=False):
        t = time.time()
        if force or t - getattr(self, "_last_warn", 0) > 300:
            self._last_warn = t
            try:
                await self.bot.send_message(C.ADMIN_ID, "⚠️ " + text)
            except Exception:
                pass

    # ------------------------------------------------------------------ signal
    async def _run_signal(self, n, cand, label):
        t = now()
        entry = t.replace(second=0, microsecond=0) + timedelta(minutes=1)
        if (entry - t).total_seconds() < 30:
            entry += timedelta(minutes=1)
        sig = Signal(n, cand["asset"], cand["direction"], entry, cand["score"], cand["conf"])
        step = timedelta(minutes=C.MG_STEP_MINUTES)
        mg_times = [entry + step * (i + 1) for i in range(C.MG_COUNT)]
        m = await self.bot.send_message(
            self.target, M.signal_text(n, sig.asset, entry, sig.direction, mg_times), parse_mode="HTML")
        sig.msg_id = m.message_id
        log.info("SIGNAL%d %s %s score=%s %s", n, sig.asset, sig.direction, sig.score, sig.conf)

        stage = -1
        for k in range(C.MG_COUNT + 1):
            start = entry + step * k
            asyncio.create_task(self.auto.stage(sig, k, start))
            if await self._candle_won(sig.asset, start, sig.direction):
                stage = k
                break
        # silence tant que ça n'a pas gagné ; message seulement sur victoire ou perte totale
        await self.bot.send_message(
            self.target, M.result_text(n, stage), parse_mode="HTML", reply_to_message_id=sig.msg_id)
        self.records.append({"day": now().strftime("%Y-%m-%d"), "n": n, "asset": sig.asset,
                             "dir": sig.direction, "stage": stage, "score": sig.score})
        save("stats.json", self.records[-2000:])
        return stage

    async def _candle_won(self, asset, start, direction):
        await sleep_until(start + timedelta(seconds=62))
        ts = int(start.timestamp())
        for _ in range(8):
            try:
                for c in await self.pocket.candles(asset, 10):
                    if c["t"] == ts:
                        return c["c"] != c["o"] and (c["c"] > c["o"]) == (direction == "call")
            except Exception:
                log.exception("candle_won")
            await asyncio.sleep(3)
        log.warning("bougie %s introuvable, comptée perdue", ts)
        return False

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
