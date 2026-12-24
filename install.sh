#!/usr/bin/env bash
# Installa startweb_check in un virtual environment locale (.venv), senza
# toccare il Python di sistema. Facoltativamente configura cron.
#
#   ./install.sh                 crea .venv e installa le dipendenze
#   ./install.sh --cron          ... e aggiunge le esecuzioni automatiche a cron
#   ./install.sh --rimuovi-cron  toglie da cron le righe di startweb_check
#   ./install.sh --disinstalla   toglie le righe da cron e cancella .venv
#
# Variabili facoltative: PYTHON (interprete da usare, predefinito python3),
# STARTWEB_DIR (cartella dei dati, predefinita: sottocartella «dati» del progetto).

set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$DIR/.venv"
PY="${PYTHON:-python3}"
DATI="${STARTWEB_DIR:-$DIR/dati}"
MARCA="# startweb_check"

# crontab attuale senza le righe di startweb_check (letta per intero prima di
# riscriverla, così le altre righe dell'utente restano intatte)
crontab_pulita() {
    local attuale
    attuale="$(crontab -l 2>/dev/null || true)"
    if [ -n "$attuale" ]; then
        printf '%s\n' "$attuale" | grep -vF "$MARCA" || true
    fi
}

rimuovi_cron() {
    if command -v crontab >/dev/null 2>&1; then
        local resto
        resto="$(crontab_pulita)"
        if [ -n "$resto" ]; then printf '%s\n' "$resto" | crontab -; else crontab -r 2>/dev/null || true; fi
        echo "Righe di startweb_check rimosse da cron."
    fi
}

aggiungi_cron() {
    if ! command -v crontab >/dev/null 2>&1; then
        echo "ERRORE: crontab non disponibile su questo sistema." >&2
        exit 1
    fi
    local log="$DATI/log.txt"
    local run="$DIR/run.sh"
    # il primo del mese il mese appena chiuso, il 16 il mese in corso
    local riga1="0 9 1 * * \"$run\" --mese prec --no-apri --silenzioso >> \"$log\" 2>&1 $MARCA"
    local riga2="0 9 16 * * \"$run\" --no-apri --silenzioso >> \"$log\" 2>&1 $MARCA"
    local resto
    resto="$(crontab_pulita)"
    { if [ -n "$resto" ]; then printf '%s\n' "$resto"; fi; echo "$riga1"; echo "$riga2"; } | crontab -
    echo "Aggiunte a cron (crontab -l per vederle):"
    echo "  $riga1"
    echo "  $riga2"
}

case "${1:-}" in
    --rimuovi-cron)
        rimuovi_cron
        exit 0 ;;
    --disinstalla)
        rimuovi_cron
        rm -rf "$VENV"
        echo "Virtual environment rimosso. I dati in $DATI non sono stati toccati."
        exit 0 ;;
    ""|--cron) ;;
    *)
        echo "Opzione sconosciuta: $1 (usa --cron, --rimuovi-cron o --disinstalla)" >&2
        exit 1 ;;
esac

# --- controllo della versione di Python ---------------------------------------
if ! command -v "$PY" >/dev/null 2>&1; then
    echo "ERRORE: $PY non trovato. Installa Python 3.9 o successivo." >&2
    exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
    echo "ERRORE: serve Python 3.9 o successivo (trovato: $("$PY" --version 2>&1))." >&2
    exit 1
fi

# --- virtual environment e dipendenze -------------------------------------------
if [ ! -f "$VENV/bin/activate" ]; then
    echo "Creo il virtual environment in $VENV ..."
    "$PY" -m venv "$VENV"
fi
echo "Installo le dipendenze ..."
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$DIR/requirements.txt"
chmod +x "$DIR/run.sh"
mkdir -p "$DATI"
if [ ! -f "$DATI/profilo.yaml" ]; then
    cp "$DIR/profilo.esempio.yaml" "$DATI/profilo.yaml"
    echo "Creato $DATI/profilo.yaml: imposta la tua ipotesi oraria prima di usare «rendiconta»."
fi
echo "Installazione completata."

if [ "${1:-}" = "--cron" ]; then
    aggiungi_cron
fi

cat <<EOF

Passo successivo: salva utente e password (una sola volta)
  "$DIR/run.sh" --salva-credenziali --iddip <ID>

Poi, per controllare il mese corrente:
  "$DIR/run.sh"
EOF
