import os
import re
from zoneinfo import ZoneInfo


def _ids(name):
    out = []
    for p in os.getenv(name, "").replace(";", ",").split(","):
        p = p.strip()
        if p.lstrip("-").isdigit():
            out.append(int(p))
    return out


def _int(name, default):
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return int(default)


BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = _int("ADMIN_ID", 0)
_ch = os.getenv("CHANNEL_ID", "").strip()
CHANNEL_ID = int(_ch) if _ch.lstrip("-").isdigit() else _ch
SSID = os.getenv("SSID", "")
SECRET_KEY = os.getenv("SECRET_KEY", "change-me")
AUTO_USERS = sorted(set(_ids("AUTO_USERS") + ([ADMIN_ID] if ADMIN_ID else [])))

TZ = ZoneInfo(os.getenv("TZ_NAME", "Africa/Abidjan"))
def _times(raw):
    """Accepte 15:00, 15h, 15h30, 9:00 ... ignore les morceaux invalides (jamais de plantage au démarrage)."""
    out = []
    for p in raw.replace(";", ",").split(","):
        m = re.fullmatch(r"\s*(\d{1,2})\s*(?:[:hH]\s*(\d{1,2})?)?[\s:hH]*", p)
        if not m:
            continue
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if 0 <= h < 24 and 0 <= mi < 60 and f"{h:02d}:{mi:02d}" not in out:
            out.append(f"{h:02d}:{mi:02d}")
    return sorted(out) or ["15:00", "20:00"]


SESSIONS = _times(os.getenv("SESSION_TIMES", "15:00,20:00"))
SESSION_LATEST = os.getenv("SESSION_LATEST", "22:30")
SIGNALS_PER_SESSION = _int("SIGNALS_PER_SESSION", 7)
SESSION_MAX_MIN = _int("SESSION_MAX_MIN", 90)
NO_SIGNAL_TIMEOUT_MIN = _int("NO_SIGNAL_TIMEOUT_MIN", 15)

PAIRS = [p.strip() for p in os.getenv(
    "PAIRS",
    "EURUSD_otc,GBPUSD_otc,USDJPY_otc,AUDUSD_otc,USDCAD_otc,EURJPY_otc,GBPJPY_otc,AUDCAD_otc,EURGBP_otc,"
    "NZDUSD_otc,USDCHF_otc,AUDJPY_otc,EURCHF_otc,CADJPY_otc,AUDCHF_otc,AUDNZD_otc,CADCHF_otc,CHFJPY_otc,"
    "EURNZD_otc,GBPAUD_otc,NZDJPY_otc",
).split(",") if p.strip()]

POCKET_CONNECTIONS = _int("POCKET_CONNECTIONS", 1)  # connexions Pocket Option en parallèle pour lire les marchés plus vite (1 à 4)
SIGNAL_LEAD = _int("SIGNAL_LEAD", 30)  # le signal part X secondes avant l'heure d'entrée
CONFIRM_BUDGET = _int("CONFIRM_BUDGET", 28)  # temps réservé à la re-vérification fraîche avant l'envoi
CONFIRM_TOP = _int("CONFIRM_TOP", 3)  # nb de candidates re-vérifiées à chaque minute
CACHE_MAX_AGE = _int("CACHE_MAX_AGE", 420)  # une analyse plus vieille que ça (s) est ignorée
ANNOUNCE_MIN = _int("ANNOUNCE_MIN", 10)  # message d'annonce X minutes avant la session (0 = désactivé)
ENGINE = os.getenv("ENGINE", "mixte").strip().lower()
MIN_SCORE = _int("MIN_SCORE", {"classique": 62, "comite": 40}.get(ENGINE, 58))
MIN_SCORE_FLOOR = _int("MIN_SCORE_FLOOR", {"classique": 42, "comite": 26}.get(ENGINE, 40))  # plancher du seuil
SCORE_DECAY = float(os.getenv("SCORE_DECAY", "4"))  # points perdus par minute sans signal
MIN_COMMITTEE = _int("MIN_COMMITTEE", 2)  # nb de sous-moteurs (tendance, rebond, cassure, stat) qui doivent être d'accord
MIN_CONFLUENCE = _int("MIN_CONFLUENCE", 3)  # nb mini de composants du moteur alignés
MIN_EDGE = _int("MIN_EDGE", 10)  # écart mini entre le score achat et le score vente
SESSION_TARGET_MIN = _int("SESSION_TARGET_MIN", 60)  # passé ce délai, le seuil tombe au plancher
MIN_PAYOUT = _int("MIN_PAYOUT", 80)
CANDLES = _int("CANDLES", 180)
DEBUG_RESULTS = _int("DEBUG_RESULTS", 1)  # 1 = le bot t'envoie en privé la bougie lue pour chaque résultat
RESULT_MODE = os.getenv("RESULT_MODE", "auto")  # auto = trade démo si le SSID est un compte démo, sinon lecture des bougies ; trade / candle pour forcer
SSID_IS_DEMO = '"isDemo":1' in SSID.replace(" ", "")
RESULT_STAKE = float(os.getenv("RESULT_STAKE", "1"))
MG_COUNT = _int("MG_COUNT", 3)
MG_STEP_MINUTES = _int("MG_STEP_MINUTES", 2)  # captures MCP : entrée 21h36 -> MG1 21h38 -> MG2 21h40 -> MG3 21h42

DATA_DIR = os.getenv("DATA_DIR", "data")
PORT = _int("PORT", 10000)


def display_name(asset: str) -> str:
    otc = asset.lower().endswith("_otc")
    base = asset[:-4] if otc else asset
    if len(base) == 6:
        base = f"{base[:3]}/{base[3:]}"
    return base.upper() + (" OTC" if otc else "")
