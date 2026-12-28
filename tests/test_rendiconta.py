"""Test del comando rendiconta su dati di esempio (novembre e dicembre 2026)."""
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
import rendiconta as rc  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
OGGI = dt.date(2026, 12, 14)


def profilo(tmp_path, testo):
    f = tmp_path / "profilo.yaml"
    f.write_text(testo, encoding="utf-8")
    return rc.carica_profilo(f)


@pytest.fixture
def prof3(tmp_path):
    return profilo(tmp_path, (ROOT / "profilo.esempio.yaml").read_text(encoding="utf-8"))


def cartellino(nome):
    return json.loads((FIX / nome / "cartellino.json").read_text(encoding="utf-8"), strict=False)


def periodo(prof, dal=dt.date(2026, 11, 1), al=dt.date(2026, 12, 31)):
    cart = {(2026, 11): cartellino("nov"), (2026, 12): cartellino("dic_oggi")}
    return rc.calcola_periodo(cart, prof, dal, al, OGGI)


def giorno(giorni, mese, g):
    return next(x for x in giorni if x.data == dt.date(2026, mese, g))


# ---- profilo -----------------------------------------------------------------

def test_profilo_esempio_ipotesi_3(prof3):
    assert prof3.ipotesi == 3 and not prof3.avvisi
    assert prof3.settimana[4][0] == 300 and all(prof3.settimana[i][0] == 465 for i in range(4))
    assert prof3.ingresso_agile == 540 and prof3.limite_privato == 780


def test_profilo_altre_ipotesi(tmp_path):
    p1 = profilo(tmp_path, "orario: {ipotesi: 1, giorni_rientro: [martedì, giovedi]}")
    assert [p1.settimana[i][0] for i in range(5)] == [360, 540, 360, 540, 360]
    p2 = profilo(tmp_path, "orario: {ipotesi: 2, giorni_rientro: [lun, mer, gio]}")
    assert [p2.settimana[i][0] for i in range(5)] == [480, 360, 480, 480, 360]
    p4 = profilo(tmp_path, "orario: {ipotesi: 4, giorno_lungo: mercoledi}")
    assert [p4.settimana[i][0] for i in range(5)] == [420, 420, 480, 420, 420]
    p3 = profilo(tmp_path, "orario: {ipotesi: 3, giorno_corto: lunedi}")
    assert p3.settimana[0][0] == 300 and p3.settimana[4][0] == 465


@pytest.mark.parametrize("testo, messaggio", [
    ("orario: {ipotesi: 5}", "1, 2, 3 o 4"),
    ("orario: {ipotesi: 1}", "giorni_rientro"),
    ("orario: {ipotesi: 1, giorni_rientro: [lunedi]}", "2 giorni diversi"),
    ("orario: {ipotesi: 4, giorno_lungo: sabato}", "non valido"),
    ("orario: {ipotesi: 3}\nlavoro_agile: {ingresso: 'nove'}", "HH:MM"),
])
def test_profilo_errori(tmp_path, testo, messaggio):
    with pytest.raises(sw.StartWebError, match=messaggio):
        profilo(tmp_path, testo)


def test_profilo_avvisi_e_formati(tmp_path):
    p = profilo(tmp_path, "orario: {ipotesi: 3}\nlavoro_agile: {ingresso: '07:30'}")
    assert any("flessibilità" in a for a in p.avvisi)
    assert any("fuori dalla fascia" in a for a in p.avvisi)       # 7:30 + 7:45 + 0:30 = 15:45
    # YAML legge 9:00 senza virgolette come 540; 13 vale 13 ore
    p = profilo(tmp_path, "orario: {ipotesi: 3}\nlavoro_agile: {ingresso: 9:00}\n"
                          "attivita_private: {limite_giornaliero: 13}")
    assert p.ingresso_agile == 540 and p.limite_privato == 780
    p = profilo(tmp_path, "orario: {ipotesi: 3}\nattivita_private: {limite_giornaliero: null}")
    assert p.limite_privato is None


def test_profilo_mancante(tmp_path):
    with pytest.raises(sw.StartWebError, match="profilo.esempio.yaml"):
        rc.carica_profilo(tmp_path / "non_esiste.yaml")


# ---- calcolo per giorno ----------------------------------------------------------

def test_totali_novembre_dicembre(prof3):
    giorni = periodo(prof3)
    nov = rc.riepiloga([g for g in giorni if g.data.month == 11])
    dic = rc.riepiloga([g for g in giorni if g.data.month == 12])
    # novembre: 154:30 svolte dal portale meno sciopero (5:00) e permesso (1:00)
    assert (nov["lavorate"], nov["eccedenti"]) == (148 * 60 + 30, 184)
    assert (dic["lavorate"], dic["eccedenti"], dic["da_elaborare"]) == (58 * 60 + 14, 612, 18)
    assert (nov["sede"], nov["agile"], nov["missione"]) == (11, 9, 0)


def test_giornate_tipiche(prof3):
    g = periodo(prof3)
    sede = giorno(g, 12, 1)
    assert (sede.tipo, sede.inizio, sede.fine, sede.lavorate, sede.eccedenti) == ("sede", 564, 1128, 519, 54)
    assert sede.private == 780 - 519
    agile = giorno(g, 12, 3)
    assert (agile.tipo, agile.inizio, agile.fine, agile.stimato) == ("lavoro agile", 540, 1035, "lavoro agile")
    venerdi = giorno(g, 11, 6)
    assert (venerdi.lavorate, venerdi.ordinarie, venerdi.eccedenti) == (333, 300, 33)
    missione = giorno(g, 12, 4)
    assert (missione.tipo, missione.inizio, missione.fine, missione.lavorate) == ("missione", 390, 1185, 765)
    assert missione.private == 15
    permesso = giorno(g, 11, 4)
    assert permesso.lavorate == 413 and any("perm" in x for x in permesso.assenze)
    sciopero = giorno(g, 11, 20)
    assert sciopero.lavorate == 0 and sciopero.tipo.startswith("sciopero") and sciopero.private == 780
    festivo = giorno(g, 12, 8)
    assert festivo.tipo == "festivo/riposo" and festivo.fasce_private == "tutta la giornata"
    corr = giorno(g, 12, 7)
    assert any("correzione" in n for n in corr.note) and any("233" in n for n in corr.note)
    assert not giorno(g, 12, 20).elaborato


def test_lavoro_agile_con_altra_ipotesi(tmp_path):
    p1 = profilo(tmp_path, "orario: {ipotesi: 1, giorni_rientro: [martedi, giovedi]}\n"
                           "lavoro_agile: {ingresso: '08:30', pausa_minuti: 45}")
    g = giorno(periodo(p1), 12, 3)              # giovedì in lavoro agile, 7:45 dal portale
    assert (g.inizio, g.fine) == (510, 510 + 465 + 45)
    assert any("diverso dall'ipotesi 1" in n for n in g.note)


def test_senza_tetto_private(tmp_path):
    p = profilo(tmp_path, "orario: {ipotesi: 3}\nattivita_private: {limite_giornaliero: null}")
    giorni = periodo(p)
    assert all(g.private is None for g in giorni)
    assert rc.riepiloga(giorni)["private"] is None


def test_private_divise_tra_lavorati_e_liberi(prof3):
    r = rc.riepiloga([g for g in periodo(prof3) if g.data.month == 11])
    assert r["private_lavorativi"] + r["private_liberi"] == r["private"]
    assert r["liberi"] == 10 and r["private_liberi"] == 10 * 780


# ---- cache dei mesi ---------------------------------------------------------------

def test_mese_chiuso():
    assert rc.mese_chiuso(cartellino("nov"), 2026, 11, OGGI)
    assert not rc.mese_chiuso(cartellino("dic_oggi"), 2026, 12, OGGI)
    assert not rc.mese_chiuso(cartellino("nov"), 2026, 11, dt.date(2026, 11, 30))


def test_mesi_periodo():
    assert rc.mesi_periodo(dt.date(2026, 11, 15), dt.date(2027, 2, 1)) == \
        [(2026, 11), (2026, 12), (2027, 1), (2027, 2)]


# ---- comando da terminale ------------------------------------------------------------

def esegui(tmp_path, *args):
    env = dict(os.environ, STARTWEB_DIR=str(tmp_path))
    return subprocess.run([sys.executable, str(ROOT / "startweb_check.py"), "rendiconta", *args],
                          env=env, capture_output=True, text=True, timeout=60)


def test_comando_offline(tmp_path):
    (tmp_path / "cache").mkdir()
    for mese, nome in ((11, "nov"), (12, "dic_oggi")):
        (tmp_path / "cache" / f"cartellino_2026-{mese}.json").write_text(
            (FIX / nome / "cartellino.json").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "profilo.yaml").write_text((ROOT / "profilo.esempio.yaml").read_text(encoding="utf-8"),
                                           encoding="utf-8")
    p = esegui(tmp_path, "--dal", "2026-11-01", "--al", "2026-12-31", "--oggi", "2026-12-14",
               "--offline", "--no-apri")
    assert p.returncode == 0, p.stderr
    assert "SSSA  148:30" in p.stdout and "Totale: SSSA 206:44" in p.stdout
    righe = (tmp_path / "rendiconta_2026-11-01_2026-12-31.csv").read_text(encoding="utf-8-sig").splitlines()
    assert len(righe) == 62 and righe[0].startswith("data;giorno;tipo;inizio_sssa")
    assert (tmp_path / "rendiconta_2026-11-01_2026-12-31.html").exists()
    # un mese solo, con --mese
    p = esegui(tmp_path, "--mese", "2026-11", "--oggi", "2026-12-14", "--offline", "--no-apri")
    assert p.returncode == 0 and "novembre 2026" in p.stdout


def test_comando_errori(tmp_path):
    p = esegui(tmp_path, "--oggi", "2026-12-14")
    assert p.returncode == 2 and "Indica il periodo" in p.stderr
    p = esegui(tmp_path, "--dal", "2026-12-10", "--al", "2026-12-01")
    assert p.returncode == 2 and "precedente" in p.stderr
    p = esegui(tmp_path, "--mese", "2026-11", "--offline")
    assert p.returncode == 2 and "profilo" in p.stderr.lower()
    (tmp_path / "profilo.yaml").write_text("orario: {ipotesi: 3}", encoding="utf-8")
    p = esegui(tmp_path, "--mese", "2026-11", "--offline")
    assert p.returncode == 2 and "nessun dato salvato" in p.stderr


def test_controllo_mensile_invariato(tmp_path):
    """Il comando di sempre (anche scritto «controlla») continua a funzionare."""
    env = dict(os.environ, STARTWEB_DIR=str(tmp_path))
    base = [sys.executable, str(ROOT / "startweb_check.py")]
    opz = ["--da-cartella", str(FIX / "dic_oggi"), "--mese", "2026-12", "--oggi", "2026-12-14", "--no-apri"]
    a = subprocess.run(base + opz, env=env, capture_output=True, text=True)
    b = subprocess.run(base + ["controlla"] + opz, env=env, capture_output=True, text=True)
    assert a.returncode == b.returncode == 1 and "Teoriche 56:30" in a.stdout
    assert a.stdout.split("Report:")[0] == b.stdout.split("Report:")[0]


def test_missione_a_giornata():
    """Missione a giornata senza orari: giorno di missione con orario stimato dal profilo."""
    import startweb_check as s
    prof = rc.carica_profilo(ROOT / "profilo.esempio.yaml")
    g = s.Giorno(dt.date(2026, 10, 9), "ELAB P1", 300, 300, [], [], [(" 081 MISSIONE A GIORNATA", 300, "OO")],
                 [{"descr": " 081 MISSIONE A GIORNATA", "inizio": -1, "fine": -1, "fonte": "cartellino"}], [])
    r = rc.calcola_giorno(g, prof, dt.date(2026, 12, 28))
    assert r.tipo == "missione" and r.lavorate == 300
    assert r.stimato == "missione a giornata" and (r.inizio, r.fine) == (9 * 60, 14 * 60)
    assert "orario stimato dal profilo (missione a giornata)" in r.note
    assert g.descr_attivita() == "missione" and s.buono_giorno(g) is None
