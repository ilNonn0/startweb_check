"""Test della proposta di rendicontazione (rendiconta --proponi) e di registra conferma/annulla."""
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
D = dt.date
OGGI = D(2026, 12, 14)


@pytest.fixture
def prof():
    return rc.carica_profilo(ROOT / "profilo.esempio.yaml")


def novembre(prof, voci=()):
    cart = {(2026, 11): json.loads((FIX / "nov" / "cartellino.json").read_text(encoding="utf-8"), strict=False)}
    giorni = rc.calcola_periodo(cart, prof, D(2026, 11, 1), D(2026, 11, 30), OGGI)
    rc.applica_registro(giorni, list(voci), prof)
    return giorni


# ---- distribuzione ----------------------------------------------------------------

def test_distribuisci_uniforme_e_riempi():
    assert rc.distribuisci([4, 4, 4, 4], 8, "uniforme") == [2, 2, 2, 2]
    assert rc.distribuisci([1, 4, 4, 4], 8, "uniforme") == [1, 2, 3, 2]
    assert rc.distribuisci([4, 4, 4, 4], 8, "riempi") == [4, 4, 0, 0]
    # i blocchi «in più» sono sparsi nel periodo, non tutti all'inizio
    assert rc.distribuisci([5] * 10, 13, "uniforme") == [1, 2, 1, 1, 1, 2, 1, 1, 2, 1]
    # capacità insufficiente: si assegna tutto quello che c'è
    assert rc.distribuisci([1, 2, 0], 10, "uniforme") == [1, 2, 0]
    assert rc.distribuisci([1, 2, 0], 10, "riempi") == [1, 2, 0]


def test_distribuisci_rispetta_le_capacita():
    import random
    rnd = random.Random(1)
    for _ in range(200):
        cap = [rnd.randint(0, 6) for _ in range(rnd.randint(1, 25))]
        u = rnd.randint(0, 80)
        for strategia in ("uniforme", "riempi"):
            a = rc.distribuisci(cap, u, strategia)
            assert all(0 <= x <= c for x, c in zip(a, cap))
            assert sum(a) == min(u, sum(cap))


# ---- proposta sul cartellino --------------------------------------------------------------

def test_proposta_uniforme_sssa(prof):
    giorni = novembre(prof)
    p = rc.proponi(giorni, prof, "CT", "sssa", 20 * 60, 60, 4 * 60, "uniforme", oggi=OGGI)
    assert p.proposte == 20 * 60 and len(p.voci) == 20           # 20 giorni lavorati, 1 ora ciascuno
    assert all(v.proposta and v.minuti == 60 and v.data.weekday() < 5 for v in p.voci)
    assert not any(v.data == D(2026, 11, 20) for v in p.voci)    # sciopero: nessuna ora


def test_proposta_tiene_conto_del_registro(prof):
    gia = [reg.Voce(D(2026, 11, 4), "ALTRO", "sssa", 6 * 60)]     # 4/11: 6:53 lavorate, 6:00 già dichiarate
    giorni = novembre(prof, gia)
    p = rc.proponi(giorni, prof, "CT", "sssa", 200 * 60, 60, None, "riempi", oggi=OGGI)
    per_data = {v.data: v.minuti for v in p.voci}
    assert D(2026, 11, 4) not in per_data            # restano 0:53, meno di un blocco da 1 ora
    assert per_data[D(2026, 11, 3)] == 7 * 60                    # 7:54 lavorate -> 7 blocchi da 1 ora
    assert p.proposte < p.richieste and p.disponibili == p.proposte
    # con blocchi da mezz'ora il 4/11 offre 0:30
    p = rc.proponi(novembre(prof, gia), prof, "CT", "sssa", 200 * 60, 30, None, "riempi", oggi=OGGI)
    assert {v.data: v.minuti for v in p.voci}[D(2026, 11, 4)] == 30


def test_max_giorno_comprende_le_ore_gia_dichiarate(prof):
    gia = [reg.Voce(D(2026, 11, 16), "CT", "sssa", 180), reg.Voce(D(2026, 11, 17), "ALTRO", "sssa", 180)]
    p = rc.proponi(novembre(prof, gia), prof, "CT", "sssa", 100 * 60, 60, 3 * 60, "riempi", oggi=OGGI)
    per_data = {v.data: v.minuti for v in p.voci}
    assert D(2026, 11, 16) not in per_data          # CT ha già 3 ore: massimo raggiunto
    assert per_data[D(2026, 11, 17)] == 180         # l'altro progetto non conta nel massimo di CT


def test_proposta_solo_ordinarie_e_filtri(prof):
    giorni = novembre(prof)
    tutte = rc.proponi(giorni, prof, "CT", "sssa", 500 * 60, 1, None, "riempi", oggi=OGGI)
    ordinarie = rc.proponi(giorni, prof, "CT", "sssa", 500 * 60, 1, None, "riempi", solo_ordinarie=True, oggi=OGGI)
    assert tutte.proposte - ordinarie.proposte == 3 * 60 + 4      # le eccedenze di novembre (3:04)
    filtro = rc.filtro_giorni("lun,mercoledì")
    p = rc.proponi(giorni, prof, "CT", "sssa", 40 * 60, 60, 4 * 60, "uniforme", filtro, oggi=OGGI)
    assert {v.data.weekday() for v in p.voci} <= {0, 2}
    with pytest.raises(sw.StartWebError):
        rc.filtro_giorni("lunedi,feste")


def test_proposta_privata(prof):
    giorni = novembre(prof)
    # nei giorni liberi: 13 ore di tetto, max 6 al giorno
    p = rc.proponi(giorni, prof, "UE", "privata", 30 * 60, 60, 6 * 60, "uniforme",
                   rc.filtro_giorni("liberi", "privata"), oggi=OGGI)
    assert p.proposte == 30 * 60 and all(v.data.weekday() >= 5 for v in p.voci)
    # nei giorni lavorati non si supera il tetto prudenziale (13 ore con la Scuola)
    p = rc.proponi(giorni, prof, "UE", "privata", 999 * 60, 60, None, "riempi",
                   rc.filtro_giorni("lavorativi", "privata"), oggi=OGGI)
    g = {x.data: x for x in giorni}
    assert all(g[v.data].lavorate + v.minuti <= 13 * 60 for v in p.voci)
    # senza tetto serve --max-giorno
    prof.limite_privato = None
    with pytest.raises(sw.StartWebError, match="max-giorno"):
        rc.proponi(giorni, prof, "UE", "privata", 60, 60, None, "uniforme", oggi=OGGI)


def test_lavorativi_dipende_dal_tipo(prof):
    giorni = {g.data: g for g in novembre(prof)}
    sciopero = giorni[D(2026, 11, 20)]                    # venerdì senza lavoro per la Scuola
    assert not rc.filtro_giorni("lavorativi", "sssa")(sciopero)
    assert rc.filtro_giorni("liberi", "sssa")(sciopero)
    assert rc.filtro_giorni("lavorativi", "privata")(sciopero)   # per le attività private conta il calendario
    assert not rc.filtro_giorni("liberi", "privata")(sciopero)
    assert not rc.filtro_giorni("lavorativi", "privata")(giorni[D(2026, 11, 21)])


def test_giorni_feriali():
    assert rc.pasqua(2026) == D(2026, 4, 5) and rc.pasqua(2027) == D(2027, 3, 28)
    assert not rc.feriale(D(2026, 4, 6))                  # lunedì dell'Angelo
    assert not rc.feriale(D(2026, 12, 8)) and not rc.feriale(D(2026, 6, 2))
    assert not rc.feriale(D(2026, 12, 26)) and not rc.feriale(D(2026, 12, 27))
    assert rc.feriale(D(2026, 6, 17))                     # un patrono: festa locale, resta feriale
    assert rc.feriale(D(2026, 12, 28))


def test_proposta_compatibile_con_i_controlli(prof):
    giorni = novembre(prof)
    p = rc.proponi(giorni, prof, "CT", "sssa", 999 * 60, 30, None, "riempi", oggi=OGGI)
    giorni = novembre(prof, p.voci)
    assert not rc.problemi(giorni)                    # la proposta non crea mai errori
    assert rc.riepiloga(giorni)["prop_sssa"] == p.proposte


# ---- registro: stato, conferma, annulla ------------------------------------------------

def test_stato_nel_registro(tmp_path):
    f = tmp_path / "registro.csv"
    voci = [reg.Voce(D(2026, 11, 3), "CT", "sssa", 60), reg.Voce(D(2026, 11, 4), "CT", "sssa", 120, stato="proposta")]
    reg.scrivi_registro(voci, f)
    letti = reg.leggi_registro(f)
    assert [v.proposta for v in letti] == [False, True]
    # registri senza la colonna stato (versione precedente) restano validi
    f.write_text("data;progetto;tipo;ore;attivita;fonte;nota\n2026-11-03;CT;sssa;1;;;\n", encoding="utf-8")
    assert not reg.leggi_registro(f)[0].proposta
    f.write_text("data;progetto;tipo;ore;stato\n2026-11-03;CT;sssa;1;boh\n", encoding="utf-8")
    with pytest.raises(sw.StartWebError, match="stato"):
        reg.leggi_registro(f)


def test_registro_salvato_da_excel(tmp_path):
    f = tmp_path / "registro.csv"
    f.write_bytes("# commento;;;;;;;\r\ndata;progetto;tipo;ore;attivita;fonte;nota;stato\r\n"
                  "19/06/2026;UE;privata;04:00;WP7;;;\r\n;;;;;;;\r\n"
                  "9/10/26;CT;sssa;2:30:00;;;nota è;proposta\r\n".encode("cp1252"))
    v = reg.leggi_registro(f)
    assert [(x.data, x.minuti, x.proposta) for x in v] == [(D(2026, 6, 19), 240, False), (D(2026, 10, 9), 150, True)]
    assert v[1].nota == "nota è"


# ---- comandi da terminale ---------------------------------------------------------------

def esegui(tmp_path, *args):
    env = dict(os.environ, STARTWEB_DIR=str(tmp_path))
    return subprocess.run([sys.executable, str(ROOT / "startweb_check.py"), *args],
                          env=env, capture_output=True, text=True, timeout=60)


def test_flusso_completo(tmp_path):
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / "cartellino_2026-11.json").write_text(
        (FIX / "nov" / "cartellino.json").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "profilo.yaml").write_text((ROOT / "profilo.esempio.yaml").read_text(encoding="utf-8"),
                                           encoding="utf-8")
    base = ["rendiconta", "--mese", "2026-11", "--oggi", "2026-12-14", "--offline", "--no-apri"]

    p = esegui(tmp_path, *base, "--proponi", "CT", "--tipo", "sssa", "--ore", "20", "--prova")
    assert p.returncode == 0 and "proposte 20:00 su 20 giorni" in p.stdout and "--prova" in p.stdout
    assert not (tmp_path / "registro.csv").exists()

    p = esegui(tmp_path, *base, "--proponi", "CT", "--tipo", "sssa", "--ore", "20", "--max-giorno", "4")
    assert p.returncode == 0 and "+ 20:00 proposte" in p.stdout
    html = (tmp_path / "rendiconta_2026-11-01_2026-11-30.html").read_text(encoding="utf-8")
    assert "CT (proposta)" in html and "registra conferma" in html

    # una seconda proposta sostituisce la prima
    p = esegui(tmp_path, *base, "--proponi", "CT", "--tipo", "sssa", "--ore", "12", "--strategia", "riempi",
               "--max-giorno", "4")
    assert "Sostituite 20 voci" in p.stdout
    voci = reg.leggi_registro(tmp_path / "registro.csv")
    assert sum(v.minuti for v in voci) == 12 * 60 and len(voci) == 3

    # modifica manuale di una riga proposta, poi conferma
    testo = (tmp_path / "registro.csv").read_text(encoding="utf-8").replace("2026-11-02;CT;sssa;4:00",
                                                                           "2026-11-02;CT;sssa;2:00")
    (tmp_path / "registro.csv").write_text(testo, encoding="utf-8")
    p = esegui(tmp_path, "registra", "conferma", "--progetto", "CT")
    assert p.returncode == 0 and "Confermate 3 voci di CT (10:00 ore)" in p.stdout
    assert not any(v.proposta for v in reg.leggi_registro(tmp_path / "registro.csv"))

    # nuova proposta e annullamento
    esegui(tmp_path, *base, "--proponi", "CT", "--tipo", "sssa", "--ore", "5")
    p = esegui(tmp_path, "registra", "annulla", "--progetto", "CT")
    assert "Eliminate" in p.stdout
    voci = reg.leggi_registro(tmp_path / "registro.csv")
    assert len(voci) == 3 and sum(v.minuti for v in voci) == 10 * 60

    # errori di utilizzo
    p = esegui(tmp_path, *base, "--proponi", "CT")
    assert p.returncode == 2 and "--tipo" in p.stderr
    p = esegui(tmp_path, *base, "--proponi", "CT", "--tipo", "sssa", "--ore", "5", "--senza-registro")
    assert p.returncode == 2
