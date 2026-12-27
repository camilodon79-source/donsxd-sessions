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
from pocket import PocketClient
from storage import load, save
from utils import now, sleep_until

log = logging.getLogger("engine")
FATAL = (asyncio.CancelledError, KeyboardInterrupt, SystemExit)  # le reste (même une panique de la lib Rust) ne doit pas tuer le bot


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
        # données de fond : toutes les paires sont analysées en continu, une par une
        self.cache = {}      # paire -> {"ts", "r", "err"}
        self.pay = {}        # paire -> payout
        self._pay_ts = 0
        self.fail, self.bad = {}, {}
        self.windows = []    # (début, fin) en secondes epoch : moments critiques où le fond se met en pause
        self.clients = [pocket]
        self.bg_tasks, self.bg_until, self.gfail = [], 0, 0
        self.busy = set()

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

    async def announce(self, label, start_dt):
        """Message d'annonce avant la session + préchauffage des données."""
        self._ensure_bg(C.ANNOUNCE_MIN + 10)
        await self.bot.send_message(C.CHANNEL_ID, M.announce_text(label, C.ANNOUNCE_MIN, start_dt), parse_mode="HTML")

    # ------------------------------------------------------------------ données de fond
    def _ensure_bg(self, minutes):
        """Lance les lecteurs de fond : un par connexion Pocket Option (POCKET_CONNECTIONS)."""
        self.bg_until = max(self.bg_until, time.time() + minutes * 60)
        while len(self.clients) < max(1, min(4, C.POCKET_CONNECTIONS)):
            self.clients.append(PocketClient(C.SSID))
        self.bg_tasks = [t for t in self.bg_tasks if not t.done()]
        running = {getattr(t, "idx", None) for t in self.bg_tasks}
        for idx in range(len(self.clients)):
            if idx not in running:
                t = asyncio.create_task(self._bg(idx))
                t.idx = idx
                self.bg_tasks.append(t)

    def _blocked_until(self):
        """Si un moment critique (envoi, trade, lecture) approche, le fond attend (une lecture dure jusqu'à ~10 s)."""
        t = time.time()
        self.windows = [w for w in self.windows if w[1] > t]
        ends = [b for a, b in self.windows if t >= a - 11]
        return max(ends) if ends else 0

    def _eligible(self, a):
        p = self.pay.get(a)
        return p is not None and p >= C.MIN_PAYOUT and self.bad.get(a, 0) < time.time()

    def _eligible(self, a):
        p = self.pay.get(a)
        return p is not None and p >= C.MIN_PAYOUT and self.bad.get(a, 0) < time.time()

    async def _read_payouts(self, cli):
        for a in C.PAIRS:
            try:
                self.pay[a] = await asyncio.wait_for(cli.payout(a), 10)
            except BaseException as ex:
                if isinstance(ex, FATAL):
                    raise
                self.pay[a] = None
        self._pay_ts = time.time()

    async def _fetch(self, a, timeout, cli=None):
        cs = await asyncio.wait_for((cli or self.pocket).candles(a, C.CANDLES), timeout)
        return analyse([c for c in cs if c["t"] + 60 <= time.time()])

    async def _refresh(self, a, timeout=30, cli=None):
        try:
            r = await self._fetch(a, timeout, cli)
        except BaseException as e:
            if isinstance(e, FATAL):
                raise
            self.fail[a] = self.fail.get(a, 0) + 1
            self.cache[a] = {"ts": time.time(), "r": (self.cache.get(a) or {}).get("r"),
                             "err": f"{type(e).__name__}: {str(e) or 'délai dépassé'}"}
            if self.fail[a] >= 3:  # paire qui ne répond pas : mise de côté 30 min
                self.bad[a], self.fail[a] = time.time() + 1800, 0
            raise RuntimeError(self.cache[a]["err"])
        self.fail[a] = 0
        self.cache[a] = {"ts": time.time(), "r": r, "err": None}
        return r

    async def _bg(self, idx=0):
        cli = self.clients[idx]
        gfail = 0
        await asyncio.sleep(idx * 2)  # les connexions démarrent l'une après l'autre
        while time.time() < self.bg_until:
            try:
                if not cli.connected:
                    await asyncio.wait_for(cli.connect(), 40)
                b = self._blocked_until()
                if b:
                    await asyncio.sleep(max(0.3, b - time.time() + 0.2))
                    continue
                if idx == 0 and time.time() - self._pay_ts > 60:
                    await self._read_payouts(cli)
                    continue
                assets = [a for a in C.PAIRS if self._eligible(a) and a not in self.busy]
                if not assets:
                    await asyncio.sleep(3)
                    if idx == 0:
                        self._pay_ts = 0
                    continue
                a = min(assets, key=lambda x: (self.cache.get(x) or {}).get("ts", 0))
                self.busy.add(a)
                try:
                    await self._refresh(a, cli=cli)
                finally:
                    self.busy.discard(a)
                gfail = 0
            except BaseException as e:
                if isinstance(e, FATAL):
                    raise
                gfail += 1
                log.warning("fond %s : %s", idx, e)
                if gfail >= 6:
                    gfail = 0
                    await self._warn(f"Connexion {idx + 1} : données indisponibles ({type(e).__name__}: {str(e)[:80] or 'délai dépassé'}), reconnexion…")
                    try:
                        await asyncio.wait_for(cli.connect(), 40)
                    except BaseException as e2:
                        if isinstance(e2, FATAL):
                            raise
                await asyncio.sleep(1)

    async def _connect(self, force=False):
        if force or not self.pocket.connected:
            await asyncio.wait_for(self.pocket.connect(), 40)

    async def _warmup(self):
        t_end = time.time() + 150
        while time.time() < t_end:
            el = [a for a in C.PAIRS if self._eligible(a)]
            done = [a for a in el if (self.cache.get(a) or {}).get("r")]
            if el and len(done) >= max(3, int(0.7 * len(el))):
                return
            await asyncio.sleep(3)

    # ------------------------------------------------------------------ choix du signal
    def _score(self, a, r):
        """Score ajusté par la mémoire, ou None si l'analyse ne passe pas les filtres."""
        if not r or not r["ok"] or r["confl"] < C.MIN_CONFLUENCE or r["edge"] < C.MIN_EDGE or r.get("committee", 99) < C.MIN_COMMITTEE:
            return None
        t = now()
        if self.cool.get(a, t) > t or self.mem.blocked(a):
            return None
        return r["score"] + self.mem.bonus(a, r)

    async def _confirm(self, thr, deadline):
        """Prend les meilleures candidates du fond et les RE-VÉRIFIE avec des bougies toutes fraîches."""
        t = time.time()
        pre = []
        for a, e in self.cache.items():
            r = e.get("r")
            if not r or not self._eligible(a) or t - e["ts"] > C.CACHE_MAX_AGE:
                continue
            s = self._score(a, r)
            if s is not None and s >= thr - 12:
                pre.append((s, a))
        pre.sort(reverse=True)
        for _, a in pre[:C.CONFIRM_TOP]:
            remain = deadline - time.time()
            if remain < 6:
                break
            try:
                r = await self._refresh(a, timeout=remain)
            except BaseException as ex:
                if isinstance(ex, FATAL):
                    raise
                continue
            s = self._score(a, r)
            if s is not None and s >= thr:
                return dict(r, asset=a, adj=s)
        return None

    @staticmethod
    def _thr(since_min, elapsed_min):
        """Seuil de score : démarre à MIN_SCORE, baisse chaque minute sans signal, tombe au plancher si la session traîne."""
        if elapsed_min > C.SESSION_TARGET_MIN:
            return C.MIN_SCORE_FLOOR
        return max(C.MIN_SCORE_FLOOR, C.MIN_SCORE - C.SCORE_DECAY * since_min)

    @staticmethod
    def _plan():
        """Prochaine heure d'entrée E et heure de début de la vérification fraîche."""
        need = timedelta(seconds=C.SIGNAL_LEAD + C.CONFIRM_BUDGET)
        t = now()
        e = t.replace(second=0, microsecond=0) + timedelta(minutes=1)
        while e - t < need:
            e += timedelta(minutes=1)
        return e, e - need

    # ------------------------------------------------------------------ session
    async def _session(self, label):
        results, n = [], 0
        started = now()
        deadline = started + timedelta(minutes=C.SESSION_MAX_MIN)
        last_ok = started
        self.auto.session_begin()
        try:
            await self._connect()
            self._ensure_bg(C.SESSION_MAX_MIN + 10)
            await self.bot.send_message(self.target, M.start_text(label), parse_mode="HTML")
            await self._warmup()
            while n < C.SIGNALS_PER_SESSION and now() < deadline:
                entry, begin = self._plan()
                send_at = entry - timedelta(seconds=C.SIGNAL_LEAD)
                self.windows.append((begin.timestamp(), send_at.timestamp()))
                await sleep_until(begin)
                since = (now() - last_ok).total_seconds() / 60
                elapsed = (now() - started).total_seconds() / 60
                cand = await self._confirm(self._thr(since, elapsed), send_at.timestamp() - 1)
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
                if now() > send_at + timedelta(seconds=5):  # la vérification a trop duré : on repart sur la minute suivante
                    continue
                await sleep_until(send_at)
                n += 1
                results.append(await self._run_signal(n, cand, label, entry))
                last_ok = now()
        except BaseException as e:
            if isinstance(e, FATAL):
                raise
            log.exception("session")
            await self._warn(f"Erreur dans la session : {type(e).__name__}: {e}", force=True)
        finally:
            self.bg_until = 0
            if results:
                await self.bot.send_message(self.target, M.bilan_text(label, results), parse_mode="HTML")
                await self.auto.session_end()
                await self._backup()

    # ------------------------------------------------------------------ rapport /scan (lit les données de fond)
    async def scan_report(self):
        self._ensure_bg(8)
        t_end = time.time() + 50
        while time.time() < t_end and sum(1 for e in self.cache.values() if e.get("r")) < 4:
            await asyncio.sleep(2)
        t = time.time()
        rows = sorted(((e["r"]["score"], a, e) for a, e in self.cache.items() if e.get("r")), key=lambda x: -x[0])
        el = [a for a in C.PAIRS if self._eligible(a)]
        lines = [f"SCAN · {len(rows)}/{len(C.PAIRS)} paires analysées · payout ≥ {C.MIN_PAYOUT} % : {len(el)} · "
                 f"seuil {C.MIN_SCORE} → {C.MIN_SCORE_FLOOR} · confluence ≥ {C.MIN_CONFLUENCE}"]
        for s, a, e in rows[:10]:
            r = e["r"]
            d = {"call": "ACHAT", "put": "VENTE"}.get(r["direction"], "")
            ok = "✅" if (self._score(a, r) or 0) >= C.MIN_SCORE else "·"
            lines.append(f"{ok} {C.display_name(a)} : {s}/100 · conf {r['confl']} · écart {r['edge']} {d} · "
                         f"{int(t - e['ts'])}s · payout {self.pay.get(a)} %")
        errs = [(a, e["err"]) for a, e in self.cache.items() if e.get("err")]
        if errs:
            lines.append(f"⚠️ {len(errs)} erreurs, ex : {C.display_name(errs[0][0])} {errs[0][1][:70]}")
        low = [C.display_name(a) for a in C.PAIRS if self.pay.get(a) is not None and self.pay[a] < C.MIN_PAYOUT]
        if low:
            lines.append(f"Payout trop bas : {', '.join(low[:6])}")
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
    async def _run_signal(self, n, cand, label, entry):
        sig = Signal(n, cand["asset"], cand["direction"], entry, cand["score"], cand["conf"])
        step = timedelta(minutes=C.MG_STEP_MINUTES)
        mg_times = [entry + step * (i + 1) for i in range(C.MG_COUNT)]
        for k in range(C.MG_COUNT + 1):  # moments critiques : le fond se met en pause
            sk = (entry + step * k).timestamp()
            self.windows.append((sk, sk + 3))
            if not self.use_trade or C.DEBUG_RESULTS:
                self.windows.append((sk + 60, sk + 78))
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
        self.records.append({"day": now().strftime("%Y-%m-%d"), "h": entry.hour, "n": n, "asset": sig.asset,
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
            except BaseException as ex:
                if isinstance(ex, FATAL):
                    raise
                log.exception("candle_won")
            await asyncio.sleep(3)
        return False, "bougie introuvable"

    async def _trade_won(self, asset, start, direction):
        """Résultat lu sur un vrai trade de mise minimale (compte DÉMO) : la règle exacte de Pocket Option."""
        await sleep_until(start)
        try:
            tid = await self.pocket.trade(asset, direction, C.RESULT_STAKE)
            res, profit = await self.pocket.result(tid)
        except BaseException as ex:
            if isinstance(ex, FATAL):
                raise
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
