"""Test su dati di esempio nel formato del portale. Esecuzione:  python3 -m pytest tests -q"""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import startweb_check as s  # noqa: E402

FIX = Path(__file__).parent / "fixtures"


def carica(nome):
    return {k: json.loads((FIX / nome / f"{k}.json").read_text(encoding="utf-8"), strict=False)
            for k in s.FILE_RAW}


def analisi(nome="dic_oggi", oggi=dt.date(2026, 12, 14), prec=None, mese=12):
    return s.esegui(carica(nome), 2026, mese, oggi, prec)


def titoli(a, livello=None, giorno=None):
    return [x.titolo for x in a.segnalazioni
            if (livello is None or x.livello == livello) and (giorno is None or x.giorno == giorno)]


def test_totali_come_portale():
    r = analisi().riepilogo
    assert (r["teorico"], r["svolto"], r["saldo"]) == (56 * 60 + 30, 58 * 60 + 14, 104)
    assert r["sede_conteggiate"] == 29 * 60 + 59
    assert r["missione_ecc"] == 465 and r["agile_giorni"] == 2
    assert r["ep_saldo_trim"] == 483


def test_regola_pausa_su_giornate_verificate():
    # (timbrature, minuti svolti secondo il portale): giornate verificate sul cartellino
    casi = [([564, 765, 800, 1128], 519), ([538, 761, 792, 1088], 501), ([568, 806, 838, 1074], 474),
            ([565, 767, 806, 1093], 485), ([567, 846, 873, 1096], 499), ([564, 763, 793, 1098], 487),
            ([561, 769, 801, 1104], 502), ([557, 772, 817, 1024], 422)]
    for t, atteso in casi:
        g = s.Giorno(dt.date(2026, 11, 3), "ELAB P1", 465, atteso, list(zip("EUEU", t)), [], [], [], [])
        assert g.presenza - s.analisi_pausa(g).decurtati == atteso, t


def test_errori_7_dicembre():
    a = analisi()
    d7 = dt.date(2026, 12, 7)
    err = titoli(a, s.ERRORE, d7)
    assert any("233" in x for x in err)
    assert any("RECUPERO ORE ECCEDENTI MISSIONE" in x and "assente" in x for x in err)
    assert any("recuperi richiesti 1:45, scalati 0:00" in x for x in titoli(a, s.ERRORE))
    assert any("in scadenza il 31/12/2026" in x for x in titoli(a, s.ATTENZIONE))


def test_nessun_falso_allarme():
    a = analisi()
    # missione del 4/12: 12:45 richieste = 12:45 conteggiate
    assert not any("Missione: richieste" in x for x in titoli(a))
    # le richieste applicate correttamente non generano errori
    for giorno in (3, 4, 9, 10):
        assert not titoli(a, s.ERRORE, dt.date(2026, 12, giorno)), giorno
    # il 2/12 il difetto di 0:43 è assorbito dal saldo EP positivo
    assert titoli(a, s.INFO, dt.date(2026, 12, 2)) and not titoli(a, s.ATTENZIONE, dt.date(2026, 12, 2))
    # nessuna differenza tra il calcolo della pausa e il portale
    assert not any("diverse dal calcolo" in x for x in titoli(a))


def test_stato_mattina_senza_errori_sul_7():
    a = analisi("dic_mattina")
    assert not titoli(a, s.ERRORE, dt.date(2026, 12, 7))


def test_confronto_esecuzioni():
    mattina = s.istantanea(analisi("dic_mattina").giorni)
    a = analisi(prec=mattina)
    assert [d for d, _ in a.modifiche] == [dt.date(2026, 12, 7)]
    campi = {c for c, _, _ in a.modifiche[0][1]}
    assert {"stato", "voci", "giustificativi", "anomalie"} <= campi


def test_report_generati(tmp_path):
    a = analisi()
    html = s.report_html(a)
    assert "Cartellino dicembre 2026" in html and "233 Giustif." in html
    s.scrivi_csv(a, tmp_path / "x.csv")
    righe = (tmp_path / "x.csv").read_text(encoding="utf-8-sig").splitlines()
    assert len(righe) == 32 and righe[1].startswith("2026-12-01;ELAB GG;in sede")


def test_normalizza_prefissi():
    out = s.normalizza({"meta": ["_iiddip", "_dtdata", "_30descr", "_fsvolto", "_jsl"],
                        "data": [[1, "20261201000000", "X", 1.5, '{"meta":["_1v"],"data":[["E"]]}']]})
    assert out == [{"iddip": 1, "data": dt.datetime(2026, 12, 1), "descr": "X", "svolto": 1.5, "l": [{"v": "E"}]}]


def test_simili():
    assert s.simili("RECUPERO ORE ECCEDENTI MISSIONE", "064 REC.ORE ECC.MISSIONE")
    assert s.simili("MISSIONE A ORE", "080 MISSIONE O TRASFERTA")
    assert s.simili("PRM. MOT.PERS/FAM AD ORE (MINIMO 1H)", "002 PERM. MOT.PERS/FAM H")
    assert not s.simili("RECUPERO ORE ECCEDENTI MISSIONE", "080 MISSIONE O TRASFERTA")
    assert not s.simili("LAVORO AGILE GIORNATA", "063 ORE IN DIFETTO")


def giorno_sede(*minuti, teorico=465):
    t = list(zip("EU" * (len(minuti) // 2), minuti))
    return s.Giorno(dt.date(2026, 12, 15), "ELAB GG", teorico, 0, t, t, [], [], [])


def test_pausa_non_timbrata_tre_fasce():
    # 9:00-15:20 = 6:20 -> nessuna decurtazione
    assert s.analisi_pausa(giorno_sede(540, 920)).decurtati == 0
    # 9:00-15:40 = 6:40 -> tolti i 10 min oltre 6:30
    p = s.analisi_pausa(giorno_sede(540, 940))
    assert (p.tipo, p.decurtati) == ("non_timbrata", 10)
    # 9:00-16:00 = 7:00 -> scatto automatico 45 min e niente buono
    p = s.analisi_pausa(giorno_sede(540, 960))
    assert (p.decurtati, p.buono) == (45, False)


def test_pausa_fuori_fascia_e_lunga():
    p = s.analisi_pausa(giorno_sede(540, 880, 920, 1080))          # esce alle 14:40
    assert p.tipo == "fuori_fascia" and not p.buono
    p = s.analisi_pausa(giorno_sede(540, 790, 875, 1080))          # 13:10-14:35: 85 min
    assert (p.durata, p.decurtati) == (85, 0)


def test_buono_pasto():
    assert s.buono_giorno(giorno_sede(540, 790, 830, 1080)) == (True, "")   # 8:30 in presenza
    ok, motivo = s.buono_giorno(giorno_sede(540, 790, 830, 870))  # solo 40 min dopo la pausa
    assert not ok and "0:40 di lavoro dopo la pausa" in motivo


def test_buono_pasto_sette_ore_in_presenza():
    # 9:00-13:00 + 13:30-16:30 = 7:00 esatte -> buono
    assert s.buono_giorno(giorno_sede(540, 780, 810, 990)) == (True, "")
    # un minuto in meno (6:59) -> niente buono, anche con 3 ore dopo la pausa
    ok, motivo = s.buono_giorno(giorno_sede(540, 780, 810, 989))
    assert not ok and "6:59 di lavoro in presenza" in motivo and "dopo la pausa" not in motivo
    # le 7 ore si contano al netto della pausa decurtata: 12:45-13:20 toglie 10 min
    # 8:50-12:45 + 13:20-16:25 = 7:00 di presenza, 6:50 lavorate -> niente buono
    ok, motivo = s.buono_giorno(giorno_sede(530, 765, 800, 985))
    assert not ok and "6:50 di lavoro in presenza" in motivo
    # entrambe le condizioni mancanti: tutti e due i motivi
    ok, motivo = s.buono_giorno(giorno_sede(600, 780, 810, 840))
    assert not ok and "in presenza" in motivo and "dopo la pausa" in motivo
    agile = giorno_sede(540, 790, 830, 1080)
    agile.voci = [("267 LAVORO AGILE GIORNATA", 465, "OO")]
    assert s.buono_giorno(agile) is None


def test_novembre_come_voci_del_portale():
    a = analisi("nov", mese=11)
    r = a.riepilogo
    assert r["saldo"] == 165                       # voce «03 EFFETTUATO MENSILE» 2:45
    assert r["eccedenze"] == 184 and r["difetto"] == 19   # voci 103 (3:04) e ore recuperate (0:19)
    assert not any("diverse dal calcolo" in x for x in titoli(a))
    assert (r["buoni_stimati"], r["buoni_portale"]) == (8, 7)
    assert any("Buoni pasto: il portale ne conta 7" in x for x in titoli(a, s.ATTENZIONE))
    assert not titoli(a, s.ERRORE)                 # i recuperi di dicembre non riguardano novembre


def test_aiuto(capsys):
    import pytest
    for argv in (["help"], ["--help"], ["-h"], ["aiuto"]):
        assert s.main(argv) == 0
        out = capsys.readouterr().out
        assert all(c in out for c in ("controlla", "rendiconta", "registra", "Il ciclo tipico"))
    for comando in ("controlla", "rendiconta", "registra"):
        with pytest.raises(SystemExit) as e:
            s.main(["help", comando])
        assert e.value.code == 0
        out = capsys.readouterr().out
        assert out.startswith("uso: run.sh") and "esempi:" in out and "opzioni" in out
    with pytest.raises(SystemExit):
        s.main(["registra", "conferma", "--help"])
    assert "diventano" in capsys.readouterr().out
    assert s.main(["pippo"]) == 2
    assert "sconosciuto" in capsys.readouterr().err
