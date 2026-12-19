# DONSXD SESSIONS

Bot Telegram : sessions de signaux 1M à 15h et 20h (heure d'Abidjan), 7 signaux, MG1 à MG3, bilan de session, auto-trade réservé à la liste AUTO_USERS.

## Variables Render (obligatoires)
| Variable | Contenu |
|---|---|
| BOT_TOKEN | token BotFather |
| ADMIN_ID | ton ID Telegram (envoie /id au bot) |
| CHANNEL_ID | @nomducanal (public) ou -100xxxxxxxxxx (privé) ; le bot doit être ADMIN du canal avec droit de publier |
| SSID | ton SSID Pocket Option (sert aux données du marché) |
| AUTO_USERS | IDs de toi + tes 2 potes, séparés par des virgules |
| SECRET_KEY | une phrase secrète longue (chiffre les SSID de l'auto-trade) |

## Optionnelles
SESSION_TIMES (15:00,20:00) · SIGNALS_PER_SESSION (7) · MIN_SCORE (80) · MIN_PAYOUT (80) · PAIRS · MG_STEP_MINUTES (2) · NO_SIGNAL_TIMEOUT_MIN (15) · SESSION_LATEST (22:30) · TZ_NAME (Africa/Abidjan)

## Commandes
- Admin : /session (lance une session) · /session test (messages envoyés à toi seul) · /stopsession · /backtest EURUSD_otc 6 · /stats
- Auto-trade (toi + potes, en privé) : /ssid TON_SSID · /auto on|off · /montant 1 · /mg 2 · /mult 2.2 · /stop 10

## Important
- Render gratuit s'endort : crée un monitor UptimeRobot sur l'URL du service (toutes les 5 min) sinon les sessions de 15h/20h seront ratées.
- Les stats et SSID sont dans data/ : ils sont effacés à chaque redéploiement sur le plan gratuit.
- Si `pip install BinaryOptionsToolsV2` échoue, mets le wheel que tu as déjà dans le dépôt et remplace la ligne dans requirements.txt.
