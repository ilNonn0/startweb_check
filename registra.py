#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
registra — gestisce il registro unico delle ore già dichiarate su progetti della Scuola (SSSA)
e su attività private (incarichi esterni autorizzati).

Il registro è dati/registro.csv: lo script lo legge e, con «importa», lo alimenta
dai timesheet già consegnati. «rendiconta» lo usa per calcolare le ore residue
e segnalare sovrapposizioni.

Uso (attraverso run.sh):
    ./run.sh registra importa FILE --progetto CONTO-TERZI --tipo sssa --persona "Rossi"
    ./run.sh registra importa FILE.xls --progetto PROGETTO-UE --tipo privata
    ./run.sh registra mostra [--dal AAAA-MM-GG] [--al AAAA-MM-GG]
    ./run.sh registra conferma --progetto NOME [--dal ...] [--al ...]   # proposte -> dichiarate
    ./run.sh registra annulla --progetto NOME [--dal ...] [--al ...]    # elimina le proposte

Ogni voce ha uno stato: vuoto (ore dichiarate) oppure «proposta» (ore suggerite da
«rendiconta --proponi», da controllare e poi confermare o annullare).

Formati importabili:
  - griglia mensile per persona (CSV, XLS o XLSX): una riga di intestazione del mese
    (es. «Sep-26», «set-26», «settembre 2026»), poi «Nominativo, 1, 2, ... 31, Totale»
    e una riga per persona; serve --persona per scegliere la riga;
  - time recording per work package (XLS o XLSX, es. modello Horizon Europe):
    un foglio per mese con una riga di date e una riga per WP; tutte le ore sono
    della persona del timesheet.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import startweb_check as sw

FILE_REGISTRO = sw.CARTELLA_DATI / "registro.csv"
CAMPI = ["data", "progetto", "tipo", "ore", "attivita", "fonte", "nota", "stato"]
PROPOSTA = "proposta"
TIPI = ("sssa", "privata")

MESI = {"gen": 1, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "mag": 5, "may": 5, "giu": 6, "jun": 6,
        "lug": 7, "jul": 7, "ago": 8, "aug": 8, "set": 9, "sep": 9, "ott": 10, "oct": 10,
        "nov": 11, "dic": 12, "dec": 12}


@dataclass
class Voce:
    data: dt.date
    progetto: str
    tipo: str            # "sssa" | "privata"
    minuti: int
    attivita: str = ""
    fonte: str = ""
    nota: str = ""
    stato: str = ""      # "" = dichiarata, "proposta" = da confermare

    @property
    def proposta(self) -> bool:
        return self.stato == PROPOSTA

    def riga(self) -> list:
        return [self.data.isoformat(), self.progetto, self.tipo, sw.hm(self.minuti),
                self.attivita, self.fonte, self.nota, self.stato]


# --------------------------------------------------------------------------
# Lettura e scrittura del registro
# --------------------------------------------------------------------------

def leggi_ore(testo) -> int:
    """'4' -> 240, '4:30' -> 270, '4,5' / '4.5' -> 270."""
    if isinstance(testo, (int, float)):
        return int(round(float(testo) * 60))
    s = str(testo).strip().replace(",", ".")
    if not s:
        return 0
    if ":" in s:
        h, m, *_ = s.split(":")          # anche 4:30:00, come lo salva Excel
        return int(h) * 60 + int(m)
    return int(round(float(s) * 60))


def leggi_data(testo: str) -> dt.date:
    """'2026-10-09' oppure, come la salva Excel in italiano, '09/10/2026' o '9/10/26'."""
    s = str(testo).strip()
    if "/" in s:
        g, m, a = (int(x) for x in s.split("/"))
        return dt.date(a + 2000 if a < 100 else a, m, g)
    return dt.date.fromisoformat(s[:10])


def leggi_registro(percorso: Path = None) -> list:
    """Legge il registro; le righe che iniziano con # sono commenti."""
    percorso = Path(percorso or FILE_REGISTRO)
    if not percorso.exists():
        return []
    voci = []
    try:
        testo = percorso.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:              # CSV salvato da Excel senza UTF-8
        testo = percorso.read_text(encoding="cp1252")
    righe = [r for r in testo.splitlines()
             if r.strip(" ;\t") and not r.lstrip().startswith("#")]   # Excel aggiunge righe di soli ;
    for n, r in enumerate(csv.DictReader(righe, delimiter=";"), start=2):
        try:
            tipo = (r.get("tipo") or "").strip().lower()
            if tipo not in TIPI:
                raise ValueError(f"tipo «{tipo}» (usa sssa o privata)")
            stato = (r.get("stato") or "").strip().lower()
            if stato in ("dichiarata", "confermata"):
                stato = ""
            if stato not in ("", PROPOSTA):
                raise ValueError(f"stato «{stato}» (lascia vuoto oppure scrivi {PROPOSTA})")
            voci.append(Voce(leggi_data(r["data"]), r["progetto"].strip(), tipo,
                             leggi_ore(r["ore"]), (r.get("attivita") or "").strip(),
                             (r.get("fonte") or "").strip(), (r.get("nota") or "").strip(), stato))
        except (KeyError, ValueError, AttributeError) as ex:
            raise sw.StartWebError(f"{percorso.name}, riga {n}: valore non valido ({ex}).")
    return voci


def scrivi_registro(voci: list, percorso: Path = None) -> None:
    percorso = Path(percorso or FILE_REGISTRO)
    percorso.parent.mkdir(parents=True, exist_ok=True)
    voci = sorted(voci, key=lambda v: (v.data, v.tipo, v.progetto, v.attivita))
    with open(percorso, "w", encoding="utf-8", newline="") as f:
        f.write("# Registro delle ore dichiarate. tipo: sssa (progetti della Scuola) o privata\n"
                "# (incarichi esterni). ore: 4, 4:30 o 4,5. stato: vuoto = dichiarata,\n"
                "# proposta = da confermare (registra conferma). Le righe con # sono commenti.\n")
        w = csv.writer(f, delimiter=";")
        w.writerow(CAMPI)
        for v in voci:
            w.writerow(v.riga())


# --------------------------------------------------------------------------
# Lettura dei file da importare: ogni file diventa una lista di fogli,
# ognuno una lista di righe con valori Python (date come dt.date)
# --------------------------------------------------------------------------

def _fogli_csv(percorso: Path) -> list:
    dati = percorso.read_bytes()
    for codifica in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            testo = dati.decode(codifica)
            break
        except UnicodeDecodeError:
            continue
    separatore = ";" if testo.count(";") > testo.count(",") else ","
    return [("csv", [list(r) for r in csv.reader(testo.splitlines(), delimiter=separatore)])]


def _fogli_xls(percorso: Path) -> list:
    try:
        import xlrd
    except ImportError:
        raise sw.StartWebError("Manca il pacchetto xlrd (file .xls): rilancia ./install.sh")
    libro = xlrd.open_workbook(str(percorso))
    fogli = []
    for sh in libro.sheets():
        righe = []
        for r in range(sh.nrows):
            riga = []
            for c in range(sh.ncols):
                v = sh.cell_value(r, c)
                if sh.cell_type(r, c) == xlrd.XL_CELL_DATE:
                    v = xlrd.xldate_as_datetime(v, libro.datemode).date()
                riga.append(v)
            righe.append(riga)
        fogli.append((sh.name, righe))
    return fogli


def _fogli_xlsx(percorso: Path) -> list:
    try:
        import openpyxl
    except ImportError:
        raise sw.StartWebError("Manca il pacchetto openpyxl (file .xlsx): rilancia ./install.sh")
    libro = openpyxl.load_workbook(str(percorso), data_only=True, read_only=True)
    fogli = []
    for sh in libro.worksheets:
        righe = []
        for riga in sh.iter_rows(values_only=True):
            righe.append([v.date() if isinstance(v, dt.datetime) else ("" if v is None else v)
                          for v in riga])
        fogli.append((sh.title, righe))
    return fogli


def leggi_fogli(percorso: Path) -> list:
    est = percorso.suffix.lower()
    if est in (".csv", ".txt"):
        return _fogli_csv(percorso)
    if est == ".xls":
        return _fogli_xls(percorso)
    if est in (".xlsx", ".xlsm"):
        return _fogli_xlsx(percorso)
    raise sw.StartWebError(f"Formato non supportato: {percorso.suffix} (usa .csv, .xls o .xlsx)")


def _testo(v) -> str:
    s = unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def _numero(v) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _mese_intestazione(riga) -> Optional[tuple]:
    """Riconosce «Aug-26», «set-26», «settembre 2026», una data, in una riga quasi vuota."""
    piene = [v for v in riga if str(v).strip()]
    if not piene or len(piene) > 3:
        return None
    v = piene[0]
    if isinstance(v, dt.date):
        return v.year, v.month
    s = _testo(v)
    m = re.fullmatch(r"([a-z]{3})[a-z]*[\s\-/.]+(\d{2}|\d{4})", s)
    if m and m.group(1) in MESI:
        anno = int(m.group(2))
        return (anno + 2000 if anno < 100 else anno), MESI[m.group(1)]
    return None


# --------------------------------------------------------------------------
# Importatori
# --------------------------------------------------------------------------

def importa_griglia_persona(fogli: list, persona: str) -> tuple:
    """Griglia mensile: intestazione del mese, riga «Nominativo, 1..31, Totale»,
    una riga per persona. Restituisce ([(data, minuti)], avvisi)."""
    chiave = _testo(persona)
    ore, avvisi, trovata = [], [], False
    for _, righe in fogli:
        mese = None
        colonne = {}
        col_totale = None
        for riga in righe:
            m = _mese_intestazione(riga)
            if m:
                mese, colonne, col_totale = m, {}, None
                continue
            if not riga:
                continue
            prima = _testo(riga[0])
            if prima.startswith("nominativo") and mese:
                colonne = {}
                for c, v in enumerate(riga[1:], start=1):
                    n = _numero(v)
                    if n is not None and n.is_integer() and 1 <= n <= 31:
                        colonne[c] = int(n)
                    elif _testo(v).startswith("totale"):
                        col_totale = c
                continue
            if mese and colonne and chiave and chiave in prima:
                trovata = True
                somma = 0
                for c, giorno in colonne.items():
                    n = _numero(riga[c]) if c < len(riga) else None
                    if n:
                        try:
                            d = dt.date(mese[0], mese[1], giorno)
                        except ValueError:
                            avvisi.append(f"{giorno}/{mese[1]}/{mese[0]}: giorno inesistente, ignorato")
                            continue
                        ore.append((d, int(round(n * 60))))
                        somma += n
                if col_totale is not None and col_totale < len(riga):
                    tot = _numero(riga[col_totale])
                    if tot is not None and abs(tot - somma) > 0.01:
                        avvisi.append(f"{mese[1]:02d}/{mese[0]}: la somma dei giorni ({somma:g}) non "
                                      f"coincide con il totale del foglio ({tot:g})")
    if not trovata:
        raise sw.StartWebError(f"Nessuna riga che contenga «{persona}» in una griglia mensile.")
    return ore, avvisi


def importa_per_work_package(fogli: list) -> tuple:
    """Time recording: in ogni foglio una riga con le date dei giorni e sotto una riga
    per attività (WP) fino a «Total». Restituisce ([(data, minuti, attivita)], avvisi)."""
    ore, avvisi = [], []
    for nome, righe in fogli:
        r_date = None
        for i, riga in enumerate(righe):
            date = {c: v for c, v in enumerate(riga) if isinstance(v, dt.date)}
            if len(date) >= 20:
                r_date = i
                break
        if r_date is None:
            continue
        colonne = {c: v for c, v in enumerate(righe[r_date]) if isinstance(v, dt.date)}
        for riga in righe[r_date + 1:]:
            if riga and _testo(riga[0]).startswith("total"):
                break
            etichette = [str(v).strip() for c, v in enumerate(riga[:min(colonne)]) if str(v).strip()]
            attivita = etichette[-1] if etichette else ""
            for c, d in colonne.items():
                if c >= len(riga):
                    continue
                n = _numero(riga[c])
                if n:
                    ore.append((d, int(round(n * 60)), attivita))
                elif str(riga[c]).strip() and n is None:
                    avvisi.append(f"foglio {nome}, {d:%d/%m/%Y}: valore «{riga[c]}» ignorato")
    if not ore and not avvisi:
        raise sw.StartWebError("Nessun foglio con una riga di date e ore per attività.")
    return ore, avvisi


def riconosci_formato(fogli: list) -> str:
    for _, righe in fogli:
        for riga in righe:
            if riga and _testo(riga[0]).startswith("nominativo"):
                return "griglia"
            if sum(1 for v in riga if isinstance(v, dt.date)) >= 20:
                return "work_package"
    raise sw.StartWebError("Formato del timesheet non riconosciuto (né griglia per persona, "
                           "né time recording per work package).")


def importa(percorso: Path, progetto: str, tipo: str, persona: Optional[str], registro: list) -> tuple:
    """Importa un timesheet nel registro. Le voci dello stesso progetto nel periodo del
    file vengono sostituite, così importare di nuovo lo stesso file non duplica nulla.
    Restituisce (nuovo_registro, voci_importate, voci_sostituite, avvisi)."""
    fogli = leggi_fogli(percorso)
    formato = riconosci_formato(fogli)
    if formato == "griglia":
        if not persona:
            raise sw.StartWebError("Il file è una griglia con più persone: indica la tua riga con "
                                   "--persona (per esempio il cognome).")
        dati, avvisi = importa_griglia_persona(fogli, persona)
        voci = [Voce(d, progetto, tipo, m, "", percorso.name) for d, m in dati]
    else:
        dati, avvisi = importa_per_work_package(fogli)
        voci = [Voce(d, progetto, tipo, m, att, percorso.name) for d, m, att in dati]
    if not voci:
        return registro, [], [], avvisi + ["Nessuna ora trovata nel file."]
    d1, d2 = min(v.data for v in voci), max(v.data for v in voci)
    sostituite = [v for v in registro if v.progetto == progetto and d1 <= v.data <= d2]
    resto = [v for v in registro if not (v.progetto == progetto and d1 <= v.data <= d2)]
    return resto + voci, voci, sostituite, avvisi


# --------------------------------------------------------------------------
# Riepilogo
# --------------------------------------------------------------------------

def riepilogo(voci: list) -> str:
    if not voci:
        return "Registro vuoto."
    per = {}
    for v in voci:
        k = (v.tipo, v.progetto + (" (proposta)" if v.proposta else ""), v.data.year, v.data.month)
        per[k] = per.get(k, 0) + v.minuti
    righe = [f"{'tipo':<8} {'progetto':<20} {'mese':<15} {'ore':>8}"]
    tot = {}
    for (tipo, prog, a, m), minuti in sorted(per.items()):
        righe.append(f"{tipo:<8} {prog:<20} {sw.NOMI_MESI[m - 1] + ' ' + str(a):<15} {sw.hm(minuti):>8}")
        tot[(tipo, prog)] = tot.get((tipo, prog), 0) + minuti
    righe.append("")
    for (tipo, prog), minuti in sorted(tot.items()):
        righe.append(f"{tipo:<8} {prog:<20} {'totale':<15} {sw.hm(minuti):>8}")
    if any(v.proposta for v in voci):
        righe += ["", "Le voci «(proposta)» vanno confermate con: ./run.sh registra conferma --progetto NOME"]
    return "\n".join(righe)


def seleziona_proposte(voci: list, progetto: str, dal: dt.date, al: dt.date) -> list:
    return [v for v in voci if v.proposta and v.progetto == progetto and dal <= v.data <= al]


def main(argv=None) -> int:
    rdf = argparse.RawDescriptionHelpFormatter
    ap = argparse.ArgumentParser(
        prog="run.sh registra", formatter_class=rdf,
        description=f"Registro delle ore dichiarate su progetti SSSA e attività private:\n"
                    f"  {FILE_REGISTRO}\n"
                    "Lavora solo sul registro, non si collega al portale.\n"
                    "Le ore proposte da «rendiconta --proponi» restano in stato «proposta»\n"
                    "finché non le confermi o le annulli.",
        epilog="esempi:\n"
               "  ./run.sh registra importa timesheet.xls --progetto P --tipo privata\n"
               "  ./run.sh registra mostra --dal 2026-01-01\n"
               "  ./run.sh registra conferma --progetto P\n"
               "  ./run.sh registra annulla --progetto P --dal 2026-12-01\n\n"
               "Aiuto di un'azione: ./run.sh registra AZIONE --help")
    sub = ap.add_subparsers(dest="azione", required=True, metavar="AZIONE", title="azioni")
    pi = sub.add_parser("importa", help="importa un timesheet già consegnato (csv, xls, xlsx)",
                        formatter_class=rdf,
                        description="Legge un timesheet già consegnato e ne aggiunge le ore al registro.\n"
                                    "Le ore dello stesso progetto nel periodo del file vengono sostituite.\n"
                                    "Formati: griglia giorni x persone (serve --persona se ci sono più righe)\n"
                                    "o time recording per work package.",
                        epilog="esempi:\n"
                               "  ./run.sh registra importa prospetto.csv --progetto P --tipo sssa --persona Rossi\n"
                               "  ./run.sh registra importa time_sheet.xls --progetto P --tipo privata --prova")
    pi.add_argument("file", type=Path, help="timesheet .csv, .xls o .xlsx")
    pi.add_argument("--progetto", required=True, help="nome del progetto o incarico, es. CONTO-TERZI")
    pi.add_argument("--tipo", required=True, choices=TIPI,
                    help="sssa = progetto della Scuola; privata = incarico esterno")
    pi.add_argument("--persona", help="testo per trovare la tua riga nelle griglie con più persone")
    pi.add_argument("--registro", type=Path, help=f"file del registro (predefinito: {FILE_REGISTRO})")
    pi.add_argument("--prova", action="store_true", help="mostra cosa importerebbe senza scrivere")
    pm = sub.add_parser("mostra", help="totali per progetto e mese, con le proposte a parte",
                        description="Stampa le ore del registro per tipo, progetto e mese, e il totale\n"
                                    "di ogni progetto nel periodo. Le ore proposte compaiono come\n"
                                    "«PROGETTO (proposta)».", formatter_class=rdf)
    pm.add_argument("--dal", help="AAAA-MM-GG")
    pm.add_argument("--al", help="AAAA-MM-GG")
    pm.add_argument("--registro", type=Path, help=f"file del registro (predefinito: {FILE_REGISTRO})")
    for nome, aiuto, descr in (
            ("conferma", "rende definitive le ore proposte di un progetto",
             "Le ore proposte del progetto (tutte, o solo nel periodo --dal/--al) diventano\n"
             "ore dichiarate. Correggi prima a mano le righe «proposta» se serve."),
            ("annulla", "elimina le ore proposte di un progetto",
             "Toglie dal registro le ore proposte del progetto (tutte, o solo nel periodo\n"
             "--dal/--al). Le ore già confermate non vengono toccate.")):
        pc = sub.add_parser(nome, help=aiuto, description=descr, formatter_class=rdf)
        pc.add_argument("--progetto", required=True, help="progetto delle proposte")
        pc.add_argument("--dal", help="AAAA-MM-GG (predefinito: tutte le date)")
        pc.add_argument("--al", help="AAAA-MM-GG (predefinito: tutte le date)")
        pc.add_argument("--registro", type=Path, help=f"file del registro (predefinito: {FILE_REGISTRO})")
    args = ap.parse_args(argv)

    try:
        registro = leggi_registro(args.registro)
        if args.azione == "mostra":
            dal = dt.date.fromisoformat(args.dal) if args.dal else dt.date.min
            al = dt.date.fromisoformat(args.al) if args.al else dt.date.max
            print(riepilogo([v for v in registro if dal <= v.data <= al]))
            return 0
        if args.azione in ("conferma", "annulla"):
            dal = dt.date.fromisoformat(args.dal) if args.dal else dt.date.min
            al = dt.date.fromisoformat(args.al) if args.al else dt.date.max
            scelte = seleziona_proposte(registro, args.progetto.strip(), dal, al)
            if not scelte:
                print(f"Nessuna proposta di {args.progetto} nel registro"
                      + (" per il periodo indicato." if args.dal or args.al else "."))
                return 0
            totale = sw.hm(sum(v.minuti for v in scelte))
            if args.azione == "conferma":
                for v in scelte:
                    v.stato = ""
                scrivi_registro(registro, args.registro)
                print(f"Confermate {len(scelte)} voci di {args.progetto} ({totale} ore): ora sono ore dichiarate.")
            else:
                scelte_id = {id(v) for v in scelte}
                scrivi_registro([v for v in registro if id(v) not in scelte_id], args.registro)
                print(f"Eliminate {len(scelte)} voci proposte di {args.progetto} ({totale} ore).")
            return 0
        if not args.file.exists():
            raise sw.StartWebError(f"File non trovato: {args.file}")
        nuovo, voci, sostituite, avvisi = importa(args.file, args.progetto.strip(), args.tipo,
                                                  args.persona, registro)
    except sw.StartWebError as ex:
        print(f"ERRORE: {ex}", file=sys.stderr)
        return 2
    except ValueError as ex:
        print(f"ERRORE: valore non valido ({ex})", file=sys.stderr)
        return 2

    if voci:
        d1, d2 = min(v.data for v in voci), max(v.data for v in voci)
        print(f"{args.file.name}: {len(voci)} voci, {sw.hm(sum(v.minuti for v in voci))} ore "
              f"dal {d1:%d/%m/%Y} al {d2:%d/%m/%Y} → {args.progetto} ({args.tipo})")
        if sostituite:
            print(f"Sostituite {len(sostituite)} voci già presenti di {args.progetto} nello stesso periodo.")
        print("\n" + riepilogo(voci))
    for a in avvisi:
        print(f"ATTENZIONE: {a}")
    if args.prova:
        print("\n(--prova: registro non modificato)")
    elif voci:
        scrivi_registro(nuovo, args.registro)
        print(f"\nRegistro aggiornato: {Path(args.registro or FILE_REGISTRO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
