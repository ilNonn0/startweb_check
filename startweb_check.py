#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
startweb_check — scarica il cartellino StartWeb (Scuola Superiore Sant'Anna)
di un mese e lo analizza: orario teorico e svolto, saldo, richieste,
eccedenze, residui in scadenza e anomalie, con l'indicazione di come
correggere ogni problema.

Uso (attraverso run.sh, che attiva il virtual environment):
    ./run.sh                                  # controllo del mese corrente
    ./run.sh --mese 2026-11                   # controllo di un mese a scelta
    ./run.sh controlla --mese prec            # come sopra, con il nome del comando
    ./run.sh rendiconta --dal 2026-11-01 --al 2026-12-31   # ore SSSA e private per giorno
    ./run.sh registra importa FILE --progetto X --tipo sssa|privata   # timesheet già consegnati
    ./run.sh --salva-credenziali              # salva utente e password nel portachiavi

Dipendenze: requests (obbligatoria), keyring (facoltativa, per non
digitare la password a ogni esecuzione), PyYAML (per rendiconta).

Codici di uscita: 0 = nessun errore, 1 = trovati errori nel cartellino,
2 = esecuzione fallita (login, rete, risposta inattesa).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import getpass
import html
import json
import os
import re
import sys
import webbrowser
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

# --------------------------------------------------------------------------
# Impostazioni
# --------------------------------------------------------------------------

BASE = os.environ.get("STARTWEB_BASE", "https://www.santannapisa.it")
LOGIN_URL = BASE + "/StartWeb/Login.aspx?ReturnUrl=%2fstartweb"
APP_URL = BASE + "/startweb/"

# dati, configurazione e report stanno nella sottocartella «dati» del progetto
CARTELLA_DATI = Path(os.environ.get("STARTWEB_DIR", Path(__file__).resolve().parent / "dati"))
FILE_CONFIG = CARTELLA_DATI / "config.json"
SERVIZIO_KEYRING = "startweb-santanna"

# Regole sulla pausa pranzo e sul buono pasto (regolamento della Scuola,
# verificato confrontando i conteggi del portale)
PAUSA_INIZIO_FASCIA = 13 * 60         # la pausa non può iniziare prima delle 13:00...
PAUSA_FINE_FASCIA = 14 * 60 + 30      # ...né dopo le 14:30
PAUSA_MINIMA = 30                     # durata minima (i minuti mancanti vengono tolti)
PAUSA_MASSIMA = 60                    # durata massima
SENZA_PAUSA_LIBERO = 6 * 60 + 30      # pausa non timbrata: fino a 6:30 nessuna decurtazione
SENZA_PAUSA_TETTO = 6 * 60 + 45       # 6:31-6:45: tolti i minuti oltre 6:30
PAUSA_AUTOMATICA = 45                 # da 6:46: pausa automatica di 45 min, niente buono
BUONO_MIN_PRESENZA = 7 * 60          # buono pasto: almeno 7 ore di lavoro in presenza...
BUONO_MIN_POMERIGGIO = 60             # ...e almeno 1 ora di lavoro dopo la pausa
EMAIL_BUONI = "autorizzazioni.entrate@santannapisa.it"
GIORNI_AVVISO_SCADENZA = 45           # avviso residui in scadenza
GIORNI_RICHIESTA_PENDENTE = 3         # richiesta "Aperta" da sollecitare
TOLLERANZA_MIN = 1                    # differenze di 1 minuto ignorate

ERRORE, ATTENZIONE, INFO = "ERRORE", "ATTENZIONE", "INFO"
ORDINE_LIVELLI = {ERRORE: 0, ATTENZIONE: 1, INFO: 2}
NOMI_GIORNI = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
NOMI_MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
             "agosto", "settembre", "ottobre", "novembre", "dicembre"]


class StartWebError(Exception):
    pass


# --------------------------------------------------------------------------
# Utilità
# --------------------------------------------------------------------------

def hm(minuti: Optional[float], segno: bool = False) -> str:
    """Minuti -> 'h:mm' (con segno se richiesto)."""
    if minuti is None:
        return "—"
    m = int(round(minuti))
    s = "-" if m < 0 else ("+" if segno and m > 0 else "")
    m = abs(m)
    return f"{s}{m // 60}:{m % 60:02d}"


def orario(minuti: Optional[int]) -> str:
    if minuti is None or minuti < 0:
        return ""
    return f"{minuti // 60:02d}:{minuti % 60:02d}"


def fmt_data(d: dt.date) -> str:
    return f"{NOMI_GIORNI[d.weekday()]} {d.day:02d}/{d.month:02d}"


def parse_dt(v) -> Optional[dt.datetime]:
    if not v or not isinstance(v, str) or len(v) < 8:
        return None
    try:
        return dt.datetime.strptime(v[:14].ljust(14, "0"), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def solari_dt(d: dt.date) -> str:
    return d.strftime("%Y%m%d") + "000000"


def ultimo_giorno(anno: int, mese: int) -> dt.date:
    if mese == 12:
        return dt.date(anno, 12, 31)
    return dt.date(anno, mese + 1, 1) - dt.timedelta(days=1)


# --------------------------------------------------------------------------
# Formato dati Solari ("meta" + "data", prefissi di tipo nei nomi dei campi)
# --------------------------------------------------------------------------

_PREFISSO = re.compile(r"^_(dt|js|tl|i|f|b|\d+)(.+)$")


def _campo(nome: str):
    m = _PREFISSO.match(nome)
    return (m.group(2), m.group(1)) if m else (nome.lstrip("_"), "")


def _valore(tipo: str, v):
    if v is None:
        return None
    if tipo == "dt":
        return parse_dt(v)
    if tipo == "js":
        return normalizza(v)
    if tipo == "i":
        try:
            return int(v)
        except (TypeError, ValueError):
            return v
    if tipo == "f":
        try:
            f = float(v)
            return int(f) if f.is_integer() else f
        except (TypeError, ValueError):
            return v
    # alcuni campi testo (es. noteiter, iter) contengono a loro volta un dataset
    if isinstance(v, str) and v.lstrip().startswith("{") and '"meta"' in v:
        try:
            return normalizza(v)
        except ValueError:
            return v
    return v


def normalizza(jset):
    """Converte un dataset Solari {meta:[...], data:[[...]]} in lista di dict."""
    if jset is None:
        return []
    if isinstance(jset, str):
        jset = jset.strip()
        if not jset:
            return []
        jset = json.loads(jset, strict=False)
    if isinstance(jset, dict) and "meta" in jset and "data" in jset:
        campi = [_campo(m) for m in jset["meta"]]
        return [{n: _valore(t, v) for (n, t), v in zip(campi, rec)} for rec in (jset["data"] or [])]
    return jset


# --------------------------------------------------------------------------
# Accesso al portale
# --------------------------------------------------------------------------

class _FormLogin(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.campi = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and self.action is None:
            self.action = a.get("action")
        elif tag == "input" and a.get("type") == "hidden" and a.get("name"):
            self.campi[a["name"]] = a.get("value") or ""


class StartWeb:
    def __init__(self, timeout: int = 60):
        try:
            import requests
        except ImportError:
            raise StartWebError("Manca il pacchetto 'requests': installalo con  pip install requests")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "Mozilla/5.0 (startweb_check)"
        self.timeout = timeout

    def login(self, utente: str, password: str) -> None:
        r = self.s.get(LOGIN_URL, timeout=self.timeout)
        r.raise_for_status()
        p = _FormLogin()
        p.feed(r.text)
        if not p.action or "__VIEWSTATE" not in p.campi:
            raise StartWebError("Pagina di login inattesa: il portale potrebbe essere cambiato.")
        dati = dict(p.campi)
        dati.update({"__EVENTTARGET": "btnLogin", "__EVENTARGUMENT": "",
                     "tbUsername": utente, "tbPassword": password,
                     "validUsername": "", "idUtenteHidden": ""})
        r2 = self.s.post(urljoin(r.url, html.unescape(p.action)), data=dati, timeout=self.timeout)
        r2.raise_for_status()
        if 'name="tbPassword"' in r2.text or "login.aspx" in r2.url.lower():
            m = re.search(r'id="lblErrore"[^>]*>(.*?)</', r2.text, re.S)
            motivo = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
            raise StartWebError("Login non riuscito" + (f": {motivo}" if motivo else
                                " (controlla utente e password)."))

    def _rpc(self, percorso: str, corpo: Optional[dict] = None):
        url = APP_URL + percorso
        intest = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json, text/javascript, */*"}
        if corpo is None:
            r = self.s.get(url, headers=intest, timeout=self.timeout)
        else:
            intest["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
            testo = json.dumps(corpo, separators=(",", ":"))
            r = self.s.post(url, data=testo.encode("utf-8"), headers=intest, timeout=self.timeout)
        if r.status_code == 401 or "login.aspx" in r.url.lower():
            raise StartWebError("Sessione non valida o scaduta: rifai il login.")
        r.raise_for_status()
        try:
            j = json.loads(r.text, strict=False)
        except ValueError:
            raise StartWebError(f"Risposta non JSON da {percorso.split('&')[0]}: {r.text[:200]!r}")
        if isinstance(j, dict) and j.get("__rpc_error"):
            raise StartWebError(f"Errore del portale ({percorso.split('&')[0]}): {j['__rpc_error']}")
        return j

    def cartellino(self, iddip: int, d1: dt.date, d2: dt.date):
        return self._rpc(f"rpc/Cartellino.aspx?PageMethod=ConsultaCartellino&iddip={iddip}", {
            "_dtdatainizio": solari_dt(d1), "_dtdatafine": solari_dt(d2), "dipendenti": [],
            "lingua": "", "sologganomali": False, "soloconvalidati": False, "conautstra": False,
            "_itiporichiesta": 0, "_iidprospetto": 0, "_itipoconsultazione": 0, "_iordinamentodip": 1})

    def voci(self, iddip: int, d1: dt.date, d2: dt.date):
        return self._rpc(f"rpc/Riepiloghi.aspx?PageMethod=ConsultaVociGeneriche&dips%5B%5D={iddip}", {
            "dipendenti": [], "_dtdatainizio": solari_dt(d1), "_dtdatafine": solari_dt(d2),
            "_itiporichiesta": 0, "_iidvoce": 0, "_iidriepilogo": 0, "voci": []})

    def residui(self, iddip: int, data: dt.date):
        return self._rpc(f"rpc/Riepiloghi.aspx?PageMethod=ConsultaResidui&iddip={iddip}", {
            "tiporichiesta": "S", "dipendenti": [], "_dtdataanalisi": solari_dt(data),
            "tipodato": "", "_iidclasse": 0, "_iid": 0, "forza_analisifutura": "",
            "_inumfiglio": 0, "descr": "", "conpianifass": False})

    def richieste(self, iddip: int, d1: dt.date, d2: dt.date):
        return self._rpc("rpc/MieRichieste.aspx?PageMethod=ConsultaRichiesteConDettaglio"
                         f"&iddip={iddip}&datainizio={solari_dt(d1)}&datafine={solari_dt(d2)}&tipologia=")


# --------------------------------------------------------------------------
# Modello dati
# --------------------------------------------------------------------------

# voci del cartellino che indicano una missione: a ore, a giornata, ore eccedenti in missione
VOCI_MISSIONE = ("MISSIONE O TRASF", "MISSIONE A GIORN", "ECC.MISSIO")


@dataclass
class Giorno:
    data: dt.date
    stato: str
    teorico: Optional[int]
    svolto: int
    timbrature: list            # [(verso, minuti)] timbrature elaborate
    timbrature_orig: list       # [(verso, minuti)] timbrature originali (badge)
    voci: list                  # [(descrizione, minuti, tipo)]
    giustificativi: list        # [dict(descr, inizio, fine, fonte)]
    anomalie: list              # [dict(note, descr)]

    @property
    def elaborato(self) -> bool:
        return not self.stato.upper().startswith("DA ELAB")

    @property
    def lavorativo(self) -> bool:
        return bool(self.teorico)

    def minuti_voce(self, *testi: str) -> int:
        return sum(v for d, v, _ in self.voci if any(t in d.upper() for t in testi))

    @property
    def coppie(self) -> list:
        """Coppie (entrata, uscita) dalle timbrature elaborate."""
        out, entrata = [], None
        for verso, m in self.timbrature:
            if verso == "E":
                entrata = m
            elif verso == "U" and entrata is not None:
                out.append((entrata, m))
                entrata = None
        return out

    @property
    def presenza(self) -> int:
        return sum(u - e for e, u in self.coppie)

    def descr_attivita(self) -> str:
        tipi = []
        if self.timbrature:
            tipi.append("in sede")
        for d, _, _ in self.voci:
            u = d.upper()
            if "LAVORO AGILE" in u and "lavoro agile" not in tipi:
                tipi.append("lavoro agile")
            if any(t in u for t in VOCI_MISSIONE) and "missione" not in tipi:
                tipi.append("missione")
        for g in self.giustificativi:
            u = g["descr"].upper()
            if "LAVORO AGILE" in u and "lavoro agile" not in tipi:
                tipi.append("lavoro agile")
            if "MISSIONE" in u and "missione" not in tipi and "RECUP" not in u and "REC." not in u:
                tipi.append("missione")
        if not tipi and self.teorico == 0:
            return "riposo/festivo"
        return ", ".join(tipi) or ("assente" if self.elaborato and self.lavorativo else "")


@dataclass
class Richiesta:
    tipo: str                   # "giustificativo" | "timbratura"
    descr: str
    giorno_inizio: dt.date
    giorno_fine: dt.date
    ora_inizio: Optional[int]
    ora_fine: Optional[int]
    durata: Optional[int]
    verso: str
    stato: str
    esito: str
    inserita: Optional[dt.datetime]
    validatore: str
    note: str

    @property
    def aperta(self) -> bool:
        return self.stato.lower() == "aperto"

    @property
    def respinta(self) -> bool:
        e = self.esito.lower()
        return any(k in e for k in ("respint", "rifiut", "negat", "annull"))

    def periodo(self) -> str:
        s = self.giorno_inizio.strftime("%d/%m/%Y")
        if self.giorno_fine != self.giorno_inizio:
            s += " - " + self.giorno_fine.strftime("%d/%m/%Y")
        if self.tipo == "timbratura":
            s += f" {orario(self.ora_inizio)} {'entrata' if self.verso == 'E' else 'uscita'}"
        elif self.ora_inizio is not None and self.ora_fine is not None:
            s += f" {orario(self.ora_inizio)}-{orario(self.ora_fine)}"
        elif self.durata:
            s += f" ({hm(self.durata)} ore)"
        return s


@dataclass
class Segnalazione:
    livello: str
    giorno: Optional[dt.date]
    titolo: str
    dettaglio: str = ""
    rimedio: str = ""


@dataclass
class Analisi:
    anno: int
    mese: int
    oggi: dt.date
    giorni: list
    richieste: list
    residui: list
    voci: list
    totali_voce: list
    segnalazioni: list = field(default_factory=list)
    riepilogo: dict = field(default_factory=dict)
    modifiche: list = field(default_factory=list)

    def aggiungi(self, livello, giorno, titolo, dettaglio="", rimedio=""):
        self.segnalazioni.append(Segnalazione(livello, giorno, titolo, dettaglio, rimedio))


# --------------------------------------------------------------------------
# Lettura delle risposte del portale
# --------------------------------------------------------------------------

def leggi_cartellino(raw) -> tuple:
    res = raw["result"]
    giorni = []
    for r in normalizza(res.get("sintesi")):
        d = r.get("data")
        if not d:
            continue
        giust = []
        for g in r.get("listagiustiftw") or []:
            giust.append({"descr": g.get("descr") or "", "inizio": g.get("orainizio"),
                          "fine": g.get("orafine"), "fonte": "cartellino"})
        for g in r.get("listagiustifweb") or []:
            giust.append({"descr": g.get("descr") or "", "inizio": g.get("orainizio"),
                          "fine": g.get("orafine"), "fonte": "web", "esito": g.get("esito")})
        giorni.append(Giorno(
            data=d.date(),
            stato=(r.get("statopdl") or "").strip(),
            teorico=r.get("oremedie"),
            svolto=r.get("svolto") or 0,
            timbrature=[(t["verso"], t["minuti"]) for t in (r.get("listatimbvariate") or [])],
            timbrature_orig=[(t["verso"], t["minuti"]) for t in (r.get("listatimboriginali") or [])],
            voci=[(v.get("descr") or "", v.get("valore") or 0, v.get("tipov") or "")
                  for v in (r.get("listavbdescrestesa") or [])],
            giustificativi=giust,
            anomalie=[{"note": a.get("note") or "", "descr": (a.get("descr") or "").strip("| ")}
                      for a in (r.get("listaanomalie") or [])],
        ))
    giorni.sort(key=lambda g: g.data)
    totali_voce = []
    for dip in (res.get("totali") or {}).get("totaliperdipendente") or []:
        for v in normalizza(dip.get("totalipervoce")):
            totali_voce.append({"descr": v.get("descr"), "minuti": v.get("totale") or 0,
                                "tipo": v.get("descrtipov")})
    return giorni, totali_voce


def _validatore(iter_):
    for passo in iter_ or []:
        if passo.get("validatore"):
            return re.sub(r"\s+", " ", passo["validatore"]).strip()
    return ""


def leggi_richieste(raw) -> list:
    res = raw["result"]
    out = []
    for g in normalizza(res.get("giustif")):
        gi, gf = g.get("giornoinizio"), g.get("giornofine") or g.get("giornoinizio")
        if not gi:
            continue
        note = "; ".join(n.get("nota") or "" for n in (g.get("noteiter") or []) if n.get("nota")) or (g.get("note") or "")
        out.append(Richiesta("giustificativo", g.get("descr") or "", gi.date(), gf.date(),
                             g.get("orainizio"), g.get("orafine"), g.get("durata"), "",
                             g.get("statocalc") or "", g.get("esitocalc") or "", g.get("datainserimento"),
                             _validatore(g.get("iter")), note))
    for t in normalizza(res.get("omessetimb")):
        gi = t.get("giorno")
        if not gi:
            continue
        descr = "Timbratura " + (t.get("descverso") or t.get("verso") or "").lower()
        if t.get("desccod"):
            descr += f" ({t['desccod'].lower()})"
        out.append(Richiesta("timbratura", descr, gi.date(), gi.date(), t.get("ore"), None, None,
                             t.get("verso") or "", t.get("statocalc") or "", t.get("esitocalc") or "",
                             t.get("datainserimento"), _validatore(t.get("iter")), t.get("note") or ""))
    out.sort(key=lambda r: (r.giorno_inizio, r.ora_inizio or 0))
    return out


def leggi_residui(raw) -> list:
    out = []
    for r in normalizza(raw["result"].get("residui")):
        scad = [{"data": (s.get("datascadenzavis") or s.get("datascadenza")),
                 "residuo": s.get("residuo") or 0}
                for s in (r.get("residuiscadenza") or [])]
        out.append({"descr": r.get("descr") or "", "unita": r.get("unitamisura") or "",
                    "residuo_prec": r.get("residuoaaprec") or 0, "maturato": r.get("maturato") or 0,
                    "da_maturare": r.get("spettdamaturare") or 0, "fruito": r.get("fruito") or 0,
                    "residuo": r.get("residuo") or 0, "inizio": r.get("datainizio"),
                    "fine": r.get("datafine"), "scadenze": scad})
    return out


def leggi_voci(raw) -> list:
    out = []
    for v in normalizza((raw["result"].get("vocigen"))):
        out.append({"descr": v.get("descrvoce") or "", "formato": v.get("formato") or "",
                    "valore": v.get("totvalore") or 0, "rif": v.get("maxdatainizio")})
    return out


def fmt_quantita(valore, formato_o_unita: str) -> str:
    """'M'/'O' = minuti, 'G' = giorni, '0' = numero."""
    if formato_o_unita in ("M", "O"):
        return hm(valore)
    if formato_o_unita == "G":
        return f"{valore:g} gg"
    return f"{valore:g}"


# --------------------------------------------------------------------------
# Analisi
# --------------------------------------------------------------------------

_PAROLE_VUOTE = {"ORE", "ORA", "GIORNATA", "DALLE", "ALLE", "PER", "CON", "INTERA", "DEL",
                 "DELLA", "MINIMO", "TIPO", "COMPLETA"}


def _parole(s: str) -> set:
    return {t for t in re.findall(r"[A-Z]{3,}", (s or "").upper()) if t not in _PAROLE_VUOTE}


def simili(a: str, b: str) -> bool:
    """Confronto tollerante tra descrizioni (es. 'RECUPERO ORE ECCEDENTI MISSIONE'
    e '064 REC.ORE ECC.MISSIONE')."""
    ta, tb = _parole(a), _parole(b)
    if not ta or not tb:
        return False
    hit = sum(1 for x in ta if any(x.startswith(y) or y.startswith(x) for y in tb))
    return hit >= min(2, len(ta), len(tb))


@dataclass
class Pausa:
    tipo: str                       # "timbrata" | "fuori_fascia" | "non_timbrata" | "non_necessaria"
    uscita: Optional[int] = None
    rientro: Optional[int] = None
    durata: Optional[int] = None    # durata valida (dalle 13:00)
    prima_13: int = 0               # minuti di uscita prima delle 13:00
    decurtati: Optional[int] = 0    # None = non calcolabile
    pomeriggio: int = 0             # minuti lavorati dopo la pausa
    lavorato: int = 0               # minuti lavorati in presenza (pausa decurtata)
    buono: bool = False
    motivo_buono: str = ""


def analisi_pausa(g: Giorno) -> Optional[Pausa]:
    """Applica il regolamento sulla pausa pranzo alle timbrature del giorno.

    - pausa valida: inizio tra le 13:00 e le 14:30, durata da 30 a 60 minuti;
    - uscita dalle 12:00 senza «permesso breve»: la pausa conta dalle 13:00 con il
      minimo di 30 minuti (verificato sul cartellino: 12:45-13:20 → 10 min tolti);
    - pausa non timbrata: fino a 6:30 lavorate nessuna decurtazione, da 6:31 a 6:45
      si tolgono i minuti oltre 6:30, da 6:46 scatta la pausa automatica di 45 min
      e si perde il buono pasto;
    - buono pasto (regolamento interno): almeno 7 ore di lavoro in presenza e almeno
      1 ora di lavoro dopo la pausa pranzo.
    """
    c = g.coppie
    if not c:
        return None
    for i, ((e1, u1), (e2, u2)) in enumerate(zip(c, c[1:])):
        if e2 <= PAUSA_INIZIO_FASCIA:
            continue
        inizio = max(u1, PAUSA_INIZIO_FASCIA)
        pomeriggio = sum(u - e for e, u in c[i + 1:])
        p = Pausa("timbrata", u1, e2, prima_13=max(0, PAUSA_INIZIO_FASCIA - u1), pomeriggio=pomeriggio)
        if inizio > PAUSA_FINE_FASCIA:
            p.tipo, p.decurtati = "fuori_fascia", None
            p.motivo_buono = f"pausa iniziata dopo le {orario(PAUSA_FINE_FASCIA)}"
            return p
        p.durata = e2 - inizio
        p.decurtati = max(0, PAUSA_MINIMA - p.durata)
        p.lavorato = g.presenza - p.decurtati
        motivi = []
        if p.lavorato < BUONO_MIN_PRESENZA:
            motivi.append(f"solo {hm(p.lavorato)} di lavoro in presenza (servono almeno "
                          f"{hm(BUONO_MIN_PRESENZA)})")
        if pomeriggio < BUONO_MIN_POMERIGGIO:
            motivi.append(f"solo {hm(pomeriggio)} di lavoro dopo la pausa (serve almeno "
                          f"{hm(BUONO_MIN_POMERIGGIO)})")
        p.buono = not motivi
        p.motivo_buono = "; ".join(motivi)
        return p
    # nessuna pausa timbrata nella fascia di pranzo
    tot = g.presenza
    if tot <= SENZA_PAUSA_LIBERO:
        return Pausa("non_necessaria", decurtati=0, motivo_buono="nessun rientro pomeridiano")
    dec = tot - SENZA_PAUSA_LIBERO if tot <= SENZA_PAUSA_TETTO else PAUSA_AUTOMATICA
    return Pausa("non_timbrata", decurtati=dec, motivo_buono="pausa non timbrata")


def buono_giorno(g: Giorno):
    """(maturato, motivo) per i giorni in sede; None se il buono non è in gioco
    (lavoro agile, missione, assenza, festivo)."""
    if not g.timbrature or g.minuti_voce("LAVORO AGILE", *VOCI_MISSIONE):
        return None
    versi = [v for v, _ in g.timbrature]
    if len(versi) % 2 or any(v != ("E" if i % 2 == 0 else "U") for i, v in enumerate(versi)):
        return False, "timbrature incomplete"
    p = analisi_pausa(g)
    if p is None:
        return None
    return p.buono, p.motivo_buono


def _solo_ordinario(g: Giorno) -> bool:
    if g.giustificativi:
        return False
    for d, _, _ in g.voci:
        u = d.upper()
        if not ("ORDINARIO" in u or "ECCEDENZA" in u or "IN DIFETTO" in u):
            return False
    return True


def analizza(giorni, totali_voce, richieste, residui, voci, anno, mese, oggi) -> Analisi:
    a = Analisi(anno, mese, oggi, giorni, richieste, residui, voci, totali_voce)
    inizio, fine = dt.date(anno, mese, 1), ultimo_giorno(anno, mese)
    per_data = {g.data: g for g in giorni}
    # Come il portale: i saldi contano solo i giorni elaborati e precedenti a oggi.
    contati = [g for g in giorni if g.elaborato and g.data < oggi and inizio <= g.data <= fine]

    # ---- Riepilogo ----------------------------------------------------------
    teorico = sum(g.teorico or 0 for g in contati)
    svolto = sum(g.svolto for g in contati)
    r = a.riepilogo
    r["teorico"], r["svolto"], r["saldo"] = teorico, svolto, svolto - teorico
    r["giorni_contati"] = len(contati)
    r["ultimo_elaborato"] = max((g.data for g in giorni if g.elaborato), default=None)
    r["da_elaborare"] = sum(1 for g in giorni if not g.elaborato and inizio <= g.data <= fine)
    sede = [g for g in contati if g.timbrature]
    r["sede_giorni"], r["sede_presenza"] = len(sede), sum(g.presenza for g in sede)
    r["sede_conteggiate"] = sum(g.minuti_voce("ORDINARIO", "ECCEDENZA") for g in sede)
    agile = [g for g in contati if g.minuti_voce("LAVORO AGILE")]
    r["agile_giorni"], r["agile_min"] = len(agile), sum(g.minuti_voce("LAVORO AGILE") for g in agile)
    r["missione_min"] = sum(g.minuti_voce("MISSIONE O TRASF", "MISSIONE A GIORN") for g in contati)
    r["missione_ecc"] = sum(g.minuti_voce("ECC.MISSIO") for g in contati)
    r["missione_giorni"] = sum(1 for g in contati if g.minuti_voce(*VOCI_MISSIONE))
    r["eccedenze"] = sum(g.minuti_voce("IN ECCEDENZA") for g in contati)
    r["difetto"] = sum(g.minuti_voce("IN DIFETTO") for g in contati)
    r["pausa_persa"] = sum((analisi_pausa(g) or Pausa("")).decurtati or 0 for g in sede)
    buoni = [g.data for g in contati if (buono_giorno(g) or (False,))[0]]
    r["buoni_stimati"], r["buoni_giorni"] = len(buoni), buoni
    r["buoni_portale"] = None
    for v in voci:
        if "BUONI PASTO" in v["descr"].upper() and v["rif"] and (v["rif"].year, v["rif"].month) == (anno, mese):
            r["buoni_portale"] = v["valore"]
    assenze = {}
    for g in contati:
        for d, v, t in g.voci:
            if t == "AA" and "IN DIFETTO" not in d.upper():
                assenze[d] = assenze.get(d, 0) + v
    r["assenze"] = assenze

    # ---- Controlli giorno per giorno -----------------------------------------
    for g in giorni:
        if not (inizio <= g.data <= fine) or not g.elaborato or g.data >= oggi:
            continue
        for an in g.anomalie:
            a.aggiungi(ERRORE, g.data, f"Anomalia segnalata dal portale: {an['descr'] or 'n.d.'}",
                       an["note"],
                       "Apri il giorno nel cartellino e inserisci il giustificativo mancante "
                       "(Le mie richieste → Inserisci giustificativo). Se il giustificativo c'è già "
                       "ed è validato, segnala la giornata all'Ufficio Personale.")
        if g.stato.upper().startswith("CORR"):
            a.aggiungi(ATTENZIONE, g.data, f"Giornata in stato «{g.stato}» (in correzione)",
                       "Il portale ha rimesso la giornata in elaborazione: i totali possono cambiare.",
                       "Ricontrolla la giornata dopo la prossima elaborazione.")

        # timbrature incomplete
        versi = [v for v, _ in g.timbrature]
        alternate = all(v == ("E" if i % 2 == 0 else "U") for i, v in enumerate(versi))
        if g.timbrature and (len(versi) % 2 or not alternate):
            seq = " ".join(f"{'E' if v == 'E' else 'U'}{orario(m)}" for v, m in g.timbrature)
            a.aggiungi(ERRORE, g.data, "Timbratura mancante o fuori sequenza",
                       f"Timbrature elaborate: {seq}",
                       "Le mie richieste → Inserisci timbratura (omessa timbratura) con verso e ora "
                       "corretti, motivazione «badge mancante».")

        # giornata scoperta
        haattivita = g.timbrature or g.giustificativi or any(
            "IN DIFETTO" not in d.upper() for d, _, _ in g.voci)
        difetto = g.minuti_voce("IN DIFETTO")
        if g.lavorativo and not haattivita:
            a.aggiungi(ERRORE, g.data, f"Giornata lavorativa senza presenze né giustificativi "
                                       f"({hm(difetto or g.teorico)} in difetto)",
                       "Nessuna timbratura, nessun giustificativo, nessuna missione o lavoro agile.",
                       _rimedio_difetto(residui))
        elif difetto:
            # categoria EP (voce «EP SALDO TRIM.» presente): i piccoli difetti li assorbe
            # il saldo trimestrale e diventano un problema solo se il saldo è negativo
            saldo_ep = _saldo_ep(voci, anno, mese)
            if saldo_ep is None:
                a.aggiungi(INFO if difetto < 30 else ATTENZIONE, g.data, f"Ore in difetto: {hm(difetto)}",
                           f"Teorico {hm(g.teorico)}, conteggiato {hm(g.svolto)}: da recuperare o giustificare.",
                           _rimedio_difetto(residui) if difetto >= 30 else "")
            elif saldo_ep < 0:
                a.aggiungi(ATTENZIONE, g.data, f"Ore in difetto: {hm(difetto)} (saldo EP negativo)",
                           f"Teorico {hm(g.teorico)}, conteggiato {hm(g.svolto)}.", _rimedio_difetto(residui))
            else:
                a.aggiungi(INFO, g.data, f"Ore in difetto: {hm(difetto)}",
                           f"Teorico {hm(g.teorico)}, conteggiato {hm(g.svolto)}: compensate dal saldo "
                           "EP trimestrale.")

        # lavoro agile con timbrature
        if g.minuti_voce("LAVORO AGILE") and g.timbrature:
            a.aggiungi(ATTENZIONE, g.data, "Lavoro agile e timbrature nello stesso giorno",
                       "Il giorno risulta sia in lavoro agile sia con timbrature in sede.",
                       "Verifica quale delle due è corretta e annulla l'altra, oppure chiedi la "
                       "correzione all'Ufficio Personale.")

        # pausa pranzo e buono pasto
        p = analisi_pausa(g) if g.timbrature and alternate and not len(versi) % 2 else None
        F1, F2 = orario(PAUSA_INIZIO_FASCIA), orario(PAUSA_FINE_FASCIA)
        if p and p.tipo == "timbrata":
            if p.decurtati:
                spieg = (f"Uscita {orario(p.uscita)}, rientro {orario(p.rientro)}: la pausa conta dalle {F1}"
                         + (f" (i {p.prima_13} min prima delle {F1} non sono pausa né lavoro, salvo "
                            "permesso breve)" if p.prima_13 else "")
                         + f" e deve durare almeno {PAUSA_MINIMA} min; valida {p.durata} min.")
                a.aggiungi(INFO, g.data, f"Pausa pranzo: tolti {p.decurtati} min", spieg,
                           f"Esci per pranzo dalle {F1} in poi e rientra dopo almeno {PAUSA_MINIMA} min; "
                           "se esci prima delle 13:00 per altri motivi usa il codice «permesso breve».")
            elif p.prima_13:
                a.aggiungi(INFO, g.data, f"Uscita per pranzo alle {orario(p.uscita)}, prima delle {F1}",
                           f"I {p.prima_13} min tra l'uscita e le {F1} non contano come pausa.")
            if p.durata and p.durata > PAUSA_MASSIMA:
                a.aggiungi(INFO, g.data, f"Pausa pranzo di {p.durata} min, oltre il massimo di "
                                         f"{PAUSA_MASSIMA}",
                           f"Uscita {orario(p.uscita)}, rientro {orario(p.rientro)}: la parte oltre "
                           f"l'ora è tempo non lavorato.",
                           "Se l'assenza era per altri motivi, giustificala con un permesso.")
        elif p and p.tipo == "fuori_fascia":
            a.aggiungi(ATTENZIONE, g.data, f"Pausa iniziata dopo le {F2} ({orario(p.uscita)})",
                       f"La pausa pranzo deve iniziare tra le {F1} e le {F2}: questa uscita potrebbe "
                       "non valere come pausa (scatto automatico e niente buono pasto).",
                       f"Controlla il conteggio del giorno; per il futuro esci per pranzo entro le {F2}.")
        elif p and p.tipo == "non_timbrata" and p.decurtati:
            a.aggiungi(ATTENZIONE, g.data,
                       f"Pausa non timbrata: tolti {p.decurtati} min"
                       + (", buono pasto perso" if p.decurtati == PAUSA_AUTOMATICA else ""),
                       f"{hm(g.presenza)} di presenza continuativa senza pausa: oltre "
                       f"{hm(SENZA_PAUSA_LIBERO)} si tolgono i minuti eccedenti, da "
                       f"{hm(SENZA_PAUSA_TETTO + 1)} scatta la pausa automatica di {PAUSA_AUTOMATICA} min.",
                       "Se la pausa l'hai fatta ma non timbrata, chiedi l'inserimento di uscita e rientro "
                       "(Le mie richieste → Inserisci timbratura). Altrimenti esci entro "
                       f"{hm(SENZA_PAUSA_LIBERO)} di lavoro.")
        bg = buono_giorno(g)
        if bg and not bg[0] and bg[1] and p and p.tipo == "timbrata":
            a.aggiungi(INFO, g.data, "Buono pasto non maturato", bg[1],
                       f"Servono almeno {hm(BUONO_MIN_PRESENZA)} di lavoro in presenza e almeno "
                       f"{hm(BUONO_MIN_POMERIGGIO)} di lavoro dopo la pausa pranzo.")

        # verifica del conteggio sui giorni solo ordinari
        if p and p.decurtati is not None and _solo_ordinario(g):
            atteso = g.presenza - p.decurtati
            if abs(atteso - g.svolto) > TOLLERANZA_MIN:
                a.aggiungi(ATTENZIONE, g.data, f"Ore conteggiate diverse dal calcolo "
                                               f"({hm(g.svolto)} invece di {hm(atteso)})",
                           f"Presenza da timbrature {hm(g.presenza)}"
                           + (f", pausa decurtata {p.decurtati} min" if p.decurtati else "")
                           + f"; il portale conta {hm(g.svolto)} (differenza {hm(g.svolto - atteso, True)}).",
                           "Controlla la giornata nel cartellino: se non c'è un motivo (permesso breve, "
                           "arrotondamenti) chiedi chiarimenti all'Ufficio Personale.")

        # timbrature inserite a mano
        orig = set(g.timbrature_orig)
        manuali = [t for t in g.timbrature if t not in orig]
        if manuali:
            a.aggiungi(INFO, g.data, "Timbrature inserite manualmente: " +
                       ", ".join(f"{'entrata' if v == 'E' else 'uscita'} {orario(m)}" for v, m in manuali))

    # ---- Richieste ----------------------------------------------------------
    for rq in richieste:
        if rq.giorno_fine < inizio or rq.giorno_inizio > fine:
            continue
        if rq.aperta:
            eta = (oggi - rq.inserita.date()).days if rq.inserita else 0
            liv = ATTENZIONE if eta > GIORNI_RICHIESTA_PENDENTE else INFO
            a.aggiungi(liv, rq.giorno_inizio, f"Richiesta in attesa: {rq.descr}",
                       f"{rq.periodo()} — inserita {eta} giorni fa, esito «{rq.esito}».",
                       "Sollecita il validatore se la giornata deve chiudersi."
                       if liv == ATTENZIONE else "")
            continue
        if rq.respinta:
            a.aggiungi(ATTENZIONE, rq.giorno_inizio, f"Richiesta respinta: {rq.descr}",
                       f"{rq.periodo()} — esito «{rq.esito}». {rq.note}".strip(),
                       "Verifica che la giornata sia coperta da un altro giustificativo.")
            continue
        # richiesta chiusa: deve comparire nel cartellino
        d = max(rq.giorno_inizio, inizio)
        while d <= min(rq.giorno_fine, fine):
            g = per_data.get(d)
            if g and g.elaborato and d < oggi:
                if rq.tipo == "timbratura":
                    presente = (rq.verso, rq.ora_inizio) in g.timbrature
                else:
                    presente = (not g.lavorativo and rq.giorno_fine != rq.giorno_inizio) or any(
                        simili(rq.descr, x["descr"]) for x in g.giustificativi) or any(
                        simili(rq.descr, v[0]) for v in g.voci)
                if not presente:
                    a.aggiungi(ERRORE, d, f"Richiesta «{rq.descr}» chiusa ma assente dal cartellino",
                               f"{rq.periodo()} — stato «{rq.stato}», esito «{rq.esito}»"
                               + (f", validata da {rq.validatore}" if rq.validatore else "") + ".",
                               "Scrivi all'Ufficio Personale indicando data, tipo di richiesta e che "
                               "risulta validata ma non applicata al cartellino; allega la schermata "
                               "di «Le mie richieste».")
                elif rq.esito.lower() == "inviato" and "manual" in rq.stato.lower():
                    a.aggiungi(INFO, d, f"Richiesta «{rq.descr}» chiusa manualmente senza validazione",
                               f"{rq.periodo()}: risulta comunque applicata al cartellino.")
            d += dt.timedelta(days=1)

    # missioni: ore richieste vs ore conteggiate
    missioni = {}
    for rq in richieste:
        if (rq.tipo == "giustificativo" and "MISSIONE" in rq.descr.upper() and "RECUP" not in rq.descr.upper()
                and not rq.aperta and not rq.respinta and inizio <= rq.giorno_inizio <= fine
                and rq.ora_inizio is not None and rq.ora_fine is not None):
            missioni[rq.giorno_inizio] = missioni.get(rq.giorno_inizio, 0) + (rq.ora_fine - rq.ora_inizio)
    for d, richiesto in missioni.items():
        g = per_data.get(d)
        if not g or not g.elaborato or d >= oggi:
            continue
        conteggiato = g.minuti_voce("MISSIONE O TRASF", "ECC.MISSIO")
        if abs(conteggiato - richiesto) > TOLLERANZA_MIN:
            a.aggiungi(ATTENZIONE, d, f"Missione: richieste {hm(richiesto)}, conteggiate {hm(conteggiato)}",
                       "Le fasce orarie della missione non corrispondono alle ore nel cartellino.",
                       "Controlla le richieste «missione a ore» del giorno (orari di partenza e rientro) "
                       "e, se sono giuste, segnala la differenza all'Ufficio Personale.")
        elif g.minuti_voce("ECC.MISSIO"):
            a.aggiungi(INFO, d, f"Missione conteggiata per intero: {hm(conteggiato)}, di cui "
                                f"{hm(g.minuti_voce('ECC.MISSIO'))} eccedenti",
                       "Le ore eccedenti vanno nel residuo «saldo ore ecc. missione» e si usano con "
                       "«Recupero ore eccedenti missione».")

    # ---- Residui ------------------------------------------------------------
    for res in residui:
        for s in res["scadenze"]:
            if s["data"] and s["residuo"] > 0:
                giorni_mancanti = (s["data"].date() - oggi).days
                if 0 <= giorni_mancanti <= GIORNI_AVVISO_SCADENZA:
                    a.aggiungi(ATTENZIONE, None,
                               f"{res['descr']}: {fmt_quantita(s['residuo'], res['unita'])} in scadenza "
                               f"il {s['data']:%d/%m/%Y}",
                               f"Mancano {giorni_mancanti} giorni.",
                               "Usa il residuo prima della scadenza (es. «Recupero ore eccedenti missione») "
                               "oppure chiedi all'Ufficio Personale se è prorogabile.")
        u = res["descr"].upper()
        # i residui sono «a oggi»: il confronto con i recuperi ha senso solo sul mese in corso
        if "MISSIONE" in u and "ECC" in u and res["inizio"] and inizio <= oggi <= fine + dt.timedelta(days=1):
            limite = min(res["fine"].date() if res["fine"] else fine, oggi - dt.timedelta(days=1))
            recuperi = [rq for rq in richieste
                        if rq.tipo == "giustificativo" and "RECUP" in rq.descr.upper()
                        and "MISSIONE" in rq.descr.upper() and not rq.aperta and not rq.respinta
                        and res["inizio"].date() <= rq.giorno_inizio <= limite]
            chiesto = sum(rq.durata or 0 for rq in recuperi)
            if chiesto - res["fruito"] > TOLLERANZA_MIN:
                giorni_r = ", ".join(rq.giorno_inizio.strftime("%d/%m") for rq in recuperi)
                a.aggiungi(ERRORE, None,
                           f"{res['descr']}: recuperi richiesti {hm(chiesto)}, scalati {hm(res['fruito'])}",
                           f"Recuperi chiusi nel periodo: {giorni_r}. Il residuo risulta {hm(res['residuo'])}.",
                           "I recuperi non sono stati applicati: segnala all'Ufficio Personale le date "
                           "indicate (vedi anche le richieste assenti dal cartellino).")
        if u.startswith("FERIE") and res["residuo"] > 0 and mese >= 11:
            a.aggiungi(INFO, None, f"Ferie residue: {fmt_quantita(res['residuo'], res['unita'])}",
                       "Fine anno vicina: verifica entro quando vanno godute.")

    # ---- Buoni pasto ---------------------------------------------------------
    elenco = ", ".join(d.strftime("%d/%m") for d in r["buoni_giorni"]) or "nessuno"
    if r["buoni_portale"] is not None and r["da_elaborare"] == 0:
        if r["buoni_portale"] != r["buoni_stimati"]:
            a.aggiungi(ATTENZIONE, None,
                       f"Buoni pasto: il portale ne conta {r['buoni_portale']}, dalle timbrature ne "
                       f"risultano {r['buoni_stimati']}",
                       f"Giorni con almeno {hm(BUONO_MIN_PRESENZA)} in presenza, pausa valida e almeno "
                       f"{hm(BUONO_MIN_POMERIGGIO)} di lavoro dopo la pausa: {elenco}.",
                       f"Confronta i giorni con il cartellino; per chiarimenti scrivi a {EMAIL_BUONI}.")
    else:
        a.aggiungi(INFO, None, f"Buoni pasto maturati finora (stima): {r['buoni_stimati']}",
                   f"Giorni: {elenco}. Il portale riporta il numero a mese elaborato.")

    # ---- Voci mensili -------------------------------------------------------
    for v in voci:
        if v["descr"].upper().startswith("EP SALDO TRIM") and v["rif"] and \
                (v["rif"].year, v["rif"].month) == (anno, mese):
            r["ep_saldo_trim"] = v["valore"]
            if v["valore"] < 0:
                a.aggiungi(ATTENZIONE, None, f"Saldo EP del trimestre negativo: {hm(v['valore'])}",
                           "Il saldo trimestrale va riportato almeno a zero entro fine trimestre.",
                           "Recupera le ore mancanti o giustificale prima della chiusura del trimestre.")
            elif mese in (3, 6, 9, 12):
                a.aggiungi(INFO, None, f"Il trimestre si chiude il {fine:%d/%m}: saldo EP attuale "
                                       f"{hm(v['valore'], True)}")
    return a


def _saldo_ep(voci, anno, mese) -> Optional[int]:
    for v in voci:
        if v["descr"].upper().startswith("EP SALDO TRIM") and v["rif"] and \
                (v["rif"].year, v["rif"].month) == (anno, mese):
            return v["valore"]
    return None


def _rimedio_difetto(residui) -> str:
    extra = ""
    for res in residui:
        if "MISSIONE" in res["descr"].upper() and res["residuo"] > 0:
            extra = (f" Hai {hm(res['residuo'])} di ore eccedenti in missione: puoi coprire il "
                     f"difetto con «Recupero ore eccedenti missione».")
    return ("Inserisci un giustificativo per le ore mancanti (Le mie richieste → Inserisci "
            "giustificativo: permesso, ferie, recupero, lavoro agile...)." + extra)


# --------------------------------------------------------------------------
# Confronto con l'esecuzione precedente
# --------------------------------------------------------------------------

def istantanea(giorni) -> dict:
    return {g.data.isoformat(): {"stato": g.stato, "svolto": g.svolto,
                                 "voci": sorted(f"{d} {hm(v)}" for d, v, _ in g.voci),
                                 "giust": sorted(x["descr"] for x in g.giustificativi),
                                 "anomalie": sorted(x["descr"] for x in g.anomalie)}
            for g in giorni}


def confronta(prima: dict, dopo: dict) -> list:
    out = []
    for k in sorted(dopo):
        if k not in prima or prima[k] == dopo[k]:
            continue
        diff = []
        for campo, nome in (("stato", "stato"), ("svolto", "svolte"), ("voci", "voci"),
                            ("giust", "giustificativi"), ("anomalie", "anomalie")):
            a, b = prima[k].get(campo), dopo[k].get(campo)
            if a != b:
                if campo == "svolto":
                    a, b = hm(a), hm(b)
                elif isinstance(a, list):
                    a, b = "; ".join(a) or "—", "; ".join(b) or "—"
                diff.append((nome, a, b))
        out.append((dt.date.fromisoformat(k), diff))
    return out


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def testo_console(a: Analisi) -> str:
    r = a.riepilogo
    righe = [f"CARTELLINO {NOMI_MESI[a.mese - 1].upper()} {a.anno}  (analisi del {a.oggi:%d/%m/%Y})", ""]
    if r.get("ultimo_elaborato"):
        righe.append(f"Giorni elaborati fino al {r['ultimo_elaborato']:%d/%m}; "
                     f"{r['da_elaborare']} giorni ancora da elaborare.")
    righe += [f"Teoriche {hm(r['teorico'])}   Svolte {hm(r['svolto'])}   Saldo {hm(r['saldo'], True)}",
              f"  in sede: {r['sede_giorni']} gg, presenza {hm(r['sede_presenza'])}, "
              f"conteggiate {hm(r['sede_conteggiate'])} (pausa decurtata {hm(r['pausa_persa'])})",
              f"  lavoro agile: {r['agile_giorni']} gg, {hm(r['agile_min'])}",
              f"  missione: {r['missione_giorni']} gg, {hm(r['missione_min'] + r['missione_ecc'])} "
              f"(di cui eccedenti {hm(r['missione_ecc'])})",
              f"  ore eccedenti ordinarie {hm(r['eccedenze'])}, ore in difetto {hm(r['difetto'])}",
              f"  buoni pasto: {r['buoni_stimati']} dalle timbrature"
              + (f", {r['buoni_portale']} secondo il portale" if r['buoni_portale'] is not None else "")]
    if r.get("ep_saldo_trim") is not None:
        righe.append(f"  saldo EP trimestre corrente {hm(r['ep_saldo_trim'], True)}")
    for d, v in r["assenze"].items():
        righe.append(f"  assenza {d}: {hm(v)}")
    righe.append("")
    seg = sorted(a.segnalazioni, key=lambda s: (ORDINE_LIVELLI[s.livello], s.giorno or dt.date.min))
    n = {lv: sum(1 for s in seg if s.livello == lv) for lv in ORDINE_LIVELLI}
    righe.append(f"Segnalazioni: {n[ERRORE]} errori, {n[ATTENZIONE]} da verificare, {n[INFO]} informazioni")
    for s in seg:
        if s.livello == INFO:
            continue
        g = fmt_data(s.giorno) + " " if s.giorno else ""
        righe.append(f"  [{s.livello}] {g}{s.titolo}")
        if s.dettaglio:
            righe.append(f"      {s.dettaglio}")
        if s.rimedio:
            righe.append(f"      → {s.rimedio}")
    if a.modifiche:
        righe += ["", "Cambiato dall'ultima esecuzione:"]
        for d, diff in a.modifiche:
            righe.append(f"  {fmt_data(d)}: " + "; ".join(f"{c}: {x} → {y}" for c, x, y in diff))
    return "\n".join(righe)


_CSS = """
body{font:14px/1.45 -apple-system,Segoe UI,Roboto,sans-serif;margin:24px auto;max-width:1100px;color:#222;padding:0 16px}
h1{font-size:22px;margin-bottom:4px}h2{font-size:17px;margin-top:28px;border-bottom:1px solid #ddd;padding-bottom:4px}
.sub{color:#666;margin-top:0}.kpi{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}
.kpi div{background:#f5f6f8;border-radius:8px;padding:10px 14px;min-width:120px}.kpi b{display:block;font-size:20px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #eee;padding:5px 6px;text-align:left;vertical-align:top}
th{background:#fafafa}td.n{text-align:right;white-space:nowrap}tr.we td{color:#999}tr.err td{background:#fdecea}tr.att td{background:#fff8e5}
.seg{border-left:4px solid #999;padding:6px 10px;margin:8px 0;background:#fafafa}.seg.ERRORE{border-color:#c62828;background:#fdecea}
.seg.ATTENZIONE{border-color:#e0a000;background:#fff8e5}.seg.INFO{border-color:#6b8fb5}.seg p{margin:2px 0}.rim{color:#1b5e20}
.lv{font-weight:600;font-size:12px}.neg{color:#c62828}.pos{color:#1b5e20}
"""


def report_html(a: Analisi) -> str:
    e = html.escape
    r = a.riepilogo

    def sg(m):
        return f'<span class="{"neg" if m < 0 else "pos"}">{hm(m, True)}</span>'

    per_giorno = {}
    for s in a.segnalazioni:
        if s.giorno:
            per_giorno.setdefault(s.giorno, set()).add(s.livello)

    out = [f"<!DOCTYPE html><html lang='it'><head><meta charset='utf-8'><title>Cartellino "
           f"{NOMI_MESI[a.mese - 1]} {a.anno}</title><style>{_CSS}</style></head><body>",
           f"<h1>Cartellino {NOMI_MESI[a.mese - 1]} {a.anno}</h1>",
           f"<p class='sub'>Analisi del {a.oggi:%d/%m/%Y}"
           + (f" · giorni elaborati fino al {r['ultimo_elaborato']:%d/%m}" if r.get("ultimo_elaborato") else "")
           + f" · {r['da_elaborare']} giorni da elaborare</p>",
           "<div class='kpi'>",
           f"<div>Teoriche<b>{hm(r['teorico'])}</b></div>",
           f"<div>Svolte<b>{hm(r['svolto'])}</b></div>",
           f"<div>Saldo mese<b>{sg(r['saldo'])}</b></div>"]
    if r.get("ep_saldo_trim") is not None:
        out.append(f"<div>Saldo EP trimestre<b>{sg(r['ep_saldo_trim'])}</b></div>")
    out.append(f"<div>Ore eccedenti<b>{hm(r['eccedenze'] + r['missione_ecc'])}</b></div>"
               f"<div>Ore in difetto<b>{hm(r['difetto'])}</b></div>"
               f"<div>Buoni pasto<b>{r['buoni_stimati']}"
               + (f" <small>(portale {r['buoni_portale']})</small>" if r['buoni_portale'] is not None else "")
               + "</b></div></div>")
    out.append("<table><tr><th>Componente</th><th>Giorni</th><th>Ore</th><th>Note</th></tr>"
               f"<tr><td>In sede</td><td class='n'>{r['sede_giorni']}</td><td class='n'>{hm(r['sede_conteggiate'])}</td>"
               f"<td>presenza da timbrature {hm(r['sede_presenza'])}, pausa decurtata {hm(r['pausa_persa'])}</td></tr>"
               f"<tr><td>Lavoro agile</td><td class='n'>{r['agile_giorni']}</td><td class='n'>{hm(r['agile_min'])}</td><td></td></tr>"
               f"<tr><td>Missione</td><td class='n'>{r['missione_giorni']}</td>"
               f"<td class='n'>{hm(r['missione_min'] + r['missione_ecc'])}</td>"
               f"<td>di cui {hm(r['missione_ecc'])} eccedenti (residuo missione)</td></tr>")
    for d, v in r["assenze"].items():
        out.append(f"<tr><td>{e(d)}</td><td></td><td class='n'>{hm(v)}</td><td>assenza</td></tr>")
    out.append("</table>")
    if r.get("ep_saldo_trim") is not None:
        out.append("<p class='sub'>Categoria EP: niente straordinario retribuito; le ore oltre "
                   "l'orario confluiscono nel saldo trimestrale (ordinarie) o nel residuo «saldo ore "
                   "ecc. missione» (missioni).</p>")
    else:
        out.append("<p class='sub'>Le ore eccedenti non sono straordinario autorizzato: per farle "
                   "riconoscere serve l'autorizzazione prevista per la propria categoria.</p>")

    out.append("<h2>Segnalazioni</h2>")
    seg = sorted(a.segnalazioni, key=lambda s: (ORDINE_LIVELLI[s.livello], s.giorno or dt.date.min))
    if not seg:
        out.append("<p>Nessuna segnalazione.</p>")
    for s in seg:
        g = fmt_data(s.giorno) + " · " if s.giorno else ""
        out.append(f"<div class='seg {s.livello}'><p><span class='lv'>{s.livello}</span> {e(g)}<b>{e(s.titolo)}</b></p>"
                   + (f"<p>{e(s.dettaglio)}</p>" if s.dettaglio else "")
                   + (f"<p class='rim'>→ {e(s.rimedio)}</p>" if s.rimedio else "") + "</div>")

    if a.modifiche:
        out.append("<h2>Cambiato dall'ultima esecuzione</h2><table><tr><th>Giorno</th><th>Campo</th>"
                   "<th>Prima</th><th>Ora</th></tr>")
        for d, diff in a.modifiche:
            for c, x, y in diff:
                out.append(f"<tr><td>{fmt_data(d)}</td><td>{e(c)}</td><td>{e(str(x))}</td><td>{e(str(y))}</td></tr>")
        out.append("</table>")

    out.append("<h2>Giorni</h2><table><tr><th>Giorno</th><th>Stato</th><th>Attività</th><th>Timbrature</th>"
               "<th>Voci</th><th>Teor.</th><th>Svolte</th><th>Saldo</th><th>Buono</th></tr>")
    for g in a.giorni:
        if not (g.data.year == a.anno and g.data.month == a.mese):
            continue
        liv = per_giorno.get(g.data, set())
        cls = "err" if ERRORE in liv else ("att" if ATTENZIONE in liv else ("we" if not g.teorico else ""))
        timb = " ".join(f"{v}{orario(m)}" for v, m in g.timbrature)
        voci = "<br>".join(f"{e(d)} {hm(v)}" for d, v, _ in g.voci)
        saldo = (g.svolto - (g.teorico or 0)) if g.elaborato and g.data < a.oggi else None
        bg = buono_giorno(g) if g.elaborato else None
        buono = ("sì" if bg[0] else f"<span title='{e(bg[1])}'>no</span>") if bg else ""
        out.append(f"<tr class='{cls}'><td>{fmt_data(g.data)}</td><td>{e(g.stato)}</td><td>{e(g.descr_attivita())}</td>"
                   f"<td>{timb}</td><td>{voci}</td><td class='n'>{hm(g.teorico) if g.teorico else ''}</td>"
                   f"<td class='n'>{hm(g.svolto) if g.svolto else ''}</td>"
                   f"<td class='n'>{sg(saldo) if saldo else ''}</td><td>{buono}</td></tr>")
    out.append("</table>")

    inizio, fine = dt.date(a.anno, a.mese, 1), ultimo_giorno(a.anno, a.mese)
    rich = [x for x in a.richieste if not (x.giorno_fine < inizio or x.giorno_inizio > fine)]
    out.append("<h2>Richieste del mese</h2>")
    if rich:
        out.append("<table><tr><th>Periodo</th><th>Richiesta</th><th>Stato</th><th>Esito</th><th>Validatore</th></tr>")
        for x in rich:
            out.append(f"<tr><td>{e(x.periodo())}</td><td>{e(x.descr)}</td><td>{e(x.stato)}</td>"
                       f"<td>{e(x.esito)}</td><td>{e(x.validatore)}</td></tr>")
        out.append("</table>")
    else:
        out.append("<p>Nessuna richiesta.</p>")

    out.append("<h2>Residui</h2><table><tr><th>Voce</th><th>Maturato</th><th>Da maturare</th><th>Fruito</th>"
               "<th>Residuo</th><th>Scadenza</th></tr>")
    for x in a.residui:
        sc = ", ".join(f"{s['data']:%d/%m/%Y}" for s in x["scadenze"] if s["data"]) or \
             (f"{x['fine']:%d/%m/%Y}" if x["fine"] else "")
        out.append(f"<tr><td>{e(x['descr'])}</td><td class='n'>{fmt_quantita(x['maturato'], x['unita'])}</td>"
                   f"<td class='n'>{fmt_quantita(x['da_maturare'], x['unita'])}</td>"
                   f"<td class='n'>{fmt_quantita(x['fruito'], x['unita'])}</td>"
                   f"<td class='n'><b>{fmt_quantita(x['residuo'], x['unita'])}</b></td><td>{sc}</td></tr>")
    out.append("</table>")

    out.append("<h2>Voci del mese</h2><table><tr><th>Voce</th><th>Valore</th><th>Riferimento</th></tr>")
    for v in a.voci:
        if not v["rif"] or (a.anno * 12 + a.mese) - (v["rif"].year * 12 + v["rif"].month) > 2:
            continue
        rif = f"{NOMI_MESI[v['rif'].month - 1]} {v['rif'].year}"
        out.append(f"<tr><td>{e(v['descr'])}</td><td class='n'>{fmt_quantita(v['valore'], v['formato'])}</td>"
                   f"<td>{rif}</td></tr>")
    out.append("</table><p class='sub'>Generato da startweb_check.py</p></body></html>")
    return "\n".join(out)


def scrivi_csv(a: Analisi, percorso: Path) -> None:
    with open(percorso, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["data", "stato", "attivita", "timbrature", "voci", "teorico", "svolto", "saldo",
                     "presenza_timbrature", "pausa_decurtata_min", "buono_pasto", "segnalazioni"])
        seg = {}
        for s in a.segnalazioni:
            if s.giorno:
                seg.setdefault(s.giorno, []).append(f"[{s.livello}] {s.titolo}")
        for g in a.giorni:
            if not (g.data.year == a.anno and g.data.month == a.mese):
                continue
            saldo = (g.svolto - (g.teorico or 0)) if g.elaborato and g.data < a.oggi else ""
            p = analisi_pausa(g) if g.timbrature else None
            bg = buono_giorno(g)
            w.writerow([g.data.isoformat(), g.stato, g.descr_attivita(),
                        " ".join(f"{v}{orario(m)}" for v, m in g.timbrature),
                        " | ".join(f"{d} {hm(v)}" for d, v, _ in g.voci),
                        hm(g.teorico) if g.teorico is not None else "", hm(g.svolto),
                        hm(saldo, True) if saldo != "" else "", hm(g.presenza) if g.timbrature else "",
                        p.decurtati if p and p.decurtati else "",
                        ("si" if bg[0] else "no") if bg else "", " / ".join(seg.get(g.data, []))])


# --------------------------------------------------------------------------
# Credenziali e configurazione
# --------------------------------------------------------------------------

def carica_config() -> dict:
    if FILE_CONFIG.exists():
        try:
            return json.loads(FILE_CONFIG.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {}


def salva_config(cfg: dict) -> None:
    CARTELLA_DATI.mkdir(parents=True, exist_ok=True)
    FILE_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def _keyring():
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def password_per(utente: str) -> str:
    pw = os.environ.get("STARTWEB_PASSWORD")
    if pw:
        return pw
    # file con la sola password (utile per cron su Linux, dove il portachiavi
    # di sistema spesso non è raggiungibile): deve essere leggibile solo dall'utente
    fpw = os.environ.get("STARTWEB_PASSWORD_FILE")
    if fpw:
        p = Path(fpw).expanduser()
        if os.name == "posix" and p.stat().st_mode & 0o077:
            raise StartWebError(f"{p} è leggibile da altri utenti: esegui  chmod 600 {p}")
        return p.read_text(encoding="utf-8").strip()
    kr = _keyring()
    if kr:
        try:
            pw = kr.get_password(SERVIZIO_KEYRING, utente)
        except Exception:
            pw = None
        if pw:
            return pw
    if sys.stdin.isatty():
        return getpass.getpass(f"Password StartWeb per {utente}: ")
    raise StartWebError("Password non disponibile: usa --salva-credenziali oppure la variabile "
                        "d'ambiente STARTWEB_PASSWORD.")


# --------------------------------------------------------------------------
# Esecuzione
# --------------------------------------------------------------------------

FILE_RAW = ("cartellino", "richieste", "voci", "residui")


def scarica(utente: str, password: str, iddip: int, anno: int, mese: int) -> dict:
    sw = StartWeb()
    sw.login(utente, password)
    d1, d2 = dt.date(anno, mese, 1), ultimo_giorno(anno, mese)
    return {
        "cartellino": sw.cartellino(iddip, d1, d2),
        # dall'inizio dell'anno: servono per controllare i recuperi scalati dai residui
        "richieste": sw.richieste(iddip, dt.date(anno, 1, 1), d2),
        "voci": sw.voci(iddip, d1, d2),
        "residui": sw.residui(iddip, d1),
    }


def esegui(raw: dict, anno: int, mese: int, oggi: dt.date, precedente: Optional[dict]) -> Analisi:
    giorni, totali_voce = leggi_cartellino(raw["cartellino"])
    a = analizza(giorni, totali_voce, leggi_richieste(raw["richieste"]), leggi_residui(raw["residui"]),
                 leggi_voci(raw["voci"]), anno, mese, oggi)
    if precedente:
        a.modifiche = confronta(precedente, istantanea(giorni))
    return a


def ultima_istantanea(cartella_mese: Path, esclusa: Optional[Path] = None) -> Optional[dict]:
    if not cartella_mese.exists():
        return None
    esec = sorted(p for p in cartella_mese.iterdir() if p.is_dir() and p != esclusa)
    for p in reversed(esec):
        f = p / "giorni.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    return None


# testi di argparse in italiano (argparse li passa da gettext: qui li sostituiamo)
_ARGPARSE_IT = {
    "usage: ": "uso: ",
    "options": "opzioni",
    "optional arguments": "opzioni",
    "positional arguments": "argomenti",
    "show this help message and exit": "mostra questo aiuto ed esce",
    "%(prog)s: error: %(message)s\n": "%(prog)s: errore: %(message)s\n",
    "the following arguments are required: %s": "mancano gli argomenti obbligatori: %s",
    "unrecognized arguments: %s": "argomenti non riconosciuti: %s",
    "expected one argument": "serve un valore",
    "invalid choice: %(value)r (choose from %(choices)s)": "scelta non valida: %(value)r (scegli fra %(choices)s)",
    "argument %(argument_name)s: %(message)s": "argomento %(argument_name)s: %(message)s",
}
_gettext_originale = argparse._
argparse._ = lambda testo: _ARGPARSE_IT.get(testo, _gettext_originale(testo))

AIUTO = """\
startweb_check: cartellino StartWeb e ore da rendicontare

Uso:  ./run.sh [COMANDO] [opzioni]
      ./run.sh help [COMANDO]      questo aiuto, o quello di un comando

Comandi
  controlla    anomalie del cartellino di un mese: timbrature, pause, buoni
               pasto, richieste. È il comando predefinito, si può omettere.
               Legge il portale; non scrive nel registro.
  rendiconta   ore per giorno di un periodo: lavorate per la Scuola,
               già dichiarate sui progetti e ancora libere, con i controlli.
               Legge il portale e il registro. Con --proponi scrive nel
               registro una proposta di ore per un progetto.
  registra     gestisce il registro delle ore dichiarate (dati/registro.csv):
               importa i timesheet consegnati, mostra i totali, conferma o
               annulla le proposte. Non si collega al portale.

Il ciclo tipico
  1. ore già consegnate      ./run.sh registra importa FILE --progetto P --tipo sssa
  2. ore da rendicontare     ./run.sh rendiconta --dal ... --al ... --proponi P --tipo sssa --ore 60
                             correggi le righe «proposta» in dati/registro.csv, poi
                             ./run.sh registra conferma --progetto P
  3. verifica                ./run.sh rendiconta --mese 2026-11     (controlli)
                             ./run.sh registra mostra --dal 2026-01-01   (totali)

Esempi
  ./run.sh                                 cartellino del mese corrente
  ./run.sh --mese prec                     cartellino del mese precedente
  ./run.sh rendiconta --mese 2026-11       ore di novembre
  ./run.sh registra mostra                 totali del registro

Dettagli di ogni comando:  ./run.sh help controlla | rendiconta | registra
Codici di uscita: 0 tutto a posto, 1 problemi trovati, 2 esecuzione fallita.
Documentazione completa: README.md
"""

COMANDI = ("controlla", "rendiconta", "registra")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # aiuto generale: ./run.sh help | -h | --help ; ./run.sh help COMANDO
    if argv and argv[0] in ("help", "aiuto", "-h", "--help"):
        if len(argv) > 1 and argv[1] in COMANDI:
            argv = [argv[1], "--help"]
        else:
            print(AIUTO, end="")
            return 0
    if argv and not argv[0].startswith("-") and argv[0] not in COMANDI:
        print(f"ERRORE: comando «{argv[0]}» sconosciuto. Comandi: {', '.join(COMANDI)}.\n"
              "Per l'aiuto: ./run.sh help", file=sys.stderr)
        return 2
    # comandi: "controlla" (predefinito), "rendiconta", "registra"
    if argv and argv[0] == "rendiconta":
        import rendiconta
        return rendiconta.main(argv[1:])
    if argv and argv[0] == "registra":
        import registra
        return registra.main(argv[1:])
    if argv and argv[0] == "controlla":
        argv = argv[1:]
    ap = argparse.ArgumentParser(
        prog="run.sh [controlla]", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Scarica il cartellino di un mese e segnala le anomalie: timbrature mancanti,\n"
                    "pause, buoni pasto, richieste non applicate, residui in scadenza.\n"
                    "Il report HTML e il CSV vanno in dati/.",
        epilog="esempi:\n"
               "  ./run.sh                          mese corrente\n"
               "  ./run.sh --mese prec              mese precedente\n"
               "  ./run.sh --mese 2026-11 --no-apri\n"
               "  ./run.sh --salva-credenziali      primo utilizzo: salva utente e password\n\n"
               "codici di uscita: 0 nessun problema, 1 anomalie da sistemare, 2 esecuzione fallita.\n"
               "Altri comandi: ./run.sh help")
    ap.add_argument("--mese", help="mese da analizzare: AAAA-MM, oppure \"prec\" per il mese precedente (predefinito: mese corrente)")
    gc = ap.add_argument_group("accesso al portale")
    gc.add_argument("--salva-credenziali", action="store_true",
                    help="chiede utente e password, verifica il login e li salva nel portachiavi")
    gc.add_argument("--utente", help="utente StartWeb (salvato in config.json)")
    gc.add_argument("--iddip", type=int, help="ID dipendente StartWeb (salvato in config.json)")
    go = ap.add_argument_group("output")
    go.add_argument("--no-apri", action="store_true", help="non aprire il report nel browser")
    go.add_argument("--silenzioso", action="store_true", help="stampa solo errori e segnalazioni")
    gt = ap.add_argument_group("per prove")
    gt.add_argument("--da-cartella", type=Path,
                    help="analizza dati già scaricati (cartella con cartellino.json, richieste.json, ...)")
    gt.add_argument("--oggi", help="data di riferimento AAAA-MM-GG")
    args = ap.parse_args(argv)

    oggi = dt.date.fromisoformat(args.oggi) if args.oggi else dt.date.today()
    if args.mese in ("prec", "precedente"):
        p = oggi.replace(day=1) - dt.timedelta(days=1)
        anno, mese = p.year, p.month
    elif args.mese:
        m = re.fullmatch(r"(\d{4})-(\d{1,2})", args.mese.strip())
        if not m or not 1 <= int(m.group(2)) <= 12:
            print(f"ERRORE: --mese «{args.mese}» non valido: usa AAAA-MM oppure prec", file=sys.stderr)
            return 2
        anno, mese = int(m.group(1)), int(m.group(2))
    else:
        anno, mese = oggi.year, oggi.month

    cfg = carica_config()
    if args.utente:
        cfg["utente"] = args.utente
    if args.iddip:
        cfg["iddip"] = args.iddip

    try:
        if args.salva_credenziali:
            utente = args.utente or input(f"Utente StartWeb [{cfg.get('utente', '')}]: ").strip() or cfg.get("utente")
            pw = getpass.getpass("Password StartWeb: ")
            StartWeb().login(utente, pw)
            cfg["utente"] = utente
            kr = _keyring()
            if kr:
                kr.set_password(SERVIZIO_KEYRING, utente, pw)
                print("Login riuscito: password salvata nel portachiavi del sistema.")
            else:
                print("Login riuscito. Il pacchetto 'keyring' non è installato: la password non è "
                      "stata salvata (pip install keyring).")
            salva_config(cfg)
            return 0

        if args.da_cartella:
            raw = {k: json.loads((args.da_cartella / f"{k}.json").read_text(encoding="utf-8"), strict=False)
                   for k in FILE_RAW}
            cartella_run = None
        else:
            if not cfg.get("utente"):
                raise StartWebError("Utente non configurato: esegui prima  --salva-credenziali  "
                                    "oppure passa --utente.")
            if not cfg.get("iddip"):
                raise StartWebError("ID dipendente non configurato: passa --iddip (lo trovi nell'indirizzo "
                                    "della pagina Riepiloghi del portale, parametro iddip=...).")
            salva_config(cfg)
            raw = scarica(cfg["utente"], password_per(cfg["utente"]), int(cfg["iddip"]), anno, mese)
            base_run = CARTELLA_DATI / "archivio" / f"{anno}-{mese:02d}" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            cartella_run, n = base_run, 1
            while cartella_run.exists():
                n += 1
                cartella_run = base_run.with_name(f"{base_run.name}_{n}")
            cartella_run.mkdir(parents=True)
            for k in FILE_RAW:
                (cartella_run / f"{k}.json").write_text(json.dumps(raw[k], ensure_ascii=False), encoding="utf-8")

        cartella_mese = CARTELLA_DATI / "archivio" / f"{anno}-{mese:02d}"
        precedente = ultima_istantanea(cartella_mese, esclusa=cartella_run) if cartella_run else None
        a = esegui(raw, anno, mese, oggi, precedente)
    except StartWebError as ex:
        print(f"ERRORE: {ex}", file=sys.stderr)
        return 2
    except Exception as ex:  # rete, formato inatteso...
        print(f"ERRORE inatteso: {type(ex).__name__}: {ex}", file=sys.stderr)
        return 2

    if cartella_run:
        (cartella_run / "giorni.json").write_text(json.dumps(istantanea(a.giorni), ensure_ascii=False),
                                                 encoding="utf-8")
    CARTELLA_DATI.mkdir(parents=True, exist_ok=True)
    f_html = CARTELLA_DATI / f"cartellino_{anno}-{mese:02d}.html"
    f_csv = CARTELLA_DATI / f"cartellino_{anno}-{mese:02d}.csv"
    f_html.write_text(report_html(a), encoding="utf-8")
    scrivi_csv(a, f_csv)

    testo = testo_console(a)
    if args.silenzioso:
        testo = "\n".join(l for l in testo.splitlines() if l.startswith(("  [", "      ", "Segnal")))
    print(testo)
    print(f"\nReport: {f_html}\nCSV:    {f_csv}")
    if not args.no_apri and not args.silenzioso:
        try:
            webbrowser.open(f_html.as_uri())
        except Exception:
            pass
    return 1 if any(s.livello == ERRORE for s in a.segnalazioni) else 0


if __name__ == "__main__":
    sys.exit(main())
