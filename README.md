# startweb_check: cartellino StartWeb e ore da rendicontare

Lo script legge dal portale StartWeb della Scuola Superiore Sant'Anna il tuo cartellino. Ha due comandi:

- **`controlla`** (predefinito): analizza un mese e segnala errori e anomalie, con l'indicazione di come risolverli.
- **`rendiconta`**: per ogni giorno di un periodo calcola le ore lavorate per la Scuola, da rendicontare su progetti SSSA, e le ore disponibili per attività private come incarichi esterni autorizzati. Vedi [Rendicontazione delle ore](#rendicontazione-delle-ore).

Il controllo mensile scarica cartellino, richieste, voci mensili e residui, e produce:

- **Riepilogo:** ore teoriche, ore svolte e saldo del mese, dovrebbero tornare gli stessi numeri del portale. Ore in sede, in lavoro agile e in missione; ore eccedenti e ore in difetto. Per la categoria EP anche il saldo del trimestre.
- **Segnalazioni:** divise in *errore*, *da verificare* e *informazione*. Ognuna dice **come risolvere** il problema.
- **Report HTML:** si apre nel browser. Accanto c'è un **CSV** con una riga per giorno.
- **Archivio:** a ogni esecuzione salva i dati scaricati e li confronta con l'esecuzione precedente, così è possibile verificare se il portale ha cambiato qualcosa nei giorni già elaborati (per esempio, se sono state aggiunte, modificate o eliminate delle timbrature).

Lo script si limita a leggere e non modifica nulla sul portale. Tutti i dati sono salvati in locale sul computer e non vengono condivisi.

## Installazione (una sola volta)

Python 3.9 o successivo. Viene creato un ambiente virtuale (`.venv`) dentro la cartella del progetto. Le dipendenze (`requests`, `keyring`) sono installate in questo ambiente, così il Python di sistema non viene toccato.

**macOS / Linux**

```bash
git clone <indirizzo-del-repository> ~/StartWeb_cartellino
cd ~/StartWeb_cartellino
./install.sh
./run.sh --salva-credenziali --iddip <ID>
```

**Windows**

```bat
install.bat
run.bat --salva-credenziali --iddip <ID>
```

`--salva-credenziali` chiede utente e password, prova il login e salva la password nel portachiavi del sistema (Portachiavi su macOS, Gestione credenziali su Windows, Secret Service su Linux).

`<ID>` è l'ID del dipendente StartWeb. Per trovarlo, basta aprire nel portale la pagina *Riepiloghi → Residui*; l'ID è il numero che appare dopo `iddip=` nell'indirizzo della pagina.

Utente e ID vengono salvati in `dati/config.json`, dentro la cartella del progetto, mentre la password non è mai salvata in quel file. Per la password, il portachiavi ha due alternative:
- la variabile d'ambiente `STARTWEB_PASSWORD`;
- `STARTWEB_PASSWORD_FILE`, il percorso di un file che contiene solo la password. Il file deve avere i permessi `chmod 600`, altrimenti lo script si rifiuta di leggerlo.

Per usare `rendiconta` imposta il profilo orario corretto in `dati/profilo.yaml`. Durante l'installazione viene creato `dati/profilo.esempio.yaml`. Vedi [Profilo orario](#profilo-orario).

`run.sh` e `run.bat` attivano il virtual environment, lanciano lo script con le opzioni ricevute, disattivano l'ambiente e restituiscono il codice di uscita dello script. Non lanciare lo script con il comando `python3 startweb_check.py`.

### Disinstallazione

```bash
./install.sh --disinstalla      # toglie le righe da cron e cancella .venv
rm -rf dati                     # solo se vuoi cancellare anche dati, cache, report, profilo e configurazione
```

Su Windows basta cancellare la cartella del progetto e le attività pianificate. Per la password salvata, rimuovi la voce `startweb-santanna` da Gestione credenziali.

## Uso

```bash
./run.sh                   # controllo del mese corrente
./run.sh --mese 2026-11    # controllo di un mese a scelta (AAAA-MM)
./run.sh --mese prec       # controllo del mese appena chiuso
./run.sh controlla --mese prec    # identico, con il nome del comando
./run.sh rendiconta --mese 2026-11  # ore SSSA e private per giorno (vedi sotto)
```

Tutto ciò che lo script produce finisce nella sottocartella `dati/` del progetto, esclusa da git (per usare un'altra cartella imposta `STARTWEB_DIR`):

| File | Contenuto |
|---|---|
| `dati/config.json` | utente e ID dipendente |
| `dati/profilo.yaml` | profilo orario per `rendiconta` |
| `dati/cartellino_AAAA-MM.html` | report completo (si apre da solo; `--no-apri` per evitarlo) |
| `dati/cartellino_AAAA-MM.csv` | una riga per giorno, apribile con Excel |
| `dati/archivio/AAAA-MM/<data-ora>/` | risposte originali del portale e istantanea dei giorni |
| `dati/rendiconta_<dal>_<al>.html/.csv` | report delle ore da rendicontare |
| `dati/cache/` | cartellini mensili scaricati da `rendiconta` |

Codici di uscita: `0` nessun errore, `1` errori trovati nel cartellino, `2` esecuzione fallita (login, rete, opzioni errate). Il codice 1 serve per farsi avvisare quando lo script gira da solo.

## Cosa controlla

| Controllo | Esempio |
|---|---|
| Anomalie segnalate dal portale | «233 Giustif. autom. magg. max» |
| Richieste chiuse o validate che non compaiono nel cartellino | recupero ore validato ma non applicato al giorno |
| Recuperi richiesti ma non scalati dai residui | saldo ore ecc. missione: richiesti XX:YY, scalati 0:00 |
| Giornate lavorative senza presenze né giustificativi | giornata intera in difetto |
| Timbrature mancanti o fuori sequenza | numero dispari di timbrature, due entrate di fila |
| Pausa pranzo decurtata (uscita prima delle 13:00, pausa sotto i 30 min) | uscita 12:45, rientro 13:20 → 10 min tolti |
| Pausa iniziata dopo le 14:30, pausa oltre 1 ora | — |
| Pausa non timbrata (oltre 6:30 minuti tolti, da 6:46 scatto di 45 min e buono perso) | — |
| Buono pasto per giorno (7 ore in presenza e 1 ora dopo la pausa) e confronto con il numero del portale | 8 giorni validi dalle timbrature, 7 secondo il portale |
| Ore conteggiate diverse dal calcolo atteso | decurtazioni che le regole sulla pausa non spiegano |
| Missione: ore richieste e ore conteggiate | XX:YY richieste, ZZ:TT conteggiate |
| Lavoro agile e timbrature nello stesso giorno | — |
| Richieste in attesa da più di 3 giorni, richieste respinte | — |
| Residui in scadenza entro 45 giorni | ore eccedenti in missione in scadenza il 31/12 |
| Saldo EP trimestrale negativo, chiusura del trimestre (solo categoria EP) | — |
| Cambiamenti rispetto all'esecuzione precedente | giornata passata da «ELAB GG» a «CORR GG» |

### Regole su pausa pranzo e buono pasto

In base al regolamento della Scuola.

- **Pausa:** dura da 30 a 60 minuti e deve iniziare tra le 13:00 e le 14:30.
- **Uscita dalle 12:00 senza «permesso breve»:** la pausa conta dalle 13:00, con il minimo di 30 minuti. Il tempo tra l'uscita e le 13:00 è perso. Esempio: uscita alle 12:45 e rientro alle 13:20 costano 10 minuti.
- **Pausa non timbrata:**
  - fino a 6:30 lavorate, nessuna decurtazione;
  - da 6:31 a 6:45, si tolgono i minuti oltre 6:30;
  - da 6:46, scatta la pausa automatica di 45 minuti e si perde il buono pasto.
- **Buono pasto:** servono almeno **7 ore di lavoro in presenza** (al netto della pausa) e almeno **1 ora di lavoro dopo la pausa pranzo**. I giorni in lavoro agile e in missione non contano. Per informazioni: `autorizzazioni.entrate@santannapisa.it`.

**Due punti interpretati:** il regolamento non li precisa del tutto.
- **Scatto di 45 minuti nei giorni con rientro:** se la pausa non è timbrata, lo script lo applica con le stesse soglie dei giorni senza rientro.
- **Buono pasto:** non è chiaro come contino un permesso al mattino o una pausa più breve di 30 minuti.

In entrambi i casi lo script avvisa se il portale conta diversamente: «ore conteggiate diverse dal calcolo» e «buoni pasto: il portale ne conta…». Tutte le soglie sono costanti modificabili in cima allo script (`PAUSA_*`, `SENZA_PAUSA_*`, `BUONO_MIN_PRESENZA`, `BUONO_MIN_POMERIGGIO`).

## Rendicontazione delle ore

Serve a chi rendiconta su progetti conto terzi, regionali o europei, oppure su incarichi esterni. Al posto della vista di dettaglio del cartellino, un giorno alla volta, ottieni per ogni giorno del periodo:

| Colonna | Significato |
|---|---|
| **Tipo** | sede, lavoro agile, missione, ferie, sciopero, festivo/riposo... |
| **Orario SSSA** | inizio e fine del lavoro per la Scuola: dalle timbrature, dagli orari della missione o, per il lavoro agile, stimato dal profilo orario |
| **Ore SSSA** | ore lavorate per la Scuola, divise in **ordinarie** ed **eccedenti** |
| **Assenze** | ferie, permessi, sciopero, ore in difetto |
| **Private (max)** | ore indicative per attività private: tetto giornaliero prudenziale meno le ore SSSA |
| **Fasce libere** | quando puoi collocare le attività private: prima dell'inizio e dopo la fine del lavoro per la Scuola |
| **Note** | orario stimato, giornata in correzione, anomalie, orario teorico diverso dal profilo |

Il riepilogo divide i totali per mese. Le ore private sono separate tra giorni con lavoro per la Scuola e giorni liberi (weekend, festivi, ferie).

```bash
./run.sh rendiconta --dal 2026-01-01 --al 2026-06-30
./run.sh rendiconta --mese 2026-11
./run.sh rendiconta --dal 2026-11-01            # fino a ieri
```

| Opzione | Effetto |
|---|---|
| `--dal AAAA-MM-GG`, `--al AAAA-MM-GG` | periodo da analizzare (`--al` predefinito: ieri) |
| `--mese AAAA-MM` | in alternativa: un mese intero |
| `--profilo FILE` | profilo orario diverso da `dati/profilo.yaml` |
| `--aggiorna` | riscarica anche i mesi già chiusi |
| `--offline` | usa solo i dati già salvati, senza login |
| `--no-apri`, `--silenzioso` | non apre il report; non stampa il riepilogo |

Il report si salva in `dati/rendiconta_<dal>_<al>.html`, con accanto il `.csv` apribile con Excel.

**Come si contano le ore SSSA.** Si sommano le voci di lavoro del cartellino: ordinario, lavoro agile, missione e ore eccedenti. Assenze, permessi, scioperi e recuperi restano fuori. Per questo il totale può essere più basso delle «ore svolte» del portale, che in alcuni casi includono il giorno di sciopero o il permesso. Le regole dei singoli programmi di finanziamento (solo ore ordinarie, tempo di viaggio, tetti annui) non sono applicate: hai le ore ordinarie ed eccedenti separate e scegli tu quali dichiarare.

**Attività private.** Per il lavoro autonomo (co.co.co., incarichi a progetto, lavoro per spin-off o aziende) l'orario è gestito in autonomia e il limite giornaliero non è vincolante. Lo script usa un tetto prudenziale sul totale tra Scuola e attività private, predefinito a 13 ore (24 meno le 11 di riposo giornaliero). Si può cambiare o togliere nel profilo. Gli incarichi esterni restano fuori dall'orario di servizio, salvo ferie o permessi.

**Cache.** Ogni mese scaricato viene salvato in `dati/cache/`. I mesi già chiusi dal portale, cioè interamente elaborati, non vengono più riscaricati: una rendicontazione di un anno fa il login una volta e scarica solo i mesi ancora aperti. Se il mese è già stato scaricato dal controllo mensile, viene riletto dall'archivio.

### Profilo orario

Il portale non registra gli orari dei giorni di lavoro agile. Lo script li stima con l'articolazione oraria della Scuola che hai scelto, indicata in `dati/profilo.yaml`:

```yaml
orario:
  ipotesi: 3            # 1, 2, 3 o 4
  giorno_corto: venerdi # ipotesi 3: il giorno da 5 ore
lavoro_agile:
  ingresso: "09:00"     # entro la flessibilità 8:00-9:30
  pausa_minuti: 30      # pausa alle 13:00 nei giorni con rientro
attivita_private:
  limite_giornaliero: "13:00"   # null = nessun tetto
```

| Ipotesi | Articolazione | Da indicare |
|---|---|---|
| 1 | 2 rientri: 3 giorni da 6 ore, 2 da 9 ore | `giorni_rientro: [lunedi, giovedi]` |
| 2 | 3 rientri: 2 giorni da 6 ore, 3 da 8 ore | `giorni_rientro: [lunedi, mercoledi, giovedi]` |
| 3 | 4 rientri: 1 giorno da 5 ore, 4 da 7:45 | `giorno_corto: venerdi` (predefinito) |
| 4 | 5 rientri: 4 giorni da 7 ore, 1 da 8 ore | `giorno_lungo: mercoledi` |

Un giorno di lavoro agile va dall'ingresso indicato per le ore che il cartellino attribuisce a quel giorno, più la pausa alle 13:00 se il giorno supera le 6 ore. Per esempio, nell'ipotesi 3 con ingresso alle 9:00: 9:00-17:15 dal lunedì al giovedì, 9:00-14:00 il venerdì. Lo script avvisa se l'uscita stimata cade fuori dalla fascia di uscita prevista dall'ipotesi, e se l'orario teorico di un giorno non corrisponde all'ipotesi indicata. Scrivi gli orari tra virgolette (`"09:00"`): senza, YAML li interpreta in modo diverso.

## Esecuzione automatica

Conviene controllare il primo del mese il mese appena chiuso e a metà mese quello in corso.

**macOS / Linux (cron)**

```bash
./install.sh --cron           # aggiunge le due esecuzioni a cron
./install.sh --rimuovi-cron   # le toglie
```

`--cron` aggiunge due righe alla crontab, con i percorsi assoluti dell'installazione. Le righe già presenti non vengono toccate:

```
0 9 1 * *  "/percorso/run.sh" --mese prec --no-apri --silenzioso >> "/percorso/dati/log.txt" 2>&1 # startweb_check
0 9 16 * * "/percorso/run.sh" --no-apri --silenzioso >> "/percorso/dati/log.txt" 2>&1 # startweb_check
```

Cron lancia `run.sh`, che attiva il virtual environment, esegue lo script e lo disattiva. L'esito di ogni esecuzione finisce in `dati/log.txt`. Il commento `# startweb_check` serve a ritrovare queste righe per aggiornarle o rimuoverle.

Note per macOS:
- **Cartelle protette:** non mettere il progetto in Documenti, Scrivania o Download. Da quelle cartelle cron non ha il permesso di eseguire script, a meno di concedere l'«Accesso completo al disco» a `/usr/sbin/cron` (Impostazioni di Sistema → Privacy e sicurezza). Una cartella direttamente nella home, come `~/StartWeb_cartellino`, va bene.
- **Portachiavi:** la prima volta che lo script legge la password da cron, il sistema può chiedere l'autorizzazione: scegli «Consenti sempre». Il Mac deve essere acceso e con l'utente collegato all'ora prevista.

Su Linux il portachiavi di solito non è raggiungibile da cron. In quel caso usa un file per la password:

```bash
printf '%s' 'la-tua-password' > ~/.startweb_pw && chmod 600 ~/.startweb_pw
```

Poi aggiungi in cima alla crontab (`crontab -e`) la riga `STARTWEB_PASSWORD_FILE=/home/<utente>/.startweb_pw`.

**Windows (Utilità di pianificazione)**: crea le due attività dal Prompt dei comandi, sostituendo il percorso:

```bat
schtasks /Create /SC MONTHLY /D 1  /ST 09:00 /TN "startweb_check mese precedente" /TR "\"C:\percorso\run.bat\" --mese prec --no-apri"
schtasks /Create /SC MONTHLY /D 16 /ST 09:00 /TN "startweb_check mese corrente"   /TR "\"C:\percorso\run.bat\" --no-apri"
```

## Test

```bash
source .venv/bin/activate
pip install pytest
python tests/build_fixtures.py    # rigenera i dati di esempio
python -m pytest tests -q
deactivate
```

I test coprono il controllo mensile e la rendicontazione, e usano dati di esempio nel formato delle risposte del portale, con nomi e identificativi fittizi. Login e download sono verificati con un finto portale locale.

## Limiti

- Le correzioni vanno fatte da *Le mie richieste* o tramite l'Ufficio Personale: lo script le segnala ma non le esegue.
- Lo script usa le stesse chiamate interne della pagina web di StartWeb (`rpc/*.aspx`). Se il fornitore aggiorna il portale potrebbero cambiare: in quel caso lo script si ferma con un messaggio chiaro (codice 2) invece di produrre dati sbagliati.
- I saldi contano solo i giorni elaborati e precedenti a oggi, come fa il portale.
- Gli orari dei giorni di lavoro agile sono stimati dal profilo orario, perché il portale non li registra: nel report sono indicati come stima.
- Non è uno strumento ufficiale della Scuola: in caso di dubbio fa fede il cartellino del portale.

## Licenza

MIT: vedi il file `LICENSE`.
