"""Moteur d'analyse 1 minute (Python pur) inspiré du moteur MANIAC :
structure du marché, tendance M5, EMA, figures de chandeliers, price action, supports/résistances,
momentum, RSI, MACD, volatilité, confluence. Travaille sur des bougies FERMÉES uniquement."""


import os

ENGINE = os.getenv("ENGINE", "mixte").strip().lower()  # "mixte" (les deux), "comite" (nouveau) ou "classique" (ancien)
MIN_COMMITTEE = int(os.getenv("MIN_COMMITTEE", "2"))


def ema(v, n):
    k = 2 / (n + 1)
    e = v[0]
    out = []
    for x in v:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def rsi(v, n=14):
    if len(v) < n + 2:
        return [50.0] * len(v)
    g = [max(v[i] - v[i - 1], 0) for i in range(1, len(v))]
    l = [max(v[i - 1] - v[i], 0) for i in range(1, len(v))]
    ag, al = sum(g[:n]) / n, sum(l[:n]) / n
    f = lambda a, b: 100.0 if b == 0 else 100 - 100 / (1 + a / b)
    out = [50.0] * n + [f(ag, al)]
    for i in range(n, len(g)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + l[i]) / n
        out.append(f(ag, al))
    return out


def macd_hist(v):
    m = [a - b for a, b in zip(ema(v, 12), ema(v, 26))]
    s = ema(m, 9)
    return [a - b for a, b in zip(m, s)]


def atr_series(cs, n=14):
    trs = [cs[0]["h"] - cs[0]["l"]]
    for i in range(1, len(cs)):
        p = cs[i - 1]["c"]
        trs.append(max(cs[i]["h"] - cs[i]["l"], abs(cs[i]["h"] - p), abs(cs[i]["l"] - p)))
    out = []
    for i in range(len(trs)):
        w = trs[max(0, i - n + 1): i + 1]
        out.append(sum(w) / len(w))
    return out


def to_m5(cs):
    g = {}
    for c in cs:
        g.setdefault(int(c["t"]) // 300, []).append(c)
    out = []
    for k in sorted(g):
        x = g[k]
        if len(x) == 5:
            out.append({"t": k * 300, "o": x[0]["o"], "h": max(i["h"] for i in x),
                        "l": min(i["l"] for i in x), "c": x[-1]["c"]})
    return out


def swings(cs, k=2):
    highs, lows = [], []
    for i in range(k, len(cs) - k):
        w = cs[i - k: i + k + 1]
        if cs[i]["h"] >= max(x["h"] for x in w):
            highs.append(cs[i]["h"])
        if cs[i]["l"] <= min(x["l"] for x in w):
            lows.append(cs[i]["l"])
    return highs, lows


def _sgn(x):
    return 1 if x > 0 else -1 if x < 0 else 0


def pattern(cs):
    """Figures de chandeliers sur la dernière bougie fermée : 1 haussier, -1 baissier, 0 rien."""
    c, p = cs[-1], cs[-2]
    rng = c["h"] - c["l"]
    if rng <= 0:
        return 0
    body = abs(c["c"] - c["o"])
    up = c["h"] - max(c["o"], c["c"])
    lo = min(c["o"], c["c"]) - c["l"]
    if c["c"] > c["o"] and p["c"] < p["o"] and c["o"] <= p["c"] and c["c"] >= p["o"]:
        return 1  # avalement haussier
    if c["c"] < c["o"] and p["c"] > p["o"] and c["o"] >= p["c"] and c["c"] <= p["o"]:
        return -1  # avalement baissier
    if lo >= 0.6 * rng and body <= 0.3 * rng:
        return 1  # marteau / pin bar
    if up >= 0.6 * rng and body <= 0.3 * rng:
        return -1  # étoile filante
    return 0


def stoch(cs, n=14, d=3):
    ks = []
    for i, c in enumerate(cs):
        w = cs[max(0, i - n + 1): i + 1]
        hh, ll = max(x["h"] for x in w), min(x["l"] for x in w)
        ks.append(50.0 if hh == ll else 100 * (c["c"] - ll) / (hh - ll))
    ds = [sum(ks[max(0, i - d + 1): i + 1]) / len(ks[max(0, i - d + 1): i + 1]) for i in range(len(ks))]
    return ks, ds


def boll(v, n=20, k=2):
    w = v[-n:]
    m = sum(w) / len(w)
    sd = (sum((x - m) ** 2 for x in w) / len(w)) ** 0.5
    return m - k * sd, m, m + k * sd


def adx_di(cs, n=14):
    """ADX de Wilder : force de la tendance (0-100), indépendante de son sens."""
    if len(cs) < 2 * n + 2:
        return 20.0
    tr, pdm, mdm = [], [], []
    for i in range(1, len(cs)):
        h, l, pc = cs[i]["h"], cs[i]["l"], cs[i - 1]["c"]
        up, dn = h - cs[i - 1]["h"], cs[i - 1]["l"] - l
        tr.append(max(h - l, abs(h - pc), abs(l - pc)))
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
    st, sp, sm = sum(tr[:n]), sum(pdm[:n]), sum(mdm[:n])
    dx = []
    for i in range(n, len(tr)):
        if i > n:
            st = st - st / n + tr[i]
            sp = sp - sp / n + pdm[i]
            sm = sm - sm / n + mdm[i]
        pdi = 100 * sp / st if st else 0
        mdi = 100 * sm / st if st else 0
        dx.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0)
    if len(dx) < n:
        return 20.0
    a = sum(dx[:n]) / n
    for v in dx[n:]:
        a = (a * (n - 1) + v) / n
    return a


def _rel_width(closes, i, n=20):
    w = closes[i - n + 1: i + 1]
    m = sum(w) / n
    sd = (sum((x - m) ** 2 for x in w) / n) ** 0.5
    return sd / m if m else 0


def _stat_vote(cs, r):
    """Statistique propre à la paire : que s'est-il passé APRÈS la même situation dans son propre historique ?
    Décision sur la bougie i -> entrée sur la bougie i+2 (comme en vrai)."""
    n = len(cs)
    dr = [_sgn(c["c"] - c["o"]) for c in cs]
    zone = [0 if x < 35 else 2 if x > 65 else 1 for x in r]
    keys = {"k3": lambda i: (dr[i - 2], dr[i - 1], dr[i]), "k2": lambda i: (dr[i - 1], dr[i], zone[i])}
    need = {"k3": 20, "k2": 15}
    votes = []
    for name, f in keys.items():
        cur = f(n - 1)
        up = tot = 0
        for i in range(30, n - 3):
            if f(i) == cur and dr[i + 2] != 0:
                tot += 1
                up += 1 if dr[i + 2] > 0 else 0
        if tot >= need[name]:
            z = (up - tot / 2) / (tot / 4) ** 0.5
            if abs(z) > 1.0:
                votes.append(_sgn(z) * min(1.0, (abs(z) - 1.0) / 1.5))
            else:
                votes.append(0.0)
    return sum(votes) / len(votes) if votes else 0.0


BASE = {"Tendance": 35, "Rebond": 30, "Cassure": 15, "Stat": 20}


def _no(msg):
    return {"ok": False, "score": 0, "edge": 0, "confl": 0, "committee": 0, "direction": None, "conf": [msg]}


def analyse(cs):
    if ENGINE == "classique":
        return analyse_classique(cs)
    if ENGINE == "comite":
        return analyse_comite(cs)
    return analyse_mixte(cs)


def analyse_mixte(cs):
    """Fait tourner les DEUX moteurs et garde le meilleur des deux (sur la même échelle).
    Si les deux sont d'accord sur le sens, le score est renforcé."""
    rk = analyse_classique(cs)
    rc = analyse_comite(cs)
    cands = []
    if rk["ok"]:
        cands.append(("classique", dict(rk), rk["score"]))
    if rc["ok"] and rc.get("committee", 0) >= MIN_COMMITTEE:
        cands.append(("comite", dict(rc), min(100, rc["score"] * 1.55)))  # même échelle que le moteur classique
    if not cands:
        base = rk if rk["ok"] or not rc["ok"] else rc
        return dict(base, committee=99 if base is rk else base.get("committee", 0))
    src, r, sc = max(cands, key=lambda x: x[2])
    agree = rk["ok"] and rc["ok"] and rk["direction"] == rc["direction"]
    r["score"] = round(min(100, sc + (8 if agree else 0)))
    if not agree and len(cands) == 2:  # les deux moteurs se contredisent : on garde le gagnant mais moins sûr
        r["score"] = max(0, r["score"] - 6)
    r["committee"] = 99 if src == "classique" else rc["committee"]
    r["conf"] = list(dict.fromkeys(r["conf"] + ([f"Src:{src}"] + (["Accord"] if agree else []))))
    return r


def analyse_comite(cs):
    """Moteur à comité : 4 sous-moteurs (tendance, rebond, cassure, statistique de la paire) votent,
    pondérés selon le régime du marché (ADX). Retourne {'direction','score','edge','confl','committee','conf','ok'}."""
    if len(cs) < 130:
        return _no(f"{len(cs)} bougies (130 mini)")
    closes = [c["c"] for c in cs]
    last, prev = cs[-1], cs[-2]
    a = atr_series(cs)
    avg = sum(a[-50:]) / len(a[-50:])
    if a[-1] <= 0 or a[-1] < 0.5 * avg:
        return _no("marché plat")
    if (last["h"] - last["l"]) > 3 * a[-1]:
        return _no("bougie d'excès")
    atr = a[-1]
    price = closes[-1]
    e9, e21, e50 = (ema(closes, n)[-1] for n in (9, 21, 50))
    adx = adx_di(cs)
    reg = "tendance" if adx >= 23 else "range" if adx <= 18 else "mixte"

    # ---------- indicateurs
    hs, ls = swings(cs[-100:])
    structure = 0.5 * _sgn(hs[-1] - hs[-2]) + 0.5 * _sgn(ls[-1] - ls[-2]) if len(hs) >= 2 and len(ls) >= 2 else 0
    m5 = to_m5(cs)
    m5v = 0
    if len(m5) >= 22:
        m5c = [c["c"] for c in m5]
        m5v = _sgn(ema(m5c, 9)[-1] - ema(m5c, 21)[-1])
    ema_v = 0.6 * _sgn(e9 - e21) + 0.4 * _sgn(e21 - e50)
    roc, roc_p = closes[-1] - closes[-6], closes[-2] - closes[-7]
    mom = _sgn(roc) * (1.0 if abs(roc) > abs(roc_p) else 0.5) if abs(roc) > 0.3 * atr else 0
    h = macd_hist(closes)
    macd_v = (1 if h[-1] > h[-2] else 0.3) if h[-1] > 0 else (-1 if h[-1] < h[-2] else -0.3) if h[-1] < 0 else 0
    rng = last["h"] - last["l"]
    pa = 0
    if rng > 0 and abs(last["c"] - last["o"]) >= 0.5 * rng:
        pa = 1 if last["c"] > last["o"] and last["c"] > prev["h"] else -1 if last["c"] < last["o"] and last["c"] < prev["l"] else 0
    r = rsi(closes)
    k, d = stoch(cs)
    lo_b, mid_b, up_b = boll(closes)
    pat = pattern(cs)
    hs2, ls2 = swings(cs[-120:-2])
    sups = [x for x in ls2 if x < price]
    ress = [x for x in hs2 if x > price]
    ds = (price - max(sups)) if sups else None
    dr_ = (min(ress) - price) if ress else None
    sr = 0
    if ds is not None and ds <= 0.6 * atr and last["c"] >= last["o"] and (dr_ is None or ds <= dr_):
        sr = 1
    elif dr_ is not None and dr_ <= 0.6 * atr and last["c"] <= last["o"] and (ds is None or dr_ < ds):
        sr = -1

    # ---------- sous-moteur 1 : TENDANCE
    A = {"Structure": (structure, .22), "M5": (m5v, .22), "EMA": (ema_v, .22), "Momentum": (mom, .12),
         "MACD": (macd_v, .12), "PriceAction": (pa, .10)}
    # ---------- sous-moteur 2 : REBOND
    rsi_v = 1 if (r[-1] < 30 and r[-1] > r[-2]) else -1 if (r[-1] > 70 and r[-1] < r[-2]) else \
        0.5 if (35 <= r[-1] <= 50 and r[-1] > r[-2]) else -0.5 if (50 <= r[-1] <= 65 and r[-1] < r[-2]) else 0
    bb_v = 1 if (last["l"] <= lo_b and last["c"] > lo_b) else -1 if (last["h"] >= up_b and last["c"] < up_b) else 0
    st_v = 1 if (k[-1] > d[-1] and k[-2] <= d[-2] and k[-1] < 30) else -1 if (k[-1] < d[-1] and k[-2] >= d[-2] and k[-1] > 70) else 0
    B = {"RSI": (rsi_v, .25), "Bollinger": (bb_v, .25), "Chandelier": (pat, .20), "SR": (sr, .20), "Stoch": (st_v, .10)}
    # ---------- sous-moteur 3 : CASSURE après compression
    widths = [_rel_width(closes, i) for i in range(len(closes) - 50, len(closes))]
    compress = min(widths[-8:]) < 0.7 * (sum(widths) / len(widths))
    hh = max(c["h"] for c in cs[-11:-1])
    ll = min(c["l"] for c in cs[-11:-1])
    body_ok = rng > 0 and abs(last["c"] - last["o"]) >= 0.6 * rng
    brk = (1 if last["c"] > hh else -1 if last["c"] < ll else 0) if (compress and body_ok) else 0
    # ---------- sous-moteur 4 : STATISTIQUE de la paire
    stat = _stat_vote(cs, r)

    engines = {
        "Tendance": (sum(v * w for v, w in A.values()), {"tendance": 1.0, "mixte": 0.7, "range": 0.35}[reg]),
        "Rebond": (sum(v * w for v, w in B.values()), {"tendance": 0.35, "mixte": 0.7, "range": 1.0}[reg]),
        "Cassure": (float(brk), 1.0 if compress else 0.0),
        "Stat": (stat, 1.0),
    }
    inputs = {**{k_: v for k_, (v, _) in A.items()}, **{k_: v for k_, (v, _) in B.items()}, "Cassure": brk, "Stat": stat}

    ext = (price - e21) / atr
    run3 = closes[-1] - cs[-3]["o"]
    res = {}
    for dirn in (1, -1):
        # anti-poursuite : on n'entre pas dans le sens d'un mouvement déjà trop étiré
        chase = (dirn * ext > 2.2) or (dirn * run3 > 3.0 * atr and all(_sgn(c["c"] - c["o"]) == dirn for c in cs[-3:]))
        den = sum(BASE[n_] * w for n_, (_, w) in engines.items())
        num = sum(BASE[n_] * w * max(v * dirn, 0) for n_, (v, w) in engines.items())
        score = 0 if (chase or den <= 0) else 100 * num / den
        members = [n_ for n_, (v, w) in engines.items() if w >= 0.5 and v * dirn >= 0.4] if not chase else []
        tags = [k_ for k_, v in inputs.items() if v * dirn >= 0.5] if not chase else []
        res[dirn] = (score, members, tags, chase)
    dirn = 1 if res[1][0] >= res[-1][0] else -1
    score, members, tags, chase = res[dirn]
    if chase and score == 0 and res[-dirn][0] == 0:
        return _no("poursuite d'un mouvement étiré")
    return {"ok": True, "direction": "call" if dirn == 1 else "put", "score": round(score),
            "edge": round(score - res[-dirn][0]), "confl": len(tags), "committee": len(members),
            "conf": members + [t for t in tags if t not in members] + [f"Reg:{reg}"], "regime": reg, "adx": round(adx)}


# ------------------------------------------------------------------ ancien moteur (ENGINE=classique)
# nom : poids
W_OLD = {"Structure": 18, "M5": 14, "EMA": 14, "Chandelier": 12, "PriceAction": 8,
     "SR": 12, "Momentum": 8, "RSI": 10, "MACD": 10}
WSUM_OLD = sum(W_OLD.values())


def _no_old(msg):
    return {"ok": False, "score": 0, "edge": 0, "confl": 0, "committee": 99, "direction": None, "conf": [msg]}


def analyse_classique(cs):
    """Retourne {'direction','score'(0-100),'edge','confl','conf','ok'}. ok=False si données/volatilité KO."""
    if len(cs) < 130:
        return _no_old(f"{len(cs)} bougies (130 mini)")
    closes = [c["c"] for c in cs]
    last, prev = cs[-1], cs[-2]
    a = atr_series(cs)
    avg = sum(a[-50:]) / len(a[-50:])
    if a[-1] <= 0 or a[-1] < 0.5 * avg:
        return _no_old("marché plat")
    if (last["h"] - last["l"]) > 3 * a[-1]:
        return _no_old("bougie d'excès")
    price = closes[-1]
    V = {}

    # Structure du marché : sommets/creux successifs
    hs, ls = swings(cs[-100:])
    st = 0.0
    if len(hs) >= 2 and len(ls) >= 2:
        st = 0.5 * _sgn(hs[-1] - hs[-2]) + 0.5 * _sgn(ls[-1] - ls[-2])
    V["Structure"] = st

    # Tendance M5
    m5 = to_m5(cs)
    if len(m5) >= 22:
        m5c = [c["c"] for c in m5]
        V["M5"] = _sgn(ema(m5c, 9)[-1] - ema(m5c, 21)[-1])
    else:
        V["M5"] = 0

    # EMA 9/21/50
    e9, e21, e50 = (ema(closes, n)[-1] for n in (9, 21, 50))
    V["EMA"] = 0.6 * _sgn(e9 - e21) + 0.4 * _sgn(e21 - e50)

    # Figures de chandeliers
    V["Chandelier"] = pattern(cs)

    # Price action : bougie de force qui casse le haut/bas précédent
    rng = last["h"] - last["l"]
    pa = 0
    if rng > 0 and abs(last["c"] - last["o"]) >= 0.5 * rng:
        if last["c"] > last["o"] and last["c"] > prev["h"]:
            pa = 1
        elif last["c"] < last["o"] and last["c"] < prev["l"]:
            pa = -1
    V["PriceAction"] = pa

    # Supports / résistances : rebond sur le niveau le plus proche
    hs2, ls2 = swings(cs[-120:-2])
    sups = [x for x in ls2 if x < price]
    ress = [x for x in hs2 if x > price]
    sr = 0
    ds = (price - max(sups)) if sups else None
    dr = (min(ress) - price) if ress else None
    near = 0.6 * a[-1]
    if ds is not None and ds <= near and last["c"] >= last["o"] and (dr is None or ds <= dr):
        sr = 1
    elif dr is not None and dr <= near and last["c"] <= last["o"] and (ds is None or dr < ds):
        sr = -1
    V["SR"] = sr

    # Momentum
    roc = closes[-1] - closes[-6]
    roc_p = closes[-2] - closes[-7]
    V["Momentum"] = _sgn(roc) * (1.0 if abs(roc) > abs(roc_p) else 0.5) if abs(roc) > 0.3 * a[-1] else 0

    # RSI
    r = rsi(closes)
    rv = 0
    if 35 <= r[-1] <= 55 and r[-1] > r[-2]:
        rv = 1
    elif r[-1] < 30 and r[-1] > r[-2]:
        rv = 0.7
    elif 45 <= r[-1] <= 65 and r[-1] < r[-2]:
        rv = -1
    elif r[-1] > 70 and r[-1] < r[-2]:
        rv = -0.7
    V["RSI"] = rv

    # MACD
    h = macd_hist(closes)
    mv = 0
    if h[-1] > 0:
        mv = 1 if h[-1] > h[-2] else 0.3
    elif h[-1] < 0:
        mv = -1 if h[-1] < h[-2] else -0.3
    V["MACD"] = mv

    sc, cf = {}, {}
    for d in (1, -1):
        sc[d] = 100 * sum(W_OLD[k] * max(v * d, 0) for k, v in V.items()) / WSUM_OLD
        cf[d] = [k for k, v in V.items() if v * d >= 0.5]
    d = 1 if sc[1] >= sc[-1] else -1
    return {"ok": True, "committee": 99, "direction": "call" if d == 1 else "put", "score": round(sc[d]),
            "edge": round(sc[d] - sc[-d]), "confl": len(cf[d]), "conf": cf[d]}




def passes(r, min_score, min_conf, min_edge, min_committee=2):
    return bool(r and r["ok"] and r["score"] >= min_score and r["confl"] >= min_conf and r["edge"] >= min_edge
                and r.get("committee", 0) >= min_committee)


def backtest(cs, min_score, min_conf, min_edge, step=2, mg=3, warm=130, min_committee=2):
    """Rejoue la stratégie : décision sur la bougie i, entrée sur la bougie i+2, MG tous les `step` bougies."""
    st = {"n": 0, "direct": 0, "mg": [0] * mg, "loss": 0}
    i = warm
    while i < len(cs) - 2:
        r = analyse(cs[: i + 1])
        if not passes(r, min_score, min_conf, min_edge, min_committee):
            i += 1
            continue
        e, out = i + 2, -1
        for k in range(mg + 1):
            j = e + k * step
            if j >= len(cs):
                return st
            c = cs[j]
            if c["c"] != c["o"] and (c["c"] > c["o"]) == (r["direction"] == "call"):
                out = k
                break
        st["n"] += 1
        if out == 0:
            st["direct"] += 1
        elif out > 0:
            st["mg"][out - 1] += 1
        else:
            st["loss"] += 1
        i = e + (out if out >= 0 else mg) * step + 1
    return st
