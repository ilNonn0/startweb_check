#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rendiconta — per ogni giorno di un periodo calcola le ore lavorate per la Scuola
(da rendicontare su progetti SSSA) e le ore indicative disponibili per attività
private (incarichi esterni autorizzati), partendo dal cartellino StartWeb.

Uso (attraverso run.sh, che attiva il virtual environment):
    ./run.sh rendiconta --dal 2026-11-01 --al 2026-12-31
    ./run.sh rendiconta --mese 2026-11
    ./run.sh rendiconta --dal 2026-01-01 --al 2026-06-30 --aggiorna

L'orario standard dei giorni di lavoro agile viene dal profilo dati/profilo.yaml
(ipotesi oraria della Scuola, ingresso, pausa). Se esiste dati/registro.csv (vedi
il comando registra, registra.py), mostra anche le ore già dichiarate, le residue e i controlli.

Codici di uscita: 0 nessun problema, 1 errori nel registro, 2 esecuzione fallita.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import sys
import unicodedata
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import startweb_check as sw
import registra as reg

FILE_PROFILO = sw.CARTELLA_DATI / "profilo.yaml"
CARTELLA_CACHE = sw.CARTELLA_DATI / "cache"

GIORNI = ["lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica"]
INGRESSO_MIN, INGRESSO_MAX = 8 * 60, 9 * 60 + 30   # flessibilità in ingresso
ORA_PAUSA = 13 * 60                                # inizio della pausa nei giorni di rientro
SOGLIA_RIENTRO = 6 * 60                            # oltre 6 ore il giorno ha il rientro
TIPI_LAVORO = {"OO", "SG", "SP", "ST"}             # voci di lavoro: ordinario e eccedenze
TIPI_ECCEDENZA = {"SG", "SP", "ST"}

# Le quattro articolazioni orarie della Scuola: durata del giorno «base» e del giorno
# «speciale» con le rispettive fasce di uscita (minuti dalla mezzanotte).
IPOTESI = {
    1: {"descr": "2 rientri: 3 giorni da 6 ore e 2 da 9 ore",
        "base": (360, (14 * 60, 15 * 60 + 30)), "speciale": (540, (17 * 60 + 30, 19 * 60 + 30)),
        "campo": "giorni_rientro", "quanti": 2, "predefinito": None},
    2: {"descr": "3 rientri: 2 giorni da 6 ore e 3 da 8 ore",
        "base": (360, (14 * 60, 15 * 60 + 30)), "speciale": (480, (16 * 60 + 30, 18 * 60 + 30)),
        "campo": "giorni_rientro", "quanti": 3, "predefinito": None},
    3: {"descr": "4 rientri: 1 giorno da 5 ore e 4 da 7:45",
        "base": (465, (16 * 60 + 15, 18 * 60 + 15)), "speciale": (300, (13 * 60, 14 * 60 + 30)),
        "campo": "giorno_corto", "quanti": 1, "predefinito": ["venerdi"]},
    4: {"descr": "5 rientri: 4 giorni da 7 ore e 1 da 8 ore",
        "base": (420, (16 * 60, 17 * 60 + 30)), "speciale": (480, (17 * 60, 18 * 60 + 30)),
        "campo": "giorno_lungo", "quanti": 1, "predefinito": None},
}


# --------------------------------------------------------------------------
# Profilo
# --------------------------------------------------------------------------

@dataclass
class Profilo:
    ipotesi: int
    settimana: dict                 # 0..4 -> (durata, (uscita_min, uscita_max))
    ingresso_agile: int
    pausa_agile: int
    limite_privato: Optional[int]
    avvisi: list = field(default_factory=list)

    def descrizione(self) -> str:
        speciali = [GIORNI[i] for i, (d, _) in self.settimana.items()
                    if d == IPOTESI[self.ipotesi]["speciale"][0]]
        return f"ipotesi {self.ipotesi} ({IPOTESI[self.ipotesi]['descr']}; " \
               f"{', '.join(speciali)}: {sw.hm(IPOTESI[self.ipotesi]['speciale'][0])})"


def _normalizza_giorno(nome) -> int:
    s = unicodedata.normalize("NFKD", str(nome)).encode("ascii", "ignore").decode().strip().lower()
    for i, g in enumerate(GIORNI[:5]):
        if s == g or s == g[:3]:
            return i
    raise sw.StartWebError(f"Giorno «{nome}» non valido nel profilo: usa lunedi, martedi, "
                           "mercoledi, giovedi o venerdi.")


def _minuti(valore, campo: str, ammetti_null: bool = False) -> Optional[int]:
    """'09:00' -> 540. Un intero fino a 24 vale come ore, oltre come minuti
    (YAML legge 9:00 senza virgolette come 540)."""
    if valore is None:
        if ammetti_null:
            return None
        raise sw.StartWebError(f"Manca il valore di «{campo}» nel profilo.")
    if isinstance(valore, bool):
        raise sw.StartWebError(f"Valore non valido per «{campo}»: {valore}")
    if isinstance(valore, int):
        return valore * 60 if valore <= 24 else valore
    s = str(valore).strip()
    if s.lower() in ("null", "none", "no", "nessuno") and ammetti_null:
        return None
    try:
        h, m = s.split(":")
        return int(h) * 60 + int(m)
    except ValueError:
        raise sw.StartWebError(f"Orario non valido per «{campo}»: «{valore}» (usa \"HH:MM\").")


def finestra_agile(durata: int, ingresso: int, pausa: int) -> tuple:
    """Orario stimato di un giorno di lavoro agile: ingresso + ore del giorno,
    più la pausa alle 13:00 nei giorni con rientro."""
    fine = ingresso + durata + (pausa if durata > SOGLIA_RIENTRO else 0)
    return ingresso, fine


def carica_profilo(percorso: Path = None) -> Profilo:
    percorso = Path(percorso or FILE_PROFILO)
    if not percorso.exists():
        raise sw.StartWebError(
            f"Profilo orario non trovato: {percorso}. Copia profilo.esempio.yaml in "
            f"{FILE_PROFILO} (lo fa anche ./install.sh) e imposta la tua ipotesi oraria.")
    try:
        import yaml
    except ImportError:
        raise sw.StartWebError("Manca il pacchetto PyYAML: rilancia ./install.sh")
    try:
        dati = yaml.safe_load(percorso.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as ex:
        raise sw.StartWebError(f"Profilo {percorso} non leggibile: {ex}")

    orario = dati.get("orario") or {}
    try:
        ip = int(orario.get("ipotesi"))
    except (TypeError, ValueError):
        ip = None
    if ip not in IPOTESI:
        raise sw.StartWebError("Nel profilo «orario: ipotesi» deve valere 1, 2, 3 o 4.")
    regola = IPOTESI[ip]
    scelti = orario.get(regola["campo"], regola["predefinito"])
    if scelti is None:
        raise sw.StartWebError(f"Con l'ipotesi {ip} indica nel profilo «{regola['campo']}» "
                               f"({regola['quanti']} giorni).")
    if not isinstance(scelti, list):
        scelti = [scelti]
    speciali = {_normalizza_giorno(x) for x in scelti}
    if len(speciali) != regola["quanti"]:
        raise sw.StartWebError(f"Con l'ipotesi {ip} «{regola['campo']}» deve contenere "
                               f"{regola['quanti']} giorni diversi (trovati: {len(speciali)}).")
    settimana = {i: (regola["speciale"] if i in speciali else regola["base"]) for i in range(5)}

    agile = dati.get("lavoro_agile") or {}
    ingresso = _minuti(agile.get("ingresso", "09:00"), "lavoro_agile: ingresso")
    pausa = int(agile.get("pausa_minuti", 30))
    privati = dati.get("attivita_private") or {}
    limite = _minuti(privati.get("limite_giornaliero", "13:00"),
                     "attivita_private: limite_giornaliero", ammetti_null=True)

    p = Profilo(ip, settimana, ingresso, pausa, limite)
    if not INGRESSO_MIN <= ingresso <= INGRESSO_MAX:
        p.avvisi.append(f"Ingresso del lavoro agile {sw.orario(ingresso)} fuori dalla flessibilità "
                        f"{sw.orario(INGRESSO_MIN)}-{sw.orario(INGRESSO_MAX)}.")
    if not sw.PAUSA_MINIMA <= pausa <= sw.PAUSA_MASSIMA:
        p.avvisi.append(f"Pausa del lavoro agile di {pausa} min fuori dall'intervallo "
                        f"{sw.PAUSA_MINIMA}-{sw.PAUSA_MASSIMA} min.")
    for i, (durata, (u1, u2)) in settimana.items():
        _, fine = finestra_agile(durata, ingresso, pausa)
        if not u1 <= fine <= u2:
            p.avvisi.append(f"{GIORNI[i].capitalize()}: con ingresso {sw.orario(ingresso)} l'uscita "
                            f"stimata ({sw.orario(fine)}) è fuori dalla fascia "
                            f"{sw.orario(u1)}-{sw.orario(u2)} dell'ipotesi {ip}.")
    return p


# --------------------------------------------------------------------------
# Calcolo per giorno
# --------------------------------------------------------------------------

@dataclass
class GiornoOre:
    data: dt.date
    stato: str
    tipo: str
    elaborato: bool
    teorico: Optional[int] = None
    inizio: Optional[int] = None    # inizio del lavoro per la Scuola
    fine: Optional[int] = None      # fine del lavoro per la Scuola
    stimato: str = ""               # orario stimato: "lavoro agile" o "missione a giornata"
    lavorate: int = 0               # ore lavorate per la Scuola
    ordinarie: int = 0
    eccedenti: int = 0
    assenze: list = field(default_factory=list)
    private: Optional[int] = None   # ore indicative per attività private (None = senza tetto)
    note: list = field(default_factory=list)
    # dal registro delle ore dichiarate
    dich_sssa: int = 0              # dichiarate + proposte (occupano comunque le ore)
    dich_private: int = 0
    prop_sssa: int = 0              # di cui proposte, da confermare
    prop_private: int = 0
    progetti: list = field(default_factory=list)     # [(etichetta, tipo, minuti)]; etichetta con «(proposta)»
    problemi: list = field(default_factory=list)     # [(livello, testo)]

    @property
    def residue_sssa(self) -> int:
        return max(0, self.lavorate - self.dich_sssa)

    @property
    def residue_private(self) -> Optional[int]:
        return None if self.private is None else max(0, self.private - self.dich_private)

    @property
    def fasce_private(self) -> str:
        if not self.elaborato:
            return ""
        if self.inizio is None:
            return "tutta la giornata"
        return f"prima delle {sw.orario(self.inizio)}, dopo le {sw.orario(self.fine)}"


def _senza_codice(descr: str) -> str:
    parti = descr.split(" ", 1)
    return parti[1] if len(parti) == 2 and parti[0].isdigit() else descr


def calcola_giorno(g: sw.Giorno, prof: Profilo, oggi: dt.date) -> GiornoOre:
    elaborato = g.elaborato and g.data < oggi
    r = GiornoOre(g.data, g.stato, "", elaborato, g.teorico)
    if not elaborato:
        r.tipo = "da elaborare"
        return r

    r.ordinarie = sum(v for _, v, t in g.voci if t == "OO")
    r.eccedenti = sum(v for _, v, t in g.voci if t in TIPI_ECCEDENZA)
    r.lavorate = r.ordinarie + r.eccedenti
    r.assenze = [f"{_senza_codice(d).lower()} {sw.hm(v)}" for d, v, t in g.voci if t == "AA" and v]

    intervalli = list(g.coppie)
    intervalli += [(x["inizio"], x["fine"]) for x in g.giustificativi
                   if "MISSIONE" in x["descr"].upper() and "RECUP" not in x["descr"].upper()
                   and x["inizio"] is not None and x["inizio"] >= 0 and x["fine"] is not None]
    agile = g.minuti_voce("LAVORO AGILE")
    missione_giornata = g.minuti_voce("MISSIONE A GIORN")
    if (agile or missione_giornata) and not intervalli:
        # nessun orario sul portale: finestra stimata dal profilo, come per il lavoro agile
        intervalli = [finestra_agile(agile + missione_giornata, prof.ingresso_agile, prof.pausa_agile)]
        r.stimato = "lavoro agile" if agile else "missione a giornata"
    if intervalli:
        r.inizio, r.fine = min(i for i, _ in intervalli), max(f for _, f in intervalli)

    tipi = []
    if g.coppie:
        tipi.append("sede")
    if g.minuti_voce(*sw.VOCI_MISSIONE):
        tipi.append("missione")
    if agile:
        tipi.append("lavoro agile")
    if not tipi:
        principali = [_senza_codice(d).lower() for d, v, t in g.voci
                      if t == "AA" and v and "IN DIFETTO" not in d.upper()]
        if principali:
            tipi.append(principali[0])
        elif g.teorico:
            tipi.append("senza presenze")
        else:
            tipi.append("festivo/riposo")
    r.tipo = ", ".join(tipi)

    if prof.limite_privato is not None:
        r.private = max(0, prof.limite_privato - r.lavorate)

    if g.stato.upper().startswith("CORR"):
        r.note.append("giornata in correzione sul portale")
    for an in g.anomalie:
        r.note.append(f"anomalia: {an['descr']}")
    if r.stimato:
        r.note.append(f"orario stimato dal profilo ({r.stimato})")
    if g.data.weekday() < 5 and g.teorico:
        atteso = prof.settimana[g.data.weekday()][0]
        if g.teorico != atteso:
            r.note.append(f"teorico {sw.hm(g.teorico)} diverso dall'ipotesi {prof.ipotesi} "
                          f"({sw.hm(atteso)})")
    return r


# --------------------------------------------------------------------------
# Registro delle ore dichiarate
# --------------------------------------------------------------------------

def applica_registro(giorni: list, voci: list, prof: Profilo) -> list:
    """Assegna ai giorni le ore del registro e segnala i problemi.
    Restituisce le voci del registro che cadono in giorni non presenti nel periodo."""
    per_data = {g.data: g for g in giorni}
    fuori = []
    for v in voci:
        g = per_data.get(v.data)
        if g is None:
            fuori.append(v)
            continue
        g.progetti.append((v.progetto + (" (proposta)" if v.proposta else ""), v.tipo, v.minuti))
        if v.tipo == "sssa":
            g.dich_sssa += v.minuti
            g.prop_sssa += v.minuti if v.proposta else 0
        else:
            g.dich_private += v.minuti
            g.prop_private += v.minuti if v.proposta else 0
    for g in giorni:
        if not g.progetti:
            continue
        sssa = ", ".join(f"{p} {sw.hm(m)}" for p, t, m in g.progetti if t == "sssa")
        if not g.elaborato:
            g.problemi.append((sw.INFO, "ore dichiarate in un giorno non ancora elaborato dal portale: "
                                        "ricontrolla dopo l'elaborazione"))
            continue
        if g.dich_sssa and not g.lavorate:
            g.problemi.append((sw.ERRORE, f"ore su progetti SSSA ({sssa}) in un giorno senza lavoro per "
                                          f"la Scuola ({g.tipo})"))
        elif g.dich_sssa > g.lavorate:
            g.problemi.append((sw.ERRORE, f"ore su progetti SSSA ({sssa}) oltre le ore lavorate "
                                          f"({sw.hm(g.dich_sssa)} su {sw.hm(g.lavorate)})"))
        totale = g.lavorate + g.dich_private
        if totale > 24 * 60:
            g.problemi.append((sw.ERRORE, f"Scuola {sw.hm(g.lavorate)} + attività private "
                                          f"{sw.hm(g.dich_private)}: oltre 24 ore"))
        elif g.dich_private and prof.limite_privato is not None and totale > prof.limite_privato:
            g.problemi.append((sw.ATTENZIONE, f"Scuola {sw.hm(g.lavorate)} + attività private "
                                              f"{sw.hm(g.dich_private)} = {sw.hm(totale)}, oltre il tetto "
                                              f"prudenziale di {sw.hm(prof.limite_privato)}"))
    return fuori


def per_progetto(giorni: list) -> list:
    """[(tipo, progetto, anno, mese, minuti)] ordinati."""
    tot = {}
    for g in giorni:
        for p, t, m in g.progetti:
            k = (t, p, g.data.year, g.data.month)
            tot[k] = tot.get(k, 0) + m
    return [(*k, v) for k, v in sorted(tot.items())]


# --------------------------------------------------------------------------
# Proposta di rendicontazione
# --------------------------------------------------------------------------

GIORNI_BREVI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]


@dataclass
class Proposta:
    progetto: str
    tipo: str
    richieste: int
    voci: list = field(default_factory=list)
    giorni_utili: int = 0
    disponibili: int = 0
    sostituite: int = 0

    @property
    def proposte(self) -> int:
        return sum(v.minuti for v in self.voci)


def pasqua(anno: int) -> dt.date:
    """Domenica di Pasqua (calendario gregoriano)."""
    a, b, c = anno % 19, anno // 100, anno % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    mese = (h + l - 7 * m + 114) // 31
    giorno = (h + l - 7 * m + 114) % 31 + 1
    return dt.date(anno, mese, giorno)


FESTE_NAZIONALI = [(1, 1), (1, 6), (4, 25), (5, 1), (6, 2), (8, 15), (11, 1), (12, 8), (12, 25), (12, 26)]


def feriale(data: dt.date) -> bool:
    """Giorno lavorativo di calendario: da lunedì a venerdì, escluse le festività nazionali.
    Il santo patrono non è escluso perché è una festa locale."""
    if data.weekday() >= 5 or (data.month, data.day) in FESTE_NAZIONALI:
        return False
    return data != pasqua(data.year) + dt.timedelta(days=1)


def filtro_giorni(testo: Optional[str], tipo: str = "sssa"):
    """'lun,mer,ven', 'lavorativi', 'liberi' o combinazioni -> funzione GiornoOre -> bool.

    «lavorativi» dipende dal tipo: per i progetti sssa sono i giorni con lavoro per la Scuola
    (sede, lavoro agile, missione); per le attività private sono i giorni feriali di calendario,
    da lunedì a venerdì escluse le festività nazionali, comprese ferie, scioperi e patrono.
    «liberi» è il complemento."""
    if not testo:
        return lambda g: True
    settimana, categorie = set(), set()
    for parola in (x.strip().lower() for x in testo.split(",") if x.strip()):
        parola = unicodedata.normalize("NFKD", parola).encode("ascii", "ignore").decode()
        if parola[:3] in GIORNI_BREVI:
            settimana.add(GIORNI_BREVI.index(parola[:3]))
        elif parola in ("lavorativi", "liberi"):
            categorie.add(parola)
        else:
            raise sw.StartWebError(f"--giorni: «{parola}» non valido (usa lun..dom, lavorativi, liberi).")

    def ok(g) -> bool:
        if settimana and g.data.weekday() not in settimana:
            return False
        lavorativo = feriale(g.data) if tipo == "privata" else g.lavorate > 0
        if categorie and ("lavorativi" if lavorativo else "liberi") not in categorie:
            return False
        return True
    return ok


def capacita(g: GiornoOre, tipo: str, prof: Profilo, max_giorno: Optional[int], solo_ordinarie: bool,
             progetto: str = "") -> int:
    """Minuti ancora proponibili nel giorno per il progetto. Il massimo giornaliero comprende
    le ore già dichiarate sullo stesso progetto in quel giorno."""
    if not g.elaborato:
        return 0
    if tipo == "sssa":
        base = (g.ordinarie if solo_ordinarie else g.lavorate) - g.dich_sssa
    elif prof.limite_privato is not None:
        base = prof.limite_privato - g.lavorate - g.dich_private
    else:
        base = max_giorno - g.dich_private      # max_giorno obbligatorio senza tetto
    if max_giorno is not None:
        gia = sum(m for p, _, m in g.progetti if p == progetto)
        base = min(base, max_giorno - gia)
    return max(0, base)


def distribuisci(capacita_unita: list, unita: int, strategia: str) -> list:
    """Distribuisce `unita` blocchi sui giorni senza superarne la capacità.
    uniforme: stesso numero di blocchi al giorno, quelli in più sparsi nel periodo;
    riempi: dal primo giorno in avanti, ogni giorno fino alla sua capacità."""
    n = len(capacita_unita)
    assegnati = [0] * n
    resto = unita
    if strategia == "riempi":
        for i in range(n):
            presi = min(capacita_unita[i], resto)
            assegnati[i], resto = presi, resto - presi
        return assegnati
    livello = 0
    while resto > 0:
        candidati = [i for i in range(n) if capacita_unita[i] > livello]
        if not candidati:
            break
        if len(candidati) <= resto:
            for i in candidati:
                assegnati[i] += 1
            resto -= len(candidati)
            livello += 1
        else:
            m = len(candidati)
            for j in range(resto):                      # blocchi rimasti, distanziati nel periodo
                assegnati[candidati[int((j + 0.5) * m / resto)]] += 1
            resto = 0
    return assegnati


def proponi(giorni: list, prof: Profilo, progetto: str, tipo: str, minuti: int, blocco: int = 60,
            max_giorno: Optional[int] = None, strategia: str = "uniforme", filtro=None,
            solo_ordinarie: bool = False, attivita: str = "", oggi: dt.date = None) -> Proposta:
    """Propone una rendicontazione di `minuti` sul progetto, nei giorni con ore disponibili
    (al netto del registro), a blocchi di `blocco` minuti."""
    if tipo == "privata" and prof.limite_privato is None and max_giorno is None:
        raise sw.StartWebError("Senza tetto per le attività private indica --max-giorno "
                               "(ore massime al giorno sull'incarico).")
    if blocco <= 0 or minuti <= 0:
        raise sw.StartWebError("--ore e --blocco devono essere maggiori di zero.")
    filtro = filtro or (lambda g: True)
    utili = [g for g in giorni if filtro(g)]
    cap = [capacita(g, tipo, prof, max_giorno, solo_ordinarie, progetto) // blocco for g in utili]
    unita = round(minuti / blocco)
    assegnati = distribuisci(cap, unita, strategia)
    fonte = f"proposta {(oggi or dt.date.today()).isoformat()}"
    p = Proposta(progetto, tipo, minuti, giorni_utili=sum(1 for c in cap if c),
                 disponibili=sum(cap) * blocco)
    p.voci = [reg.Voce(g.data, progetto, tipo, a * blocco, attivita, fonte, "", reg.PROPOSTA)
              for g, a in zip(utili, assegnati) if a]
    return p


def testo_proposta(p: Proposta, blocco: int, strategia: str, max_giorno: Optional[int], prova: bool,
                   file_registro: Path) -> str:
    righe = [f"PROPOSTA per {p.progetto} ({p.tipo}): richieste {sw.hm(p.richieste)}, "
             f"proposte {sw.hm(p.proposte)} su {len(p.voci)} giorni "
             f"(strategia {strategia}, blocchi da {sw.hm(blocco)}"
             + (f", max {sw.hm(max_giorno)} al giorno" if max_giorno else "") + ")"]
    if p.sostituite:
        righe.append(f"Sostituite {p.sostituite} voci della proposta precedente di {p.progetto}.")
    mesi = {}
    for v in p.voci:
        mesi[(v.data.year, v.data.month)] = mesi.get((v.data.year, v.data.month), 0) + v.minuti
    for (a, m), minuti in sorted(mesi.items()):
        righe.append(f"  {sw.NOMI_MESI[m - 1]} {a}: {sw.hm(minuti)}")
    if p.proposte < p.richieste:
        righe.append(f"ATTENZIONE: nel periodo ci sono solo {sw.hm(p.disponibili)} disponibili "
                     f"(a blocchi da {sw.hm(blocco)}): mancano {sw.hm(p.richieste - p.proposte)}. "
                     "Allarga il periodo o i giorni ammessi, oppure riduci il blocco.")
    elif p.proposte != p.richieste:
        righe.append(f"Nota: {sw.hm(p.richieste)} arrotondate a blocchi da {sw.hm(blocco)}.")
    if prova:
        righe.append("(--prova: registro non modificato)")
    elif p.voci:
        righe.append(f"Scritte nel registro ({file_registro}) con stato «proposta»: controllale e "
                     f"modificale, poi  ./run.sh registra conferma --progetto {p.progetto}")
    return "\n".join(righe)


def problemi(giorni: list) -> list:
    """[(livello, data, testo)] ordinati per gravità e data."""
    out = [(liv, g.data, t) for g in giorni for liv, t in g.problemi]
    return sorted(out, key=lambda x: (sw.ORDINE_LIVELLI[x[0]], x[1]))


# --------------------------------------------------------------------------
# Dati: cache dei mesi e download
# --------------------------------------------------------------------------

def mesi_periodo(dal: dt.date, al: dt.date) -> list:
    out, a, m = [], dal.year, dal.month
    while (a, m) <= (al.year, al.month):
        out.append((a, m))
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return out


def file_cache(anno: int, mese: int) -> Path:
    return CARTELLA_CACHE / f"cartellino_{anno}-{mese:02d}.json"


def _da_archivio(anno: int, mese: int) -> Optional[dict]:
    """Ultimo cartellino del mese già scaricato dal controllo mensile, se c'è."""
    cartella = sw.CARTELLA_DATI / "archivio" / f"{anno}-{mese:02d}"
    if not cartella.exists():
        return None
    for run in sorted((p for p in cartella.iterdir() if p.is_dir()), reverse=True):
        f = run / "cartellino.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"), strict=False)
    return None


def mese_chiuso(raw: dict, anno: int, mese: int, oggi: dt.date) -> bool:
    if sw.ultimo_giorno(anno, mese) >= oggi:
        return False
    giorni, _ = sw.leggi_cartellino(raw)
    return bool(giorni) and all(g.elaborato and not g.stato.upper().startswith("CORR") for g in giorni)


def ottieni_cartellini(mesi: list, oggi: dt.date, aggiorna: bool, offline: bool, log=print) -> dict:
    dati, da_scaricare = {}, []
    for a, m in mesi:
        raw = None
        f = file_cache(a, m)
        if f.exists():
            raw = json.loads(f.read_text(encoding="utf-8"), strict=False)
        elif (arch := _da_archivio(a, m)) is not None:
            raw = arch
        if raw is not None and (offline or (not aggiorna and mese_chiuso(raw, a, m, oggi))):
            dati[(a, m)] = raw
        elif offline:
            raise sw.StartWebError(f"Modalità --offline: nessun dato salvato per {a}-{m:02d}.")
        else:
            da_scaricare.append((a, m))
    if da_scaricare:
        cfg = sw.carica_config()
        if not cfg.get("utente") or not cfg.get("iddip"):
            raise sw.StartWebError("Utente o ID dipendente non configurati: esegui prima "
                                   "./run.sh --salva-credenziali --iddip <ID>")
        client = sw.StartWeb()
        client.login(cfg["utente"], sw.password_per(cfg["utente"]))
        CARTELLA_CACHE.mkdir(parents=True, exist_ok=True)
        for a, m in da_scaricare:
            log(f"Scarico il cartellino di {sw.NOMI_MESI[m - 1]} {a}...")
            raw = client.cartellino(int(cfg["iddip"]), dt.date(a, m, 1), sw.ultimo_giorno(a, m))
            file_cache(a, m).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            dati[(a, m)] = raw
    return dati


# --------------------------------------------------------------------------
# Riepiloghi e report
# --------------------------------------------------------------------------

def riepiloga(giorni: list) -> dict:
    el = [g for g in giorni if g.elaborato]
    return {
        "giorni": len(giorni), "elaborati": len(el),
        "da_elaborare": sum(1 for g in giorni if not g.elaborato),
        "lavorate": sum(g.lavorate for g in el), "ordinarie": sum(g.ordinarie for g in el),
        "eccedenti": sum(g.eccedenti for g in el),
        "sede": sum(1 for g in el if "sede" in g.tipo),
        "agile": sum(1 for g in el if "lavoro agile" in g.tipo),
        "missione": sum(1 for g in el if "missione" in g.tipo),
        "con_lavoro": sum(1 for g in el if g.lavorate),
        "private": None if any(g.private is None for g in el) else sum(g.private for g in el),
        # ore private nei giorni con lavoro per la Scuola e nei giorni liberi
        # (weekend, festivi, ferie, assenze)
        "private_lavorativi": None if any(g.private is None for g in el)
        else sum(g.private for g in el if g.lavorate),
        "private_liberi": None if any(g.private is None for g in el)
        else sum(g.private for g in el if not g.lavorate),
        "liberi": sum(1 for g in el if not g.lavorate),
        "dich_sssa": sum(g.dich_sssa - g.prop_sssa for g in giorni),
        "dich_private": sum(g.dich_private - g.prop_private for g in giorni),
        "prop_sssa": sum(g.prop_sssa for g in giorni),
        "prop_private": sum(g.prop_private for g in giorni),
        "residue_sssa": sum(g.residue_sssa for g in el),
    }


def _per_mese(giorni: list) -> list:
    gruppi = {}
    for g in giorni:
        gruppi.setdefault((g.data.year, g.data.month), []).append(g)
    return [(k, riepiloga(v)) for k, v in sorted(gruppi.items())]


def testo_console(giorni, prof, dal, al) -> str:
    t = riepiloga(giorni)
    righe = [f"RENDICONTAZIONE ORE {dal:%d/%m/%Y} - {al:%d/%m/%Y}",
             f"Profilo orario: {prof.descrizione()}", ""]
    def priv(r):
        if r["private"] is None:
            return "private senza tetto"
        return (f"private max {sw.hm(r['private_lavorativi'])} nei giorni lavorati "
                f"+ {sw.hm(r['private_liberi'])} nei {r['liberi']} giorni liberi")

    for (a, m), r in _per_mese(giorni):
        righe.append(f"{sw.NOMI_MESI[m - 1]:>9} {a}: SSSA {sw.hm(r['lavorate']):>7} "
                     f"(ordinarie {sw.hm(r['ordinarie'])}, eccedenti {sw.hm(r['eccedenti'])}) · {priv(r)}"
                     + (f" · {r['da_elaborare']} gg da elaborare" if r["da_elaborare"] else ""))
    righe += ["", f"Totale: SSSA {sw.hm(t['lavorate'])} in {t['con_lavoro']} giorni "
                  f"(sede {t['sede']}, lavoro agile {t['agile']}, missione {t['missione']}); {priv(t)}"]
    if any(g.progetti for g in giorni):
        prop = lambda k: f" + {sw.hm(t[k])} proposte" if t[k] else ""    # noqa: E731
        righe += ["", f"Registro: dichiarate {sw.hm(t['dich_sssa'])}{prop('prop_sssa')} su progetti SSSA "
                      f"(residue {sw.hm(t['residue_sssa'])}) e {sw.hm(t['dich_private'])}{prop('prop_private')} "
                      "su attività private"]
        for tipo, prog, a, m, minuti in per_progetto(giorni):
            righe.append(f"  {tipo:<8} {prog:<20} {sw.NOMI_MESI[m - 1]} {a}: {sw.hm(minuti)}")
        pr = problemi(giorni)
        n = {lv: sum(1 for x in pr if x[0] == lv) for lv in sw.ORDINE_LIVELLI}
        righe += ["", f"Controlli sul registro: {n[sw.ERRORE]} errori, {n[sw.ATTENZIONE]} da verificare, "
                      f"{n[sw.INFO]} informazioni"]
        for liv, d, testo in pr:
            if liv != sw.INFO:
                righe.append(f"  [{liv}] {sw.fmt_data(d)}/{d.year}: {testo}")
    if prof.avvisi:
        righe += ["", "Avvisi sul profilo:"] + [f"  - {x}" for x in prof.avvisi]
    return "\n".join(righe)


def report_html(giorni, prof, dal, al, oggi) -> str:
    e = html.escape
    t = riepiloga(giorni)
    titolo = f"Ore rendicontabili {dal:%d/%m/%Y} - {al:%d/%m/%Y}"
    priv_lav = "senza tetto" if t["private"] is None else sw.hm(t["private_lavorativi"])
    priv_lib = "senza tetto" if t["private"] is None else sw.hm(t["private_liberi"])
    out = [f"<!DOCTYPE html><html lang='it'><head><meta charset='utf-8'><title>{titolo}</title>"
           f"<style>{sw._CSS}</style></head><body>",
           f"<h1>{titolo}</h1>",
           f"<p class='sub'>Analisi del {oggi:%d/%m/%Y} · profilo orario: {e(prof.descrizione())} · "
           f"lavoro agile stimato con ingresso {sw.orario(prof.ingresso_agile)}"
           + (f" · tetto prudenziale giornaliero {sw.hm(prof.limite_privato)}"
              if prof.limite_privato is not None else " · nessun tetto per le attività private")
           + "</p>",
           "<div class='kpi'>",
           f"<div>Ore SSSA<b>{sw.hm(t['lavorate'])}</b></div>",
           f"<div>di cui ordinarie<b>{sw.hm(t['ordinarie'])}</b></div>",
           f"<div>di cui eccedenti<b>{sw.hm(t['eccedenti'])}</b></div>",
           f"<div>Giorni lavorati<b>{t['con_lavoro']}</b></div>",
           f"<div>Private nei giorni lavorati (max)<b>{priv_lav}</b></div>",
           f"<div>Private nei {t['liberi']} giorni liberi (max)<b>{priv_lib}</b></div></div>"]
    con_registro = any(g.progetti for g in giorni)
    if con_registro:
        out.append("<div class='kpi'>"
                   f"<div>Dichiarate SSSA<b>{sw.hm(t['dich_sssa'])}</b></div>"
                   + (f"<div>Proposte SSSA<b>{sw.hm(t['prop_sssa'])}</b></div>" if t["prop_sssa"] else "")
                   + f"<div>Residue SSSA<b>{sw.hm(t['residue_sssa'])}</b></div>"
                   f"<div>Dichiarate private<b>{sw.hm(t['dich_private'])}</b></div>"
                   + (f"<div>Proposte private<b>{sw.hm(t['prop_private'])}</b></div>" if t["prop_private"] else "")
                   + "</div>")
        if t["prop_sssa"] or t["prop_private"]:
            out.append("<div class='seg ATTENZIONE'><p><b>Ci sono ore proposte da confermare.</b> "
                       "Controlla le righe «(proposta)» qui sotto e nel registro (dati/registro.csv), "
                       "modifica o cancella quelle che non vanno, poi conferma con "
                       "<code>./run.sh registra conferma --progetto NOME</code>.</p></div>")
        pr = problemi(giorni)
        out.append("<h2>Controlli sul registro</h2>")
        if not pr:
            out.append("<p>Nessun problema: le ore dichiarate sono compatibili con il cartellino.</p>")
        for liv, d, testo in pr:
            out.append(f"<div class='seg {liv}'><p><span class='lv'>{liv}</span> "
                       f"{sw.fmt_data(d)}/{d.year} · {e(testo)}</p></div>")
        out.append("<h2>Ore dichiarate per progetto</h2><table><tr><th>Tipo</th><th>Progetto</th>"
                   "<th>Mese</th><th>Ore</th></tr>")
        for tipo, prog, a, m, minuti in per_progetto(giorni):
            out.append(f"<tr><td>{tipo}</td><td>{e(prog)}</td><td>{sw.NOMI_MESI[m - 1]} {a}</td>"
                       f"<td class='n'>{sw.hm(minuti)}</td></tr>")
        out.append("</table>")
    if prof.avvisi:
        out.append("<div class='seg ATTENZIONE'><p><b>Avvisi sul profilo</b></p>"
                   + "".join(f"<p>{e(x)}</p>" for x in prof.avvisi) + "</div>")
    out.append("<h2>Riepilogo per mese</h2><table><tr><th>Mese</th><th>Ore SSSA</th><th>Ordinarie</th>"
               "<th>Eccedenti</th><th>Sede</th><th>Agile</th><th>Missione</th><th>Private giorni lavorati</th>"
               "<th>Private giorni liberi</th><th>Da elaborare</th></tr>")
    for (a, m), r in _per_mese(giorni):
        pl = "—" if r["private"] is None else sw.hm(r["private_lavorativi"])
        pf = "—" if r["private"] is None else f"{sw.hm(r['private_liberi'])} ({r['liberi']} gg)"
        out.append(f"<tr><td>{sw.NOMI_MESI[m - 1]} {a}</td><td class='n'><b>{sw.hm(r['lavorate'])}</b></td>"
                   f"<td class='n'>{sw.hm(r['ordinarie'])}</td><td class='n'>{sw.hm(r['eccedenti'])}</td>"
                   f"<td class='n'>{r['sede']}</td><td class='n'>{r['agile']}</td><td class='n'>{r['missione']}</td>"
                   f"<td class='n'>{pl}</td><td class='n'>{pf}</td><td class='n'>{r['da_elaborare'] or ''}</td></tr>")
    out.append("</table>")
    out.append("<h2>Dettaglio giornaliero</h2><table><tr><th>Giorno</th><th>Tipo</th><th>Orario SSSA</th>"
               "<th>Ore SSSA</th><th>Ordinarie</th><th>Eccedenti</th><th>Assenze</th>"
               "<th>Private (max)</th><th>Fasce libere</th>"
               + ("<th>Dichiarate</th><th>Residue SSSA</th><th>Residue private</th>" if con_registro else "")
               + "<th>Note</th></tr>")
    for g in giorni:
        livelli = {liv for liv, _ in g.problemi}
        cls = ("err" if sw.ERRORE in livelli else "att" if sw.ATTENZIONE in livelli
               else "we" if not g.teorico and not g.lavorate else ("att" if g.note and not g.stimato else ""))
        orario = ""
        if g.inizio is not None:
            orario = f"{sw.orario(g.inizio)}-{sw.orario(g.fine)}" + (" <small>(stima)</small>" if g.stimato else "")
        priv = "" if not g.elaborato else ("libero" if g.private is None else sw.hm(g.private))
        out.append(f"<tr class='{cls}'><td>{sw.fmt_data(g.data)}</td><td>{e(g.tipo)}</td><td>{orario}</td>"
                   f"<td class='n'><b>{sw.hm(g.lavorate) if g.lavorate else ''}</b></td>"
                   f"<td class='n'>{sw.hm(g.ordinarie) if g.ordinarie else ''}</td>"
                   f"<td class='n'>{sw.hm(g.eccedenti) if g.eccedenti else ''}</td>"
                   f"<td>{e('; '.join(g.assenze))}</td><td class='n'>{priv}</td>"
                   f"<td>{e(g.fasce_private)}</td>"
                   + (f"<td>{e('; '.join(f'{p} {sw.hm(m)}' for p, _, m in g.progetti))}</td>"
                      f"<td class='n'>{sw.hm(g.residue_sssa) if g.elaborato else ''}</td>"
                      f"<td class='n'>{'' if not g.elaborato or g.residue_private is None else sw.hm(g.residue_private)}</td>"
                      if con_registro else "")
                   + f"<td>{e('; '.join(g.note + [t for _, t in g.problemi]))}</td></tr>")
    out.append("</table><p class='sub'>Ore SSSA: ore lavorate per la Scuola secondo le voci del cartellino "
               "(ordinario, lavoro agile, missione ed eccedenze; escluse assenze e permessi). "
               "Le ore per attività private sono indicative: per il lavoro autonomo il tetto giornaliero "
               "è prudenziale, non vincolante. Generato da startweb_check.</p></body></html>")
    return "\n".join(out)


def scrivi_csv(giorni, percorso: Path) -> None:
    with open(percorso, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["data", "giorno", "tipo", "inizio_sssa", "fine_sssa", "orario_stimato", "ore_sssa",
                    "ordinarie", "eccedenti", "teorico", "assenze", "private_max", "fasce_libere",
                    "dichiarate_sssa", "dichiarate_private", "residue_sssa", "residue_private",
                    "progetti", "controlli", "note"])
        for g in giorni:
            w.writerow([g.data.isoformat(), sw.NOMI_GIORNI[g.data.weekday()], g.tipo,
                        sw.orario(g.inizio), sw.orario(g.fine), "si" if g.stimato else "",
                        sw.hm(g.lavorate) if g.elaborato else "", sw.hm(g.ordinarie) if g.elaborato else "",
                        sw.hm(g.eccedenti) if g.elaborato else "",
                        sw.hm(g.teorico) if g.teorico is not None else "", "; ".join(g.assenze),
                        "" if not g.elaborato else ("libero" if g.private is None else sw.hm(g.private)),
                        g.fasce_private,
                        sw.hm(g.dich_sssa) if g.dich_sssa else "", sw.hm(g.dich_private) if g.dich_private else "",
                        sw.hm(g.residue_sssa) if g.elaborato else "",
                        "" if not g.elaborato or g.residue_private is None else sw.hm(g.residue_private),
                        " | ".join(f"{p} ({t}) {sw.hm(m)}" for p, t, m in g.progetti),
                        " / ".join(f"[{liv}] {t}" for liv, t in g.problemi), "; ".join(g.note)])


# --------------------------------------------------------------------------
# Esecuzione
# --------------------------------------------------------------------------

def calcola_periodo(cartellini: dict, prof: Profilo, dal: dt.date, al: dt.date, oggi: dt.date) -> list:
    out = []
    for raw in cartellini.values():
        giorni, _ = sw.leggi_cartellino(raw)
        out += [calcola_giorno(g, prof, oggi) for g in giorni if dal <= g.data <= al]
    out.sort(key=lambda g: g.data)
    return out


def _data(s: str, nome: str) -> dt.date:
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise sw.StartWebError(f"{nome} «{s}» non valida: usa AAAA-MM-GG")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="run.sh rendiconta", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Per ogni giorno del periodo: ore lavorate per la Scuola, ore già dichiarate\n"
                    "sui progetti (dal registro) e ore ancora libere, per progetti SSSA e\n"
                    "attività private, con i controlli sul registro. Report HTML e CSV in dati/.\n\n"
                    "Con --proponi distribuisce le ore di un progetto sui giorni liberi e le scrive\n"
                    "nel registro come «proposta»: si controllano, si correggono e si confermano\n"
                    "con ./run.sh registra conferma.",
        epilog="esempi:\n"
               "  ./run.sh rendiconta --mese 2026-11\n"
               "  ./run.sh rendiconta --dal 2026-09-01 --al 2026-12-31\n"
               "  ./run.sh rendiconta --mese 2026-11 --proponi P --tipo sssa --ore 20 --prova\n"
               "  ./run.sh rendiconta --dal 2026-09-01 --al 2026-12-31 --proponi P --tipo privata \\\n"
               "      --ore 60 --max-giorno 4 --giorni liberi --attivita WP7\n"
               "  ./run.sh registra conferma --progetto P      dopo aver controllato la proposta\n\n"
               "codici di uscita: 0 nessun errore, 1 errori nel registro, 2 esecuzione fallita.")
    gper = ap.add_argument_group("periodo (obbligatorio: --mese oppure --dal)")
    gper.add_argument("--mese", help="un mese intero, AAAA-MM")
    gper.add_argument("--dal", help="primo giorno, AAAA-MM-GG")
    gper.add_argument("--al", help="ultimo giorno, AAAA-MM-GG (predefinito: ieri)")
    gfile = ap.add_argument_group("profilo e registro")
    gfile.add_argument("--profilo", type=Path, help=f"profilo orario YAML (predefinito: {FILE_PROFILO})")
    gfile.add_argument("--registro", type=Path,
                       help=f"registro delle ore dichiarate (predefinito: {reg.FILE_REGISTRO}, se esiste)")
    gfile.add_argument("--senza-registro", action="store_true", help="ignora il registro")
    gp = ap.add_argument_group("proposta di rendicontazione (scrive nel registro)")
    gp.add_argument("--proponi", metavar="PROGETTO", help="progetto su cui proporre le ore, scritto come nel registro")
    gp.add_argument("--tipo", choices=reg.TIPI,
                    help="obbligatoria con --proponi: sssa (progetto della Scuola) o privata (incarico esterno)")
    gp.add_argument("--ore", help="obbligatoria con --proponi: ore totali da proporre, es. 60 o 60:30")
    gp.add_argument("--strategia", choices=("uniforme", "riempi"), default="uniforme",
                    help="uniforme: ore distribuite in modo omogeneo nel periodo (predefinita); "
                         "riempi: dal primo giorno disponibile in avanti")
    gp.add_argument("--blocco", default="1:00", help="unità minima per giorno (predefinito 1:00)")
    gp.add_argument("--max-giorno", help="ore massime al giorno sul progetto, es. 4")
    gp.add_argument("--giorni", help="giorni ammessi: lun,mar,... e/o lavorativi, liberi (per sssa: giorni "
                        "con o senza lavoro per la Scuola; per privata: giorni feriali di calendario "
                        "o weekend e festività nazionali)")
    gp.add_argument("--solo-ordinarie", action="store_true",
                    help="per i progetti sssa: solo ore ordinarie, senza eccedenze")
    gp.add_argument("--attivita", default="", help="attività o work package da scrivere nel registro")
    gp.add_argument("--prova", action="store_true", help="mostra la proposta senza scriverla nel registro")
    gd = ap.add_argument_group("dati dal portale")
    gd.add_argument("--aggiorna", action="store_true",
                    help="riscarica anche i mesi già chiusi (per esempio dopo una correzione sul portale)")
    gd.add_argument("--offline", action="store_true", help="usa solo i dati già salvati, senza login")
    go = ap.add_argument_group("output")
    go.add_argument("--no-apri", action="store_true", help="non aprire il report nel browser")
    go.add_argument("--silenzioso", action="store_true", help="niente riepilogo a terminale")
    gt = ap.add_argument_group("per prove")
    gt.add_argument("--oggi", help="data di riferimento AAAA-MM-GG")
    args = ap.parse_args(argv)

    try:
        oggi = _data(args.oggi, "--oggi") if args.oggi else dt.date.today()
        if args.mese:
            a, m = (int(x) for x in args.mese.split("-"))
            dal, al = dt.date(a, m, 1), sw.ultimo_giorno(a, m)
        elif args.dal:
            dal = _data(args.dal, "--dal")
            al = _data(args.al, "--al") if args.al else oggi - dt.timedelta(days=1)
        else:
            raise sw.StartWebError("Indica il periodo: --dal AAAA-MM-GG [--al AAAA-MM-GG] oppure --mese AAAA-MM")
        if al < dal:
            raise sw.StartWebError("--al è precedente a --dal")
        prof = carica_profilo(args.profilo)
        log = (lambda *_: None) if args.silenzioso else (lambda s: print(s, file=sys.stderr))
        cartellini = ottieni_cartellini(mesi_periodo(dal, al), oggi, args.aggiorna, args.offline, log)
        giorni = calcola_periodo(cartellini, prof, dal, al, oggi)
        voci = [] if args.senza_registro else reg.leggi_registro(args.registro)
        nel_periodo = lambda vv: [v for v in vv if dal <= v.data <= al]    # noqa: E731
        proposta = None
        if args.proponi:
            if args.senza_registro:
                raise sw.StartWebError("--proponi usa il registro: togli --senza-registro.")
            if not args.tipo or not args.ore:
                raise sw.StartWebError("Con --proponi indica anche --tipo (sssa o privata) e --ore.")
            progetto = args.proponi.strip()
            vecchie = {id(v) for v in reg.seleziona_proposte(voci, progetto, dal, al)}
            voci = [v for v in voci if id(v) not in vecchie]
            applica_registro(giorni, nel_periodo(voci), prof)
            blocco = reg.leggi_ore(args.blocco)
            max_giorno = reg.leggi_ore(args.max_giorno) if args.max_giorno else None
            proposta = proponi(giorni, prof, progetto, args.tipo, reg.leggi_ore(args.ore), blocco,
                               max_giorno, args.strategia, filtro_giorni(args.giorni, args.tipo),
                               args.solo_ordinarie, args.attivita.strip(), oggi)
            proposta.sostituite = len(vecchie)
            voci = voci + proposta.voci
            if not args.prova:
                reg.scrivi_registro(voci, args.registro)
            giorni = calcola_periodo(cartellini, prof, dal, al, oggi)     # report con la proposta
        applica_registro(giorni, nel_periodo(voci), prof)
    except sw.StartWebError as ex:
        print(f"ERRORE: {ex}", file=sys.stderr)
        return 2
    except ValueError as ex:
        print(f"ERRORE: parametro non valido ({ex})", file=sys.stderr)
        return 2
    except Exception as ex:
        print(f"ERRORE inatteso: {type(ex).__name__}: {ex}", file=sys.stderr)
        return 2

    sw.CARTELLA_DATI.mkdir(parents=True, exist_ok=True)
    base = sw.CARTELLA_DATI / f"rendiconta_{dal.isoformat()}_{al.isoformat()}"
    f_html, f_csv = base.with_suffix(".html"), base.with_suffix(".csv")
    f_html.write_text(report_html(giorni, prof, dal, al, oggi), encoding="utf-8")
    scrivi_csv(giorni, f_csv)
    if proposta is not None:
        print(testo_proposta(proposta, blocco, args.strategia, max_giorno, args.prova,
                             Path(args.registro or reg.FILE_REGISTRO)) + "\n")
    if not args.silenzioso:
        print(testo_console(giorni, prof, dal, al))
    print(f"\nReport: {f_html}\nCSV:    {f_csv}")
    if not args.no_apri and not args.silenzioso:
        try:
            webbrowser.open(f_html.as_uri())
        except Exception:
            pass
    return 1 if any(liv == sw.ERRORE for liv, _, _ in problemi(giorni)) else 0


if __name__ == "__main__":
    sys.exit(main())
