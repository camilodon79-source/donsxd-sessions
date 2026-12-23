"""Moteur d'analyse 1 minute (Python pur) inspiré du moteur MANIAC :
structure du marché, tendance M5, EMA, figures de chandeliers, price action, supports/résistances,
momentum, RSI, MACD, volatilité, confluence. Travaille sur des bougies FERMÉES uniquement."""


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


# nom : poids
W = {"Structure": 18, "M5": 14, "EMA": 14, "Chandelier": 12, "PriceAction": 8,
     "SR": 12, "Momentum": 8, "RSI": 10, "MACD": 10}
WSUM = sum(W.values())


def _no(msg):
    return {"ok": False, "score": 0, "edge": 0, "confl": 0, "direction": None, "conf": [msg]}


def analyse(cs):
    """Retourne {'direction','score'(0-100),'edge','confl','conf','ok'}. ok=False si données/volatilité KO."""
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
        sc[d] = 100 * sum(W[k] * max(v * d, 0) for k, v in V.items()) / WSUM
        cf[d] = [k for k, v in V.items() if v * d >= 0.5]
    d = 1 if sc[1] >= sc[-1] else -1
    return {"ok": True, "direction": "call" if d == 1 else "put", "score": round(sc[d]),
            "edge": round(sc[d] - sc[-d]), "confl": len(cf[d]), "conf": cf[d]}


def passes(r, min_score, min_conf, min_edge):
    return bool(r and r["ok"] and r["score"] >= min_score and r["confl"] >= min_conf and r["edge"] >= min_edge)


def backtest(cs, min_score, min_conf, min_edge, step=2, mg=3, warm=130):
    """Rejoue la stratégie : décision sur la bougie i, entrée sur la bougie i+2, MG tous les `step` bougies."""
    st = {"n": 0, "direct": 0, "mg": [0] * mg, "loss": 0}
    i = warm
    while i < len(cs) - 2:
        r = analyse(cs[: i + 1])
        if not passes(r, min_score, min_conf, min_edge):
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
