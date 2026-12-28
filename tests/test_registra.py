"""Test del comando registra e del registro delle ore dichiarate: importatori, lettura/scrittura e controlli in rendiconta."""
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import startweb_check as sw  # noqa: E402
import registra as reg  # noqa: E402
import rendiconta as rc  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
TS = FIX / "timesheet"
D = dt.date


# ---- importatori ---------------------------------------------------------------

def test_griglia_per_persona():
    nuovo, voci, sost, avvisi = reg.importa(TS / "griglia_persone.csv", "CONTO-TERZI", "sssa", "rossi", [])
    assert [(v.data, v.minuti) for v in voci] == [
        (D(2026, 10, 1), 180), (D(2026, 10, 2), 180), (D(2026, 10, 6), 120), (D(2026, 10, 30), 180),
        (D(2026, 11, 2), 120), (D(2026, 11, 4), 180), (D(2026, 11, 9), 180)]
    assert not avvisi and not sost and all(v.fonte == "griglia_persone.csv" for v in voci)
    # un'altra persona della stessa griglia
    _, voci, _, _ = reg.importa(TS / "griglia_persone.csv", "CONTO-TERZI", "sssa", "Bianchi", [])
    assert sum(v.minuti for v in voci) == 9 * 60


def test_griglia_errori():
    with pytest.raises(sw.StartWebError, match="--persona"):
        reg.importa(TS / "griglia_persone.csv", "X", "sssa", None, [])
    with pytest.raises(sw.StartWebError, match="Nessuna riga"):
        reg.importa(TS / "griglia_persone.csv", "X", "sssa", "Verdi", [])


@pytest.mark.parametrize("nome", ["time_recording_wp.xls", "time_recording_wp.xlsx"])
def test_time_recording_per_work_package(nome):
    _, voci, _, avvisi = reg.importa(TS / nome, "PROGETTO-UE", "privata", None, [])
    assert sorted((v.data, v.minuti, v.attivita) for v in voci) == [
        (D(2026, 7, 6), 120, "WP7"), (D(2026, 7, 8), 480, "WP7"), (D(2026, 7, 9), 90, "WP2"),
        (D(2026, 8, 10), 480, "WP7"), (D(2026, 8, 31), 60, "WP7")]
    assert not avvisi


def test_reimportazione_sostituisce_senza_duplicare(tmp_path):
    f = tmp_path / "registro.csv"
    altro = reg.Voce(D(2026, 7, 8), "ALTRO", "sssa", 60)
    fuori = reg.Voce(D(2026, 9, 15), "PROGETTO-UE", "privata", 60)    # fuori dal periodo del file
    nuovo, voci, sost, _ = reg.importa(TS / "time_recording_wp.xls", "PROGETTO-UE", "privata", None, [altro, fuori])
    reg.scrivi_registro(nuovo, f)
    nuovo2, voci2, sost2, _ = reg.importa(TS / "time_recording_wp.xls", "PROGETTO-UE", "privata", None,
                                          reg.leggi_registro(f))
    assert len(sost2) == len(voci2) == 5
    assert len(nuovo2) == len(nuovo) == 7          # 5 importate + ALTRO + quella fuori periodo


def test_lettura_scrittura_e_formati_ore(tmp_path):
    f = tmp_path / "registro.csv"
    f.write_text("# commento\ndata;progetto;tipo;ore;attivita;fonte;nota\n"
                 "2026-11-03;A;sssa;4;;;\n2026-11-03;B;privata;2:30;WP1;;sera\n"
                 "2026-11-04;A;SSSA;1,5;;;\n", encoding="utf-8")
    voci = reg.leggi_registro(f)
    assert [(v.progetto, v.tipo, v.minuti) for v in voci] == [("A", "sssa", 240), ("B", "privata", 150),
                                                              ("A", "sssa", 90)]
    reg.scrivi_registro(voci, f)
    # il registro si riscrive ordinato per data, tipo e progetto
    assert [(v.tipo, v.minuti) for v in reg.leggi_registro(f)] == [("privata", 150), ("sssa", 240), ("sssa", 90)]
    f.write_text("data;progetto;tipo;ore\n2026-11-03;A;altro;4\n", encoding="utf-8")
    with pytest.raises(sw.StartWebError, match="riga 2"):
        reg.leggi_registro(f)
    assert reg.leggi_registro(tmp_path / "manca.csv") == []


# ---- controlli in rendiconta ------------------------------------------------------

@pytest.fixture
def novembre(tmp_path):
    prof = rc.carica_profilo(ROOT / "profilo.esempio.yaml")
    cart = {(2026, 11): json.loads((FIX / "nov" / "cartellino.json").read_text(encoding="utf-8"), strict=False),
            (2026, 12): json.loads((FIX / "dic_oggi" / "cartellino.json").read_text(encoding="utf-8"), strict=False)}
    giorni = rc.calcola_periodo(cart, prof, D(2026, 11, 1), D(2026, 12, 31), D(2026, 12, 14))
    return prof, giorni


def g_(giorni, d):
    return next(x for x in giorni if x.data == d)


def test_registro_compatibile(novembre):
    prof, giorni = novembre
    voci = [reg.Voce(D(2026, 11, 3), "A", "sssa", 240), reg.Voce(D(2026, 11, 3), "B", "privata", 180)]
    rc.applica_registro(giorni, voci, prof)
    g = g_(giorni, D(2026, 11, 3))                 # sede, 7:54 lavorate
    assert (g.dich_sssa, g.residue_sssa, g.dich_private) == (240, 474 - 240, 180)
    assert g.residue_private == 780 - 474 - 180 and not g.problemi


def test_registro_errori(novembre):
    prof, giorni = novembre
    voci = [reg.Voce(D(2026, 11, 1), "A", "sssa", 120),       # domenica
            reg.Voce(D(2026, 11, 20), "A", "sssa", 60),       # sciopero
            reg.Voce(D(2026, 11, 4), "A", "sssa", 300),       # 6:53 lavorate
            reg.Voce(D(2026, 11, 4), "B", "sssa", 180),       # totale 8:00 > 6:53
            reg.Voce(D(2026, 11, 3), "P", "privata", 480),    # 7:54 + 8:00 > 13:00
            reg.Voce(D(2026, 11, 22), "P", "privata", 600),   # domenica, 10 ore: va bene
            reg.Voce(D(2026, 12, 18), "A", "sssa", 60)]       # non ancora elaborato
    rc.applica_registro(giorni, voci, prof)
    pr = {(d, liv): t for liv, d, t in rc.problemi(giorni)}
    assert "senza lavoro per la Scuola (festivo/riposo)" in pr[(D(2026, 11, 1), sw.ERRORE)]
    assert "sciopero" in pr[(D(2026, 11, 20), sw.ERRORE)]
    assert "oltre le ore lavorate (8:00 su 6:53)" in pr[(D(2026, 11, 4), sw.ERRORE)]
    assert "15:54, oltre il tetto prudenziale" in pr[(D(2026, 11, 3), sw.ATTENZIONE)]
    assert (D(2026, 12, 18), sw.INFO) in pr
    assert not g_(giorni, D(2026, 11, 22)).problemi
    assert g_(giorni, D(2026, 11, 4)).residue_sssa == 0
    righe = rc.per_progetto(giorni)
    assert ("sssa", "A", 2026, 11, 480) in righe and ("privata", "P", 2026, 11, 1080) in righe


def test_senza_tetto_niente_avvisi_sulle_private(novembre, tmp_path):
    prof, giorni = novembre
    prof.limite_privato = None
    for g in giorni:
        g.private = None
    rc.applica_registro(giorni, [reg.Voce(D(2026, 11, 3), "P", "privata", 600)], prof)
    assert not g_(giorni, D(2026, 11, 3)).problemi


# ---- comandi da terminale ----------------------------------------------------------

def esegui(tmp_path, *args):
    env = dict(os.environ, STARTWEB_DIR=str(tmp_path))
    return subprocess.run([sys.executable, str(ROOT / "startweb_check.py"), *args],
                          env=env, capture_output=True, text=True, timeout=60)


def test_comandi_registra_e_rendiconta(tmp_path):
    p = esegui(tmp_path, "registra", "importa", str(TS / "griglia_persone.csv"), "--progetto", "CONTO-TERZI",
               "--tipo", "sssa", "--persona", "Rossi", "--prova")
    assert p.returncode == 0 and "7 voci, 19:00 ore" in p.stdout and "non modificato" in p.stdout
    assert not (tmp_path / "registro.csv").exists()
    p = esegui(tmp_path, "registra", "importa", str(TS / "griglia_persone.csv"), "--progetto", "CONTO-TERZI",
               "--tipo", "sssa", "--persona", "Rossi")
    assert p.returncode == 0 and (tmp_path / "registro.csv").exists()
    p = esegui(tmp_path, "registra", "importa", str(TS / "time_recording_wp.xlsx"), "--progetto", "PROGETTO-UE",
               "--tipo", "privata")
    assert p.returncode == 0
    p = esegui(tmp_path, "registra", "mostra", "--dal", "2026-11-01")
    assert "CONTO-TERZI" in p.stdout and "8:00" in p.stdout and "PROGETTO-UE" not in p.stdout

    # rendiconta di novembre con il registro: 2/11 agile (2h ok), 4/11 sede 6:53 (3h ok), 9/11 (3h ok)
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "cartellino_2026-11.json").write_text(
        (FIX / "nov" / "cartellino.json").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "profilo.yaml").write_text((ROOT / "profilo.esempio.yaml").read_text(encoding="utf-8"),
                                           encoding="utf-8")
    p = esegui(tmp_path, "rendiconta", "--mese", "2026-11", "--oggi", "2026-12-14", "--offline", "--no-apri")
    assert p.returncode == 0, p.stderr
    assert "Registro: dichiarate 8:00 su progetti SSSA" in p.stdout and "0 errori" in p.stdout
    csv = (tmp_path / "rendiconta_2026-11-01_2026-11-30.csv").read_text(encoding="utf-8-sig").splitlines()
    riga = next(r for r in csv if r.startswith("2026-11-04"))
    assert "CONTO-TERZI (sssa) 3:00" in riga

    # una riga impossibile nel registro: rendiconta esce con 1
    with open(tmp_path / "registro.csv", "a", encoding="utf-8") as f:
        f.write("2026-11-01;CONTO-TERZI;sssa;2;;;domenica\n")
    p = esegui(tmp_path, "rendiconta", "--mese", "2026-11", "--oggi", "2026-12-14", "--offline", "--no-apri")
    assert p.returncode == 1 and "[ERRORE]" in p.stdout
    p = esegui(tmp_path, "rendiconta", "--mese", "2026-11", "--oggi", "2026-12-14", "--offline", "--no-apri",
               "--senza-registro")
    assert p.returncode == 0 and "Registro:" not in p.stdout
