"""Genera, nel formato Solari del portale StartWeb, dati di esempio per testare
lo script senza rete. Nomi, identificativi e validatori sono fittizi; la struttura
delle risposte e le regole di conteggio sono quelle del portale."""
import json
from pathlib import Path

OUT = Path(__file__).parent / "fixtures"

M_ANOM = ["_255note", "_30descr", "_1tiposegnalazcod", "_4tiposegnalazdescr"]
M_TV = ["_1verso", "_iminuti"]
M_TO = ["_1verso", "_iminuti", "_10versodescr", "_4causcodice", "_30causdescr", "_40termdescr",
        "_1versoodescr", "_iminutio", "_1versovdescr", "_iminutiv", "_iidtimbratura"]
M_VB = ["_30descr", "_ivalore", "_2tipov"]
M_GTW = ["_iiddocumento", "_1tipo", "_60descr", "_iorainizio", "_iorafine", "_idurata", "_50tipodescr", "_20nomefiglio"]
M_GWEB = M_GTW + ["_20esito"]
SINTESI_META = ["_iiddip", "_dtdata", "_50statopdl", "_istato", "_6codorario", "_60descrorario", "_121nominativo",
                "_60cognome", "_60nome", "_128dipimage", "_10matricola", "_20codanagest", "_16codfisc", "_20libero",
                "_foreminime", "_foremedie", "_fsvolto", "_ftotaa", "_ftotoo", "_ftotin", "_ftotsg", "_ftotsp",
                "_jslistaanomalie", "_jslistatimbvariate", "_jslistatimboriginali", "_jslistatimborigvariate",
                "_jslistatimbrwebbreve", "_jslistaautstrafasce", "_jslistaswautstra", "_jslistavbdescrestesa",
                "_jslistagiustiftw", "_jslistagiustifweb", "_jslistavbriportodescr"]


def js(meta, data):
    # come il portale: JSON annidato come stringa, con spazi
    return "{ \"meta\": " + json.dumps(meta) + ", \"data\": " + json.dumps(data) + " }"


def giorno(d, stato, cod, teor, svolto, timb=(), orig=None, voci=(), gtw=(), anom=(), ym="202612"):
    orig = timb if orig is None else orig
    return [12345, f"{ym}{d:02d}000000", stato, cod, None, None, "ROSSI MARIO", "ROSSI", "MARIO",
            None, None, None, None, None, None, teor, svolto, None, None, None, None, None,
            js(M_ANOM, [list(a) for a in anom]),
            js(M_TV, [list(t) for t in timb]),
            js(M_TO, [[v, m, "ENTRATA" if v == "E" else "USCITA", "", "", "TE01 - PRE - Tecip",
                       "ENTRATA" if v == "E" else "USCITA", m, "ENTRATA" if v == "E" else "USCITA", m, 2054000 + i]
                      for i, (v, m) in enumerate(orig)]),
            None, None, None,
            js(["_iiddocumento", "_dtdatainizio"], []),
            js(M_VB, [list(v) for v in voci]),
            js(M_GTW, [["0", "T", g[0], g[1], g[2], -1, "COMPLETA" if g[1] == -1 else "DALLE ALLE DEFINITA", ""]
                       for g in gtw]),
            js(M_GWEB, []), None]


AGILE = [("267 LAVORO AGILE GIORNATA", 465, "OO")]
AGILE_G = [("267 LAVORO AGILE GIORNATA", -1, -1)]
ANOM7 = [("Nella giornata risultano da giustificare in modo automatico un numero di ore superiore al "
          "massimo previsto dall'orario di lavoro", "|233 Giustif. autom. magg. max", "A", "ANOM")]


def _cartellino(giorni):
    return {"result": {"totali": {"totaliperdipendente": []},
                       "sintesi": {"meta": SINTESI_META, "data": giorni},
                       "giornicalendario": {"meta": [], "data": []}, "timbrature_geo": []}}


def novembre():
    """Cartellino di esempio di novembre 2026 (mese chiuso, 7 buoni pasto)."""
    N = "202611"
    O = lambda t, ecc=0, dif=0, base=465: ([("013 ORDINARIO DIURNO", base, "OO")]
                                           + ([("103 ORE LAVORATE IN ECCEDENZA", ecc, "SG")] if ecc else [])
                                           + ([("063 ORE IN DIFETTO", dif, "AA")] if dif else []))
    T = lambda *m: list(zip("EUEU", m))
    ag = lambda d: giorno(d, "ELAB P1", 3, 465, 465, voci=AGILE, gtw=AGILE_G, ym=N)
    vuoto = lambda d: giorno(d, "ELAB P1", 3, 0, None, ym=N)
    g = {1: vuoto(1), 2: ag(2),
         3: giorno(3, "ELAB P1", 3, 465, 474, T(568, 806, 838, 1074), voci=O(0, 9), ym=N),
         4: giorno(4, "ELAB P1", 3, 465, 473, T(627, 776, 804, 1134),
                   voci=[("002 PERM. MOT.PERS/FAM H", 60, "AA"), ("013 ORDINARIO DIURNO", 405, "OO"),
                         ("103 ORE LAVORATE IN ECCEDENZA", 8, "SG")], gtw=[("002 PERM. MOT.PERS/FAM H", 567, 627)], ym=N),
         5: ag(5), 6: giorno(6, "ELAB P1", 3, 300, 333, T(566, 899), voci=O(0, 33, base=300), ym=N),
         7: vuoto(7), 8: vuoto(8),
         9: giorno(9, "ELAB P1", 3, 465, 457, T(564, 820, 863, 1064), voci=O(0, 0, 8, base=457), ym=N),
         10: ag(10), 11: giorno(11, "ELAB P1", 3, 465, 485, T(565, 767, 806, 1093), voci=O(0, 20), ym=N),
         12: ag(12), 13: giorno(13, "ELAB P1", 3, 300, 290, T(575, 865), voci=O(0, 0, 10, base=290), ym=N),
         14: vuoto(14), 15: vuoto(15), 16: ag(16),
         17: giorno(17, "ELAB P1", 3, 465, 464, T(565, 774, 816, 1071), orig=[], voci=O(0, 0, 1, base=464), ym=N),
         18: giorno(18, "ELAB P1", 3, 465, 502, T(561, 769, 801, 1104), orig=[], voci=O(0, 37), ym=N),
         19: ag(19), 20: giorno(20, "ELAB P1", 3, 300, 300, voci=[("005 SCIOPERO GIORNATA INTERA", 300, "AA")],
                                gtw=[("005 SCIOPERO GIORNATA INTERA", -1, -1)], ym=N),
         21: vuoto(21), 22: vuoto(22), 23: ag(23),
         24: giorno(24, "ELAB P1", 3, 465, 499, T(567, 846, 873, 1096), voci=O(0, 34), ym=N),
         25: giorno(25, "ELAB P1", 3, 465, 487, T(564, 763, 793, 1098), voci=O(0, 22), ym=N),
         26: ag(26), 27: giorno(27, "ELAB P1", 3, 300, 321, T(561, 882), voci=O(0, 21, base=300), ym=N),
         28: vuoto(28), 29: vuoto(29), 30: ag(30)}
    return _cartellino([g[d] for d in range(1, 31)])


def dicembre(stato7="oggi"):
    g = [
        giorno(1, "ELAB GG", 3, 465, 519, [("E", 564), ("U", 765), ("E", 800), ("U", 1128)],
               voci=[("013 ORDINARIO DIURNO", 465, "OO"), ("103 ORE LAVORATE IN ECCEDENZA", 54, "SG")]),
        giorno(2, "ELAB GG", 3, 465, 422, [("E", 557), ("U", 772), ("E", 817), ("U", 1024)],
               voci=[("013 ORDINARIO DIURNO", 422, "OO"), ("063 ORE IN DIFETTO", 43, "AA")]),
        giorno(3, "ELAB GG", 3, 465, 465, voci=AGILE, gtw=AGILE_G),
        giorno(4, "ELAB GG", 3, 300, 765, voci=[("080 MISSIONE O TRASFERTA", 300, "OO"),
                                              ("103 ORE LAVORATE IN ECC.MISSIO", 465, "SG")],
               gtw=[("080 MISSIONE O TRASFERTA", 390, 780), ("080 MISSIONE O TRASFERTA", 810, 1185)]),
        giorno(5, "ELAB GG", 3, 0, None), giorno(6, "ELAB GG", 3, 0, None),
    ]
    if stato7 == "oggi":   # stato successivo: recupero non più applicato, anomalia
        g.append(giorno(7, "CORR GG", 2, 465, None, voci=[("063 ORE IN DIFETTO", 465, "AA")], anom=ANOM7))
    else:                  # stato iniziale
        g.append(giorno(7, "ELAB GG", 3, 465, None, voci=[("063 ORE IN DIFETTO", 360, "AA"),
                                                         ("064 REC.ORE ECC.MISSIONE", 105, "AA")],
                        gtw=[("064 REC.ORE ECC.MISSIONE", -1, -1)]))
    g += [
        giorno(8, "ELAB GG", 3, 0, None),
        giorno(9, "ELAB GG", 3, 465, 501, [("E", 538), ("U", 761), ("E", 792), ("U", 1088)],
               orig=[("U", 761), ("E", 792), ("U", 1088)],
               voci=[("013 ORDINARIO DIURNO", 465, "OO"), ("103 ORE LAVORATE IN ECCEDENZA", 36, "SG")]),
        giorno(10, "ELAB GG", 3, 465, 465, voci=AGILE, gtw=AGILE_G),
        giorno(11, "ELAB GG", 3, 300, 357, [("E", 559), ("U", 916)],
               voci=[("013 ORDINARIO DIURNO", 300, "OO"), ("103 ORE LAVORATE IN ECCEDENZA", 57, "SG")]),
        giorno(12, "ELAB GG", 3, 0, None), giorno(13, "ELAB GG", 3, 0, None),
        giorno(14, "DA ELAB", 1, None, None, gtw=AGILE_G),
    ]
    g += [giorno(d, "DA ELAB", 1, None, None) for d in range(15, 32)]
    tot_voce = {"meta": ["_60cognome", "_60nome", "_30descr", "_6cvdescr", "_10codvoceest", "_itipod", "_ftotale",
                         "_2tipov", "_30descrtipov", "_50descrtipod"],
                "data": [["ROSSI", "MARIO", "013 ORDINARIO DIURNO", "13OODI", "OO-DIU", 0, 1652, "OO", "ORDINARIE", "GIORNALIERO"],
                         ["ROSSI", "MARIO", "063 ORE IN DIFETTO", "63ODIF", None, 0, 508, "AA", "ASSENZA", "GIORNALIERO"],
                         ["ROSSI", "MARIO", "080 MISSIONE O TRASFERTA", "80MISS", None, 0, 300, "OO", "ORDINARIE", "GIORNALIERO"],
                         ["ROSSI", "MARIO", "103 ORE LAVORATE IN ECC.MISSIO", "103ECM", None, 0, 465, "SG", "STRAORD GIORNALIERE", "GIORNALIERO"],
                         ["ROSSI", "MARIO", "103 ORE LAVORATE IN ECCEDENZA", "103ECC", None, 0, 147, "SG", "STRAORD GIORNALIERE", "GIORNALIERO"],
                         ["ROSSI", "MARIO", "267 LAVORO AGILE GIORNATA", "LAG", None, 0, 930, "OO", "ORDINARIE", "GIORNALIERO"]]}
    return {"result": {"totali": {"totaliperdipendente": [{
        "totalipertipo": {"meta": ["_30descr", "_10tipov", "_itipod", "_20tipoddescr", "_itotale", "_inumord"],
                          "data": [["ORDINARIE", "OO", 0, "", 2882, -399], ["STRAORDINARIO", "ST", 0, "", 612, -398],
                                   ["ASSENZA", "AA", 0, "", 508, -397], ["INDENNITA`", "IN", 0, "", 0, -396]]},
        "iddip": 12345, "totalipervoce": tot_voce}]},
        "sintesi": {"meta": SINTESI_META, "data": g},
        "giornicalendario": {"meta": ["_iiddip", "_dtgiorno", "_1tipogiorno"], "data": []},
        "timbrature_geo": []}}


# --- richieste di esempio ------------------------------------------------
G_META = ["_60cognome", "_60nome", "_20codanagest", "_16codfisc", "_10matricola", "_20libero", "_iid", "_iiddip",
          "_dtgiornoinizio", "_dtgiornofine", "_iorainizio", "_iorafine", "_idurata", "_iidvoce", "_2tipog", "_1gio",
          "_inumfiglio", "_1stato", "_1esito", "_iitercorrente", "_dtdatachiusura", "_1provenienza", "_iidoperatore",
          "_dtdatainserimento", "_iidflusso", "_iidmess", "_50messaggio", "_250note", "_1provvisorio",
          "_iidwebgiust_prec", "_iidwebgiust_succ", "_iidcommessa", "_iidtipiasse", "_iidsede", "_iidentita",
          "_ilogid", "_iidgruppo", "_iidmissione", "_1allegati", "_iidsostituto", "_50descr", "_50operatore",
          "_200errore", "_20nomefiglio", "_60descrcommessa", "_30descrtipoasse", "_80descrsede",
          "_100descrmissione", "_50statocalc", "_50esitocalc", "_50tipodescr", "_32idanonimo", "_3500noteiter",
          "_3500iter", "_50nominativo", "_3500noteriapertura"]
NOTE_VUOTE = "{\"meta\":[\"_500nota\",\"_100autore\",\"_dtgiorno\",\"_inumord\"],\"data\":[]}"
ITER_META = ["_20esito", "_iidsostituto", "_100sostituto", "_iidvalidatore", "_100validatore", "_100centro",
             "_dtdatavalidazione", "_inumord", "_500note"]


def iter_(esito, validatore, quando):
    data = [] if esito is None else [[esito, None, None, 3070 if validatore else 0, validatore or "",
                                       "Struttura di afferenza", quando, 10, ""]]
    return json.dumps({"meta": ITER_META, "data": data})


def gius(id_, giorno, descr, stato, esito, ins, oi=None, of=None, durata=None, validatore="BIANCHI LUCA"):
    st, es = {"Chiuso": "C", "Chiuso manualmente": "M", "Aperto": "A"}[stato], {"Validato": "V", "Inviato": "I"}[esito]
    return ["ROSSI", "MARIO", None, None, None, None, id_, 12345, giorno, giorno, oi, of, durata, 100, None, "A",
            None, st, es, -1, ins, "I", 2635, ins, 10001, None, None, None, "N", None, None, None, None, None, 20,
            170000 + id_ % 1000, None, None, None, None, descr, None, None, None, None, None, None, None, stato,
            esito, None, None, NOTE_VUOTE,
            iter_(esito if esito == "Validato" else "Inviato", validatore if esito == "Validato" else "", ins if esito == "Validato" else None),
            "ROSSI MARIO", None]


O_META = ["_60cognome", "_60nome", "_20codanagest", "_16codfisc", "_10matricola", "_20libero", "_iid", "_iiddip",
          "_dtgiorno", "_iore", "_1verso", "_iidcodice", "_iidcausale", "_1stato", "_1esito", "_iitercorrente",
          "_dtdatachiusura", "_1provenienza", "_iidoperatore", "_dtdatainserimento", "_iidflusso", "_iidmess",
          "_50messaggio", "_250note", "_ilogid", "_1allegati", "_iidsostituto", "_30desccod", "_30desccaus",
          "_50operatore", "_200errore", "_50descverso", "_50statocalc", "_50esitocalc", "_32idanonimo",
          "_3500noteiter", "_3500iter", "_50nominativo", "_3500noteriapertura"]


def omessa(id_, giorno, ore, verso, stato, esito, ins):
    return ["ROSSI", "MARIO", None, None, None, None, id_, 12345, giorno, ore, verso, 2, None, "C", "V", -1, ins,
            "I", 2635, ins, 10001, None, None, None, 74000, None, None, "BADGE MANCANTE", None, None, None,
            "ENTRATA" if verso == "E" else "USCITA", stato, esito, None, NOTE_VUOTE,
            iter_(esito, "BIANCHI LUCA" if esito == "Validato" else "", ins), "ROSSI MARIO", None]


def richieste():
    giust = [
        gius(901, "20261102000000", "LAVORO AGILE GIORNATA", "Chiuso", "Validato", "20261102091101"),
        gius(902, "20261105000000", "LAVORO AGILE GIORNATA", "Chiuso manualmente", "Inviato", "20261105074105"),
        gius(903, "20261203000000", "LAVORO AGILE GIORNATA", "Chiuso", "Validato", "20261203075911"),
        gius(904, "20261204000000", "MISSIONE A ORE", "Chiuso", "Validato", "20261208230917", 810, 1185, validatore="UFFICIO HR"),
        gius(905, "20261204000000", "MISSIONE A ORE", "Chiuso", "Validato", "20261208230617", 390, 780, validatore="UFFICIO HR"),
        gius(906, "20261207000000", "RECUPERO ORE ECCEDENTI MISSIONE", "Chiuso", "Validato", "20261208231910", durata=105, validatore=""),
        gius(907, "20261210000000", "LAVORO AGILE GIORNATA", "Chiuso", "Validato", "20261210092506"),
        gius(908, "20261214000000", "LAVORO AGILE GIORNATA", "Chiuso", "Validato", "20261214085710"),
    ]
    oms = [omessa(909, "20261117000000", 565, "E", "Chiuso manualmente", "Inviato", "20261117092646"),
           omessa(910, "20261209000000", 538, "E", "Chiuso", "Validato", "20261209085918")]
    return {"result": {"sedi": {"meta": [], "data": []},
                       "richieste": {"meta": ["_30titolo", "_inumord", "_itotale"], "data": [["Giustificativi", 1, 0]]},
                       "omessetimb": {"meta": O_META, "data": oms},
                       "giustif": {"meta": G_META, "data": giust},
                       "commesse": {"meta": [], "data": []}}}


# --- voci e residui di esempio (formato originale) ----------------------------
VOCI = r'''{"result":{"riepiloghi":{"meta":["_50descrclasse","_15codclasse","_50descrentita","_50visultelab","_50defaultriepilogo","_50defaultriepannuale","_iid","_iidclasse","_15codice","_50descr","_50attributo1","_50attributo2","_50attributo3","_50libero","_ilogid","_1dapubblicare"],"data":[["RIEPILOGHI VOCI GENERICHE","RIEP. VOCI GEN.","Riepilogo Mensile",null,"S","N",50736,7,"VOCIGEN","Riepilogo Mensile",null,null,null,null,32,"S"]]},"vocigen":{"meta":["_fid","_50descrvoce","_inumord","_1formato","_1gestione_importo","_1formato_importo","_50visdataagg","_50vistot","_iiddip","_121nominativo","_60cognome","_60nome","_16codfisc","_20codanagest","_10matricola","_20libero","_20codfisc_1","_fdiff","_dtmaxdatainizio","_dtmaxdatafine","_ftotvalore","_ftotimporto","_1vispercompetenza"],"data":[[15002,"02 SALDO ORE ANNO PREC.",1,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,1614,"20220701000000","20220731000000",0,0,"N"],[10002,"03 EFFETTUATO MENSILE",2,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,0,"20261201000000","20261231000000",-256,0,"N"],[2001,"06 GIORNI FERIE RESIDUE",5,"0","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,0,"20261201000000","20261231000000",2,0,"N"],[1002,"103 ORE LAVORATE IN ECCEDENZA",9,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,0,"20261201000000","20261231000000",147,0,"N"],[11002,"15 LIQUIDATO ORE ECCEDENTI",13,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,1614,"20220701000000","20220731000000",1080,0,"N"],[24002,"29 DIRITTO ALLO STUDIO",17,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,0,"20261201000000","20261231000000",9000,0,"N"],[6002,"EP ECC TRIM. PREC.",22,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,0,"20261201000000","20261231000000",464,0,"N"],[5002,"EP SALDO TRIM. CORRENTE",24,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,0,"20261201000000","20261231000000",483,0,"N"],[4002,"ORE RECUPERATE",25,"M","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,0,"20261201000000","20261231000000",403,0,"N"],[25010,"NUMERO BUONI PASTO",26,"0","N","3","S","N",12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X",null,null,30,"20261101000000","20261130000000",7,0,"N"]]}}}'''

RESIDUI = r'''{"result":{"residui":{"meta":["_iiddip","_100nominativo","_50cognome","_50nome","_20matricola","_20codanagest","_16codfisc","_20libero","_1tipo","_1tipoordinamento","_iidclasse","_iidclasseordinamento","_iid","_50descr","_inumfiglio","_50nomefiglio","_fresiduoaaprec","_fmaturato","_fspettdamaturare","_ftotmaturato","_ffruito","_ffruito_elaborato","_ffruito_pianificato","_fmovmanuali","_fresiduo","_dtdatainizio","_dtdatafine","_1unitamisura","_1gestdecimali","_1gestorecent","_1gestresanno","_fanno0","_fanno1","_fanno2","_fanno3","_fanno4","_jsresiduiscadenza","_fresiduoscaduto","_1residuosingolonascosto"],"data":[[12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X","","A","A",1,1,50394,"FERIE GIORNI",0,"",0,32,0,32,30,30,0,0,2,"20260101000000","20261231000000","G","N","N","S",2,0,0,0,0,"{\"meta\":[\"_iiddip\",\"_iidentita\",\"_dtdatainizio\",\"_3codscadenza\",\"_dtdatascadenza\",\"_fanno\",\"_fmese\",\"_fmaturato\",\"_fgoduto\",\"_fresiduo\",\"_dtdatascadenzavis\",\"_fdapianificare\"],\"data\":[]}",0,"N"],[12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X","","A","A",1,1,50726,"PERMESSO PER MOTIVI PERSONALI",0,"",0,1080,0,1080,360,360,0,0,720,"20260101000000","20261231000000","O","N","N","N",0,0,0,0,0,"{\"meta\":[\"_iiddip\",\"_iidentita\",\"_dtdatainizio\",\"_3codscadenza\",\"_dtdatascadenza\",\"_fanno\",\"_fmese\",\"_fmaturato\",\"_fgoduto\",\"_fresiduo\",\"_dtdatascadenzavis\",\"_fdapianificare\"],\"data\":[]}",0,"N"],[12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X","","A","A",1,1,50791,"SALDO ORE ECC.MISSIONE",0,"",0,105,465,570,0,0,0,0,570,"20260401000000","20261231000000","O","N","N","S",570,0,0,0,0,"{\"meta\":[\"_iiddip\",\"_iidentita\",\"_dtdatainizio\",\"_3codscadenza\",\"_dtdatascadenza\",\"_fanno\",\"_fmese\",\"_fmaturato\",\"_fgoduto\",\"_fresiduo\",\"_dtdatascadenzavis\",\"_fdapianificare\"],\"data\":[[12345,50791,\"20260101000000\",\"TS5\",\"20501231000000\",2026,1,570,0,570,\"20261231000000\",105]]}",0,"N"],[12345,"ROSSI MARIO","ROSSI","MARIO","X","X","X","","C","C",2,2,1001,"CONCORSI ED ESAMI",-1,"",0,8,0,8,0,0,0,0,8,"20260101000000","20261231000000","G","N","N","N",0,0,0,0,0,null,null,"N"]]}}}'''


VOCI_NOV = (VOCI.replace('"20261201000000","20261231000000",-256', '"20261101000000","20261130000000",165')
            .replace('"20261201000000","20261231000000",483', '"20261101000000","20261130000000",739')
            .replace('"20261201000000","20261231000000",147', '"20261101000000","20261130000000",184'))


def timesheet_di_esempio():
    """Timesheet di esempio, con nomi inventati, nei formati importati da registra.py:
    griglia mensile per persona (CSV in cp1252) e time recording per work package (XLS e XLSX).
    Per rigenerarli servono xlwt e openpyxl (pip install xlwt openpyxl)."""
    import datetime as dt
    d = OUT / "timesheet"
    d.mkdir(parents=True, exist_ok=True)
    # --- griglia mensile per persona, come i prospetti dei contratti conto terzi
    righe = [",,,,", "Prospetto ore lavorate nel periodo,,,,Trimestre,,,2", "relative al contratto di esempio,,,", ",,,"]
    mesi = [("Oct-26", 31, {"Prof. Bianchi Luca": {1: 2, 5: 3}, "Tecnico Rossi Mario": {1: 3, 2: 3, 6: 2, 30: 3}}),
            ("Nov-26", 30, {"Prof. Bianchi Luca": {3: 4}, "Tecnico Rossi Mario": {2: 2, 4: 3, 9: 3}})]
    for intest, giorni, persone in mesi:
        righe += [intest + ",,,", "Nominativo ," + ",".join(str(i) for i in range(1, giorni + 1)) + ",Totale"]
        for nome, ore in persone.items():
            celle = [str(ore.get(i, "")) for i in range(1, giorni + 1)]
            righe.append(f"{nome}," + ",".join(celle) + f",{sum(ore.values())}")
        righe += ["Totale," + "," * giorni, ",,,"]
    righe += ["Riepilogo,,,", "Nominativo ,,,,Media Mese,,,,Ore Attese", "Tecnico Rossi Mario,,,,8,,,,20"]
    (d / "griglia_persone.csv").write_bytes("\r\n".join(righe).encode("cp1252"))

    # --- time recording per work package: un foglio per mese, righe WP, colonne giorni
    ore = {dt.date(2026, 7, 6): ("WP7", 2), dt.date(2026, 7, 8): ("WP7", 8), dt.date(2026, 7, 9): ("WP2", 1.5),
           dt.date(2026, 8, 10): ("WP7", 8), dt.date(2026, 8, 31): ("WP7", 1)}

    def foglio_righe(anno, mese):
        primo = dt.date(anno, mese, 1)
        n = ((primo.replace(month=mese % 12 + 1, year=anno + mese // 12)) - primo).days
        giorni = [primo + dt.timedelta(days=i) for i in range(n)]
        out = [[""] * 36 for _ in range(26)]
        out[4][0] = "TIME RECORDING"
        out[7][0], out[7][7] = "Acronym", "PROGETTO-UE"
        out[10][0], out[10][7] = "Name of the person working on the action:", "Dr. Mario Rossi"
        out[15][1] = "Day WP hours"
        for i, g in enumerate(giorni):
            out[15][2 + i] = g
        for r, wp in enumerate(["WP1", "WP2", "WP3", "WP4", "WP5", "WP6", "WP7"], start=16):
            out[r][0], out[r][1] = "PROGETTO-UE", wp
            for i, g in enumerate(giorni):
                if g in ore and ore[g][0] == wp:
                    out[r][2 + i] = ore[g][1]
        out[24][0] = "Total"
        return out

    import xlwt, openpyxl
    stile = xlwt.easyxf(num_format_str="YYYY-MM-DD")
    libro = xlwt.Workbook()
    libro.add_sheet("first").write(4, 0, "TIME RECORDING")
    wb = openpyxl.Workbook()
    wb.active.title = "first"
    for anno, mese, nome in ((2026, 7, "lug"), (2026, 8, "ago"), (2026, 9, "set")):
        sh, ws = libro.add_sheet(nome), wb.create_sheet(nome)
        for r, riga in enumerate(foglio_righe(anno, mese)):
            for c, v in enumerate(riga):
                if v == "":
                    continue
                if isinstance(v, dt.date):
                    sh.write(r, c, v, stile)
                else:
                    sh.write(r, c, v)
                ws.cell(row=r + 1, column=c + 1, value=v)
    libro.add_sheet("total").write(0, 2, 20.5)
    libro.save(str(d / "time_recording_wp.xls"))
    wb.save(str(d / "time_recording_wp.xlsx"))


if __name__ == "__main__":
    timesheet_di_esempio()
    d = OUT / "nov"
    d.mkdir(parents=True, exist_ok=True)
    (d / "cartellino.json").write_text(json.dumps(novembre()), encoding="utf-8")
    (d / "richieste.json").write_text(json.dumps(richieste()), encoding="utf-8")
    (d / "voci.json").write_text(VOCI_NOV, encoding="utf-8")
    (d / "residui.json").write_text(RESIDUI, encoding="utf-8")
    for nome, stato7 in (("dic_oggi", "oggi"), ("dic_mattina", "mattina")):
        d = OUT / nome
        d.mkdir(parents=True, exist_ok=True)
        (d / "cartellino.json").write_text(json.dumps(dicembre(stato7)), encoding="utf-8")
        (d / "richieste.json").write_text(json.dumps(richieste()), encoding="utf-8")
        (d / "voci.json").write_text(VOCI, encoding="utf-8")
        (d / "residui.json").write_text(RESIDUI, encoding="utf-8")
    print("fixtures in", OUT)
