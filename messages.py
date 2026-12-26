from datetime import timedelta
import config as C
from utils import now

LINE = "———————————————"
NUM = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]


def hhmm(dt):
    return f"{dt.hour:02d}h{dt.minute:02d}"


def signal_text(n, asset, entry, direction, mg_times):
    lines = [
        f"<b>SIGNAL{n}</b>",
        f"📊 ACTIF: {C.display_name(asset)}",
        f"⏰ HEURE D'ENTRÉE: {hhmm(entry)}",
        "⌛ EXPIRATION: 1M",
        "",
        "🟢 Direction : ACHAT" if direction == "call" else "🔴 Direction : VENTE",
        "🔄 Martingales :",
    ]
    lines += [f"{NUM[i]} MG{i + 1}: {hhmm(t)}" for i, t in enumerate(mg_times)]
    return "\n".join(lines)


def result_text(n, stage):
    if stage == 0:
        body = "✅ VALIDÉ DIRECTEMENT ✅"
    elif stage > 0:
        body = f"✅ VALIDÉ MG{stage} ✅"
    else:
        body = "❌ PERDU ❌"
    return f"<b>SIGNAL{n}</b>\n{body}"


def announce_text(label, minutes, start):
    return "\n".join([
        f"📢 <b>SESSION DE {label} DANS {minutes} MIN</b>", LINE,
        f"📊 {C.SIGNALS_PER_SESSION} signaux · expiration 1M · MG{C.MG_COUNT}",
        f"⏰ Début à {start.hour:02d}H{start.minute:02d}", LINE,
        "🔥 Soyez prêts, Pocket Option ouvert !",
    ])


def start_text(label):
    return "\n".join([f"🔥 <b>SESSION DE {label} LANCÉE</b>", LINE,
                      f"📊 {C.SIGNALS_PER_SESSION} signaux · expiration 1M · MG{C.MG_COUNT}",
                      "⏰ Premier signal très bientôt."])


def next_session_text():
    t = now()
    times = []
    for s in C.SESSIONS:
        h, m = map(int, s.split(":"))
        times.append(t.replace(hour=h, minute=m, second=0, microsecond=0))
    nxt = next((x for x in sorted(times) if x > t), None) or (min(times) + timedelta(days=1))
    return f"⏰ Prochain rendez-vous à {nxt.hour:02d}H{nxt.minute:02d}."


def bilan_text(label, results):
    total = len(results)
    direct = sum(1 for r in results if r == 0)
    mg = [sum(1 for r in results if r == i) for i in range(1, C.MG_COUNT + 1)]
    loss = sum(1 for r in results if r < 0)
    win = total - loss
    rate = round(100 * win / total) if total else 0
    if loss == 0 and direct == total:
        head = f"🏆 SESSION {label} : {total}/{total} DIRECTS !"
    elif loss == 0:
        head = f"🏆 SESSION {label} : SANS PERTE !"
    else:
        head = f"📊 SESSION {label} TERMINÉE"
    mgs = " · ".join(f"MG{i + 1} : {v}" for i, v in enumerate(mg))
    return "\n".join([
        f"<b>{head}</b>", "", LINE, f"📊 BILAN DE LA SESSION DE {label}", LINE,
        f"✅ SIGNAUX GAGNANTS : {win}",
        f"❌ SIGNAUX PERDANTS : {loss}",
        f"🎯 TAUX DE RÉUSSITE : {rate} %", LINE,
        f"🔥 DIRECTS : {direct}",
        f"🔄 {mgs}", LINE, "", next_session_text(),
    ])


def stats_text(records):
    if not records:
        return "📊 Aucun signal enregistré pour l'instant."
    tot = len(records)
    st = [r["stage"] for r in records]
    direct = st.count(0)
    loss = sum(1 for s in st if s < 0)
    mg = [st.count(i) for i in range(1, C.MG_COUNT + 1)]
    last = records[-1]["day"]
    days = sorted({r["day"] for r in records})[-7:]
    per = []
    for d in days:
        x = [r["stage"] for r in records if r["day"] == d]
        per.append(f"{d[5:]} : {sum(1 for s in x if s >= 0)}/{len(x)} (directs {x.count(0)})")
    return "\n".join([
        "<b>📊 STATS GLOBALES</b>", LINE,
        f"Signaux : {tot}",
        f"✅ Directs : {direct} ({round(100 * direct / tot)} %)",
        "🔄 " + " · ".join(f"MG{i + 1} : {v}" for i, v in enumerate(mg)),
        f"❌ Perdus : {loss}",
        f"🎯 Réussite (avec MG) : {round(100 * (tot - loss) / tot)} %", LINE,
        "<b>7 derniers jours</b>", *per,
    ])
