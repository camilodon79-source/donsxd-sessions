"""Moteur d'analyse 1 minute (Python pur). Travaille sur des bougies FERMÉES uniquement."""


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


def stoch(cs, n=14, d=3):
    ks = []
    for i, c in enumerate(cs):
        w = cs[max(0, i - n + 1): i + 1]
        hh, ll = max(x["h"] for x in w), min(x["l"] for x in w)
        ks.append(50.0 if hh == ll else 100 * (c["c"] - ll) / (hh - ll))
    ds = [sum(ks[max(0, i - d + 1): i + 1]) / len(ks[max(0, i - d + 1): i + 1]) for i in range(len(ks))]
    return ks, ds


def atr_series(cs, n=14):
    trs = [cs[0]["h"] - cs[0]["l"]]
    for i in range(1, len(cs)):
        p = cs[i - 1]["c"]
        trs.append(max(cs[i]["h"] - cs[i]["l"], abs(cs[i]["h"] - p), abs(cs[i]["l"] - p)))
    return [sum(trs[max(0, i - n + 1): i + 1]) / len(trs[max(0, i - n + 1): i + 1]) for i in range(len(trs))]


def boll(v, n=20, k=2):
    w = v[-n:]
    m = sum(w) / len(w)
    sd = (sum((x - m) ** 2 for x in w) / len(w)) ** 0.5
    return m - k * sd, m, m + k * sd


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


def pattern(cs):
    """Dernière bougie fermée : 'call' (haussière), 'put' (baissière) ou None."""
    c, p = cs[-1], cs[-2]
    body, rng = abs(c["c"] - c["o"]), c["h"] - c["l"]
    if rng <= 0:
        return None
    up = c["h"] - max(c["o"], c["c"])
    lo = min(c["o"], c["c"]) - c["l"]
    bull = c["c"] > c["o"]
    bear = c["c"] < c["o"]
    if bull and p["c"] < p["o"] and c["o"] <= p["c"] and c["c"] >= p["o"]:
        return "call"  # avalement haussier
    if bear and p["c"] > p["o"] and c["o"] >= p["c"] and c["c"] <= p["o"]:
        return "put"  # avalement baissier
    if lo >= 0.6 * rng and body <= 0.3 * rng:
        return "call"  # pin bar / marteau
    if up >= 0.6 * rng and body <= 0.3 * rng:
        return "put"  # étoile filante
    return None


def _no(msg):
    return {"ok": False, "score": 0, "direction": None, "conf": [msg]}


def analyse(cs):
    """cs : bougies fermées. Retourne toujours {'direction','score','conf','ok'} ; ok = tendance M5 alignée + (EMA alignées ou chandelier)."""
    if len(cs) < 130:
        return _no(f"{len(cs)} bougies (130 mini)")
    closes = [c["c"] for c in cs]
    e9, e21, e50 = (ema(closes, n)[-1] for n in (9, 21, 50))
    m5 = to_m5(cs)
    if len(m5) < 22:
        return _no("historique M5 insuffisant")
    m5c = [c["c"] for c in m5]
    t9, t21 = ema(m5c, 9)[-1], ema(m5c, 21)[-1]
    r = rsi(closes)
    h = macd_hist(closes)
    k, d = stoch(cs)
    a = atr_series(cs)
    lo_b, _, up_b = boll(closes)
    pat = pattern(cs)
    last = cs[-1]

    avg = sum(a[-50:]) / len(a[-50:])
    if a[-1] <= 0 or a[-1] < 0.5 * avg:
        return _no("marché plat")
    if (last["h"] - last["l"]) > 3 * a[-1]:
        return _no("bougie d'excès")

    cands = []
    for dr, s in (("call", 1), ("put", -1)):
        score, conf = 0, []
        trend = s * (e9 - e21) > 0 and s * (e21 - e50) > 0
        m5ok = s * (t9 - t21) > 0
        if trend:
            score += 20; conf.append("EMA")
        if m5ok:
            score += 15; conf.append("M5")
        if pat == dr:
            score += 15; conf.append("Chandelier")
        rz = (35 <= r[-1] <= 55 and r[-1] > r[-2]) if s == 1 else (45 <= r[-1] <= 65 and r[-1] < r[-2])
        if rz:
            score += 15; conf.append("RSI")
        if s * h[-1] > 0 and s * (h[-1] - h[-2]) > 0:
            score += 15; conf.append("MACD")
        cross = s * (k[-1] - d[-1]) > 0 and s * (k[-2] - d[-2]) <= 0
        if cross and ((k[-1] < 50) if s == 1 else (k[-1] > 50)):
            score += 10; conf.append("Stoch")
        touch = (last["l"] <= max(e21, lo_b + 0.3 * a[-1])) if s == 1 else (last["h"] >= min(e21, up_b - 0.3 * a[-1]))
        if touch:
            score += 10; conf.append("S/R")
        cands.append({"direction": dr, "score": score, "conf": conf, "ok": m5ok and (trend or pat == dr)})
    oks = [x for x in cands if x["ok"]]
    return max(oks or cands, key=lambda x: x["score"])


def backtest(cs, min_score, step=2, mg=3, warm=130):
    """Rejoue la stratégie : décision sur bougie i, entrée sur la bougie i+2, MG tous les `step` bougies."""
    st = {"n": 0, "direct": 0, "mg": [0] * mg, "loss": 0}
    i = warm
    while i < len(cs) - 2:
        r = analyse(cs[: i + 1])
        if not r["ok"] or r["score"] < min_score:
            i += 1
            continue
        e, out = i + 2, -1
        for k in range(mg + 1):
            j = e + k * step
            if j >= len(cs):
                return st
            c = cs[j]
            if (c["c"] > c["o"]) == (r["direction"] == "call") and c["c"] != c["o"]:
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
