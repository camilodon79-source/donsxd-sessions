import faulthandler
import json
import logging
import threading
from datetime import datetime, time as dtime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from telegram import Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters
import config as C
import messages as M
from analysis import backtest
from autotrade import AutoTrader
from engine import Engine
from pocket import PocketClient

faulthandler.enable()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
engine: Engine = None
auto: AutoTrader = None
pocket = PocketClient(C.SSID)


def admin(u: Update):
    return u.effective_user and u.effective_user.id == C.ADMIN_ID


def member(u: Update):
    return u.effective_user and auto.allowed(u.effective_user.id)


async def cmd_start(u: Update, c):
    if not member(u):
        return
    await u.message.reply_text(
        "DONSXD SESSIONS\n\n/session [test] · /stopsession · /stats · /analyse · /memoire · /scan · /candles · /backtest PAIRE [heures]\n"
        "Auto-trade : /ssid · /auto on|off · /montant · /mg · /mult · /stop\n/id")


async def cmd_id(u: Update, c):
    await u.message.reply_text(f"Ton ID : {u.effective_user.id}\nChat : {u.effective_chat.id}")


async def cmd_session(u: Update, c):
    if not admin(u):
        return
    test = bool(c.args and c.args[0] == "test")
    ok = engine.start("TEST" if test else f"{datetime.now(C.TZ).hour}H", test=test)
    await u.message.reply_text(("Session lancée" + (" (test : messages ici, pas dans le canal)." if test else ".")) if ok else "Une session tourne déjà.")


async def cmd_stopsession(u: Update, c):
    if admin(u):
        await u.message.reply_text("Session arrêtée." if engine.stop() else "Aucune session en cours.")


async def cmd_stats(u: Update, c):
    if member(u):
        await u.message.reply_text(M.stats_text(engine.records), parse_mode="HTML")


async def cmd_backtest(u: Update, c):
    if not admin(u):
        return
    asset = c.args[0] if c.args else C.PAIRS[0]
    hours = int(c.args[1]) if len(c.args) > 1 else 6
    await u.message.reply_text(f"Backtest {asset} sur {hours} h…")
    try:
        if not pocket.connected:
            await pocket.connect()
        cs = await pocket.candles(asset, hours * 60)
    except Exception as e:
        await u.message.reply_text(f"Erreur : {type(e).__name__}: {e}")
        return
    out = [f"{asset} · {len(cs)} bougies"]
    for name, th in (("seuil de départ", C.MIN_SCORE), ("plancher", C.MIN_SCORE_FLOOR)):
        st = backtest(cs, th, C.MIN_CONFLUENCE, C.MIN_EDGE, C.MG_STEP_MINUTES, C.MG_COUNT, min_committee=C.MIN_COMMITTEE)
        n = st["n"]
        out.append(f"{name} ({th}) : " + (f"{n} signaux · directs {round(100 * st['direct'] / n)} % · MG {st['mg']} · perdus {st['loss']}" if n else "aucun signal"))
    await u.message.reply_text("\n".join(out))


async def cmd_analyse(u: Update, c):
    if member(u):
        await u.message.reply_text(M.analyse_text(engine.records), parse_mode="HTML")


async def cmd_memoire(u: Update, c):
    if member(u):
        await u.message.reply_text(engine.mem.summary())


async def on_restore(u: Update, c):
    if not admin(u):
        return
    try:
        f = await u.message.document.get_file()
        engine.restore(json.loads((await f.download_as_bytearray()).decode()))
        await u.message.reply_text(f"✅ Restauré : {len(engine.records)} signaux, {len(engine.mem.rows)} en mémoire.")
    except Exception as e:
        await u.message.reply_text(f"Erreur : {type(e).__name__}: {e}")


async def cmd_ping(u: Update, c):
    if not admin(u):
        return
    await u.message.reply_text("Test de connexion Pocket Option (jusqu'à 2 min)…")
    try:
        await u.message.reply_text(await pocket.diagnose())
    except Exception as e:
        await u.message.reply_text(f"Erreur : {e!r}")


async def cmd_scan(u: Update, c):
    if not admin(u):
        return
    await u.message.reply_text("Scan en cours…")
    try:
        await u.message.reply_text(await engine.scan_report())
    except Exception as e:
        await u.message.reply_text(f"Erreur : {type(e).__name__}: {e}")


async def cmd_candles(u: Update, c):
    if not admin(u):
        return
    asset = c.args[0] if c.args else C.PAIRS[0]
    try:
        if not pocket.connected:
            await pocket.connect()
        cs = (await pocket.candles(asset, 10))[-6:]
    except Exception as e:
        await u.message.reply_text(f"Erreur : {type(e).__name__}: {e}")
        return
    n = datetime.now(C.TZ)
    lines = [f"{asset} · heure du bot : {n.strftime('%Hh%M:%S')}"]
    for x in cs:
        d = datetime.fromtimestamp(x["t"], C.TZ)
        lines.append(f"{d.strftime('%Hh%M')} · O {x['o']} · C {x['c']} · {'↑' if x['c'] > x['o'] else '↓'}")
    await u.message.reply_text("\n".join(lines))


async def cmd_ssid(u: Update, c):
    if not member(u) or u.effective_chat.type != "private":
        return
    if not c.args:
        await u.message.reply_text("Usage : /ssid TON_SSID (ton message sera supprimé)")
        return
    auto.set_ssid(u.effective_user.id, " ".join(c.args))
    try:
        await u.message.delete()
    except Exception:
        pass
    await c.bot.send_message(u.effective_user.id, "✅ SSID enregistré. Active avec /auto on")


async def cmd_auto(u: Update, c):
    if not member(u):
        return
    uid = u.effective_user.id
    if c.args and c.args[0] in ("on", "off"):
        if c.args[0] == "on" and not auto.users.get(str(uid), {}).get("ssid"):
            await u.message.reply_text("Envoie d'abord ton SSID : /ssid ...")
            return
        auto.update(uid, enabled=c.args[0] == "on")
    s = auto.get(uid)
    await u.message.reply_text(
        f"AUTO-TRADE : {'ON' if s['enabled'] else 'OFF'}\nMontant : {s['amount']}\nMartingales : {s['mg']}\n"
        f"Multiplicateur : {s['mult']}\nStop perte session : {s['stop'] or 'aucun'}")


def setter(key, cast, lo, hi):
    async def h(u: Update, c):
        if not member(u):
            return
        try:
            v = cast(c.args[0].replace(",", "."))
            assert lo <= v <= hi
        except Exception:
            await u.message.reply_text(f"Usage : /{key_cmd[key]} valeur ({lo} à {hi})")
            return
        auto.update(u.effective_user.id, **{key: v})
        await u.message.reply_text(f"✅ {key} = {v}")
    return h


key_cmd = {"amount": "montant", "mg": "mg", "mult": "mult", "stop": "stop"}


async def on_choice(u: Update, c):
    q = u.callback_query
    if q.from_user.id != C.ADMIN_ID:
        await q.answer("Non autorisé")
        return
    fut = engine.pending
    if not fut or fut.done():
        await q.answer("Expiré")
        return
    v = q.data[4:]
    fut.set_result("stop" if v == "stop" else None if v == "go" else datetime.fromtimestamp(int(v), C.TZ))
    await q.answer("OK")
    await q.edit_message_text("✅ Choix pris en compte : " + ("fin de session" if v == "stop" else "on continue" if v == "go" else "reprise à " + M.hhmm(datetime.fromtimestamp(int(v), C.TZ))))


async def announce_job(c: ContextTypes.DEFAULT_TYPE):
    label, h, m = c.job.data
    await engine.announce(label, datetime.now(C.TZ).replace(hour=h, minute=m, second=0, microsecond=0))


async def on_error(u, c: ContextTypes.DEFAULT_TYPE):
    logging.getLogger("bot").error("erreur dans un handler", exc_info=c.error)
    try:
        await c.bot.send_message(C.ADMIN_ID, f"⚠️ Erreur : {type(c.error).__name__}: {str(c.error)[:150]}")
    except Exception:
        pass


async def job(c: ContextTypes.DEFAULT_TYPE):
    engine.start(c.job.data)


async def post_init(app: Application):
    global engine, auto
    auto = AutoTrader(app.bot)
    engine = Engine(app.bot, pocket, auto)
    for s in C.SESSIONS:
        h, m = map(int, s.split(":"))
        app.job_queue.run_daily(job, time=dtime(h, m, tzinfo=C.TZ), name=s, data=f"{h}H" + (f"{m:02d}" if m else ""))
        if C.ANNOUNCE_MIN > 0:
            at = (datetime(2000, 1, 1, h, m) - timedelta(minutes=C.ANNOUNCE_MIN)).time()
            app.job_queue.run_daily(announce_job, time=at.replace(tzinfo=C.TZ), name="annonce " + s,
                                    data=(f"{h}H" + (f"{m:02d}" if m else ""), h, m))
    await app.bot.send_message(C.ADMIN_ID, "✅ DONSXD SESSIONS en ligne · sessions : " + " · ".join(C.SESSIONS))


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


def main():
    threading.Thread(target=lambda: HTTPServer(("0.0.0.0", C.PORT), Health).serve_forever(), daemon=True).start()
    app = Application.builder().token(C.BOT_TOKEN).post_init(post_init).build()
    for name, fn in [("start", cmd_start), ("id", cmd_id), ("session", cmd_session), ("stopsession", cmd_stopsession),
                     ("stats", cmd_stats), ("backtest", cmd_backtest), ("scan", cmd_scan), ("ping", cmd_ping), ("candles", cmd_candles), ("memoire", cmd_memoire), ("analyse", cmd_analyse), ("ssid", cmd_ssid), ("auto", cmd_auto),
                     ("montant", setter("amount", float, 0.1, 100000)), ("mg", setter("mg", int, 0, 3)),
                     ("mult", setter("mult", float, 1, 5)), ("stop", setter("stop", float, 0, 1000000))]:
        app.add_handler(CommandHandler(name, fn))
    app.add_error_handler(on_error)
    app.add_handler(CallbackQueryHandler(on_choice, pattern="^opt:"))
    app.add_handler(MessageHandler(filters.Document.ALL & filters.CaptionRegex(r"^/restaurer"), on_restore))
    app.run_polling()


if __name__ == "__main__":
    main()
