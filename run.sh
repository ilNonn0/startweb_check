#!/usr/bin/env bash
# Esegue startweb_check dentro il suo virtual environment:
# attiva .venv, lancia lo script con gli argomenti ricevuti, disattiva .venv
# e restituisce il codice di uscita dello script (0 ok, 1 errori nel cartellino,
# 2 esecuzione fallita).
#
# Uso:  ./run.sh [opzioni di startweb_check.py]
#       ./run.sh --mese prec --no-apri --silenzioso

set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$DIR/.venv"

if [ ! -f "$VENV/bin/activate" ]; then
    echo "ERRORE: virtual environment non trovato in $VENV. Esegui prima ./install.sh" >&2
    exit 2
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"
python "$DIR/startweb_check.py" "$@"
codice=$?
deactivate
exit "$codice"
