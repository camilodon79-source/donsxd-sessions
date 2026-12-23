"""Mémoire du bot : retient quelles paires et quelles confirmations ont donné des résultats, et ajuste les scores."""
from storage import load, save

Q = {0: 1.0}  # qualité d'un résultat : direct = 1, MG = 0.35, perdu = 0


def quality(stage):
    return 1.0 if stage == 0 else 0.35 if stage > 0 else 0.0


class Memory:
    def __init__(self):
        self.rows = load("memoire.json", [])
        self._agg()

    @staticmethod
    def _keys(asset, direction, tags):
        return [f"pair:{asset}", f"pairdir:{asset}:{direction}"] + [f"tag:{t}" for t in tags]

    def _agg(self):
        self.agg = {}
        for r in self.rows:
            for k in self._keys(r["a"], r["d"], r["t"]):
                n, s = self.agg.get(k, (0, 0.0))
                self.agg[k] = (n + 1, s + r["q"])
        self.base = sum(r["q"] for r in self.rows) / len(self.rows) if self.rows else 0.6

    def add(self, asset, direction, tags, stage):
        self.rows.append({"a": asset, "d": direction, "t": list(tags), "q": quality(stage), "s": stage})
        self.rows = self.rows[-3000:]
        save("memoire.json", self.rows)
        self._agg()

    def restore(self, rows):
        self.rows = list(rows)[-3000:]
        save("memoire.json", self.rows)
        self._agg()

    def blocked(self, asset):
        n, s = self.agg.get(f"pair:{asset}", (0, 0.0))
        return n >= 10 and s / n < 0.25

    def bonus(self, asset, r):
        """Points ajoutés/retirés au score selon les résultats passés (±12 max). Actif après 15 signaux."""
        if len(self.rows) < 15:
            return 0.0
        vals = []
        for k in self._keys(asset, r["direction"], r["conf"]):
            n, s = self.agg.get(k, (0, 0.0))
            if n < 5:
                continue
            rate = (s + self.base * 6) / (n + 6)
            vals.append((rate - self.base) * min(n, 20) / 20)
        if not vals:
            return 0.0
        return max(-12.0, min(12.0, 45 * sum(vals) / len(vals)))

    def summary(self):
        n = len(self.rows)
        if n == 0:
            return "🧠 MÉMOIRE vide : elle se remplit à chaque signal terminé."
        st = [r["s"] for r in self.rows]
        lines = [f"🧠 MÉMOIRE · {n} signaux", f"Directs : {st.count(0)} ({round(100 * st.count(0) / n)} %) · "
                 f"MG : {sum(1 for x in st if x > 0)} · Perdus : {sum(1 for x in st if x < 0)}"]
        if n < 15:
            lines.append("Pas encore active : elle ajuste les scores à partir de 15 signaux.")
        pairs = [(k[5:], v) for k, v in self.agg.items() if k.startswith("pair:") and v[0] >= 4]
        tags = [(k[4:], v) for k, v in self.agg.items() if k.startswith("tag:") and v[0] >= 6]
        fmt = lambda items, rev: [f"{a} : {round(100 * s / n_)} % ({n_})" for a, (n_, s) in
                                   sorted(items, key=lambda x: x[1][1] / x[1][0], reverse=rev)[:3]]
        if pairs:
            lines += ["Meilleures paires : " + " · ".join(fmt(pairs, True)), "Pires paires : " + " · ".join(fmt(pairs, False))]
        if tags:
            lines += ["Confirmations les plus fiables : " + " · ".join(fmt(tags, True)),
                      "Les moins fiables : " + " · ".join(fmt(tags, False))]
        lines.append("(pourcentage = qualité moyenne : direct 100, MG 35, perdu 0)")
        return "\n".join(lines)
