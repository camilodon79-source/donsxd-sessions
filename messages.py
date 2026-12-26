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


def _stat(rows):
    n = len(rows)
    d = sum(1 for r in rows if r["stage"] == 0)
    return n, d, sum(1 for r in rows if r["stage"] < 0)


def analyse_text(records):
    if len(records) < 5:
        return "📊 Pas encore assez de signaux (5 minimum) pour voir ce qui marche."
    n, d, l = _stat(records)
    be = 100 / (1 + 0.9)  # seuil de rentabilité d'une mise unique pour un payout de 90 %
    verdict = "✅ au-dessus du seuil" if 100 * d / n >= be else "⚠️ sous le seuil de rentabilité"
    lines = ["<b>📊 CE QUI MARCHE</b>", LINE,
             f"Global : {n} signaux · directs {round(100 * d / n)} % · perdus {l}",
             f"Seuil de rentabilité (payout 90 %) : {be:.0f} % de directs → {verdict}"]
    # les martingales sont des mises indépendantes : taux de réussite à chaque étape
    st = [r["stage"] for r in records]
    reached = n
    steps = []
    for k in range(C.MG_COUNT + 1):
        w = st.count(k)
        if reached:
            steps.append(f"{'direct' if k == 0 else 'MG' + str(k)} {round(100 * w / reached)} % ({w}/{reached})")
        reached -= w
    lines.append("À chaque étape : " + " · ".join(steps))
    lines.append(LINE)
    lines.append("<b>Par score du moteur</b>")
    for name, lo, hi in (("≥ 70", 70, 1000), ("60 à 69", 60, 70), ("50 à 59", 50, 60), ("< 50", 0, 50)):
        rows = [r for r in records if lo <= r.get("score", 0) < hi]
        if len(rows) >= 3:
            a, b, _ = _stat(rows)
            lines.append(f"{name} : {a} signaux · {round(100 * b / a)} % directs")
    lines.append("<b>Par sens</b>")
    for label, key in (("Achat", "call"), ("Vente", "put")):
        rows = [r for r in records if r.get("dir") == key]
        if len(rows) >= 3:
            a, b, _ = _stat(rows)
            lines.append(f"{label} : {a} signaux · {round(100 * b / a)} % directs")
    hours = {}
    for r in records:
        if "h" in r:
            hours.setdefault(r["h"], []).append(r)
    lines.append("<b>Par heure</b>")
    shown = [(h, _stat(rows)) for h, rows in sorted(hours.items()) if len(rows) >= 3]
    if shown:
        for h, (a, b, _) in shown:
            lines.append(f"{h:02d}h : {a} signaux · {round(100 * b / a)} % directs")
    else:
        lines.append("Pas encore de données (3 signaux par heure minimum).")
    return "\n".join(lines)
