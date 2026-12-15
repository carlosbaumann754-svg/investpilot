#!/bin/bash
# Monatliche Aktualisierung des IB-Gateways (R-B78, 15.12.2026, Carlos-Freigabe).
#
# Anlass: IBKR schaltete am 15.12.2026 die Gateway-Version 10.37 ab; das Image
# vom April kam nicht mehr rein, der Bot war 04:02-19:17 offline.
#
# Host-Cron: samstags 08:00 UTC (Boerse zu). Das Skript handelt nur am ERSTEN
# Samstag des Monats (Cron kann "erster Samstag" nicht direkt: Tag-des-Monats
# und Wochentag zusammen bedeuten in Cron ODER). Manuell: --jetzt.
#
# Ablauf: neues Image ziehen -> unveraendert? fertig. Sonst Gateway neu starten
# und Login pruefen; klappt er nicht, zurueck auf das bisherige Image.
# Meldung per Pushover ueber den Bot (eine Nachricht, nur wenn etwas passiert).
set -u
LOG=/opt/investpilot/logs/gateway_update.log
DIR=/opt/ib-gateway
IMG=gnzsnz/ib-gateway:stable

ts() { date -u +"%Y-%m-%d %H:%M:%S UTC"; }
log() { echo "[$(ts)] $*" >> "$LOG"; }
melde() {  # $1 = INFO|WARNING|ERROR, $2 = Text
    docker exec -e SENTRY_DSN= investpilot python3 -c \
        "import sys; from app.alerts import send_alert; send_alert(sys.argv[2], level=sys.argv[1])" \
        "$1" "$2" >/dev/null 2>&1 || log "Pushover-Versand fehlgeschlagen"
}
version() {
    docker image inspect "$1" --format '{{index .Config.Labels "org.opencontainers.image.version"}}' 2>/dev/null
}
login_ok() {  # wartet bis 5 Min auf den Login seit $1 (UTC-Zeitstempel)
    local i
    for i in $(seq 1 60); do
        sleep 5
        if docker logs --since "$1" ib-gateway 2>&1 | grep -q "IBC: Login has completed"; then
            return 0
        fi
    done
    return 1
}
neustart() {
    local start
    start=$(date -u +%Y-%m-%dT%H:%M:%S)
    docker compose up -d --force-recreate >> "$LOG" 2>&1
    login_ok "$start"
}

if [ "${1:-}" != "--jetzt" ] && [ "$(date -u +%-d)" -gt 7 ]; then
    exit 0
fi
cd "$DIR" || { log "Verzeichnis $DIR fehlt"; exit 1; }

ALT_ID=$(docker inspect --format '{{.Image}}' ib-gateway 2>/dev/null)
ALT_V=$(version "$ALT_ID")

if ! docker compose pull -q >> "$LOG" 2>&1; then
    log "Download fehlgeschlagen - Gateway bleibt auf $ALT_V"
    melde WARNING "Gateway-Update: Download der neuen Version fehlgeschlagen. Der Bot laeuft unveraendert mit Version $ALT_V weiter."
    exit 1
fi
NEU_ID=$(docker image inspect "$IMG" --format '{{.Id}}')
NEU_V=$(version "$IMG")

if [ "$NEU_ID" = "$ALT_ID" ]; then
    log "Gateway aktuell (Version $ALT_V) - nichts zu tun"
    exit 0
fi

log "Neue Version $NEU_V (bisher $ALT_V) - starte Gateway neu"
if neustart; then
    log "Login mit $NEU_V erfolgreich"
    docker image prune -f >> "$LOG" 2>&1
    melde INFO "Gateway automatisch aktualisiert: Version $ALT_V -> $NEU_V. Login erfolgreich, Bot laeuft."
    exit 0
fi

log "Login mit $NEU_V FEHLGESCHLAGEN - zurueck auf $ALT_V"
docker tag "$ALT_ID" "$IMG"
if neustart; then
    log "Zurueck auf $ALT_V, Login erfolgreich"
    melde WARNING "Gateway-Update auf $NEU_V gescheitert (Login klappte nicht) - automatisch zurueck auf $ALT_V, Bot laeuft wieder. Bitte bei Gelegenheit pruefen."
else
    log "Auch mit $ALT_V kein Login"
    melde ERROR "Gateway-Update: weder die neue ($NEU_V) noch die alte Version ($ALT_V) kommt bei IBKR rein. Bot ist offline - bitte pruefen (docker logs ib-gateway)."
fi
exit 1
