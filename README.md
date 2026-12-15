# startweb_check: controllo del cartellino StartWeb

Lo script scarica dal portale StartWeb della Scuola Superiore Sant'Anna il cartellino di un mese, le richieste, le voci mensili e i residui. Poi produce:

- **Riepilogo:** ore teoriche, ore svolte e saldo del mese, gli stessi numeri del portale; ore in sede, in lavoro agile e in missione; ore eccedenti e ore in difetto. Per la categoria EP anche il saldo del trimestre.
- **Segnalazioni:** divise in *errore*, *da verificare* e *informazione*. Ognuna dice **come risolvere** il problema.
- **Report HTML:** si apre nel browser. Accanto c'è un **CSV** con una riga per giorno.
- **Archivio:** a ogni esecuzione salva i dati scaricati e li confronta con l'esecuzione precedente, così vedi se il portale ha cambiato qualcosa nei giorni già elaborati.

Lo script si limita a leggere e non modifica nulla sul portale. Tutti i dati restano sul tuo computer.

## Installazione (una sola volta)

Serve Python 3.9 o successivo. Le dipendenze (`requests`, `keyring`) vanno in un virtual environment dentro la cartella del progetto (`.venv`): il Python di sistema non viene toccato.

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

`<ID>` è il tuo ID dipendente StartWeb. Per trovarlo, apri nel portale *Riepiloghi → Residui*: è il numero dopo `iddip=` nell'indirizzo della pagina.

Utente e ID vengono salvati in `dati/config.json`, dentro la cartella del progetto; la password non finisce mai in quel file. Il portachiavi ha due alternative:
- la variabile d'ambiente `STARTWEB_PASSWORD`;
- `STARTWEB_PASSWORD_FILE`, il percorso di un file che contiene solo la password. Il file deve avere i permessi `chmod 600`, altrimenti lo script si rifiuta di leggerlo.

`run.sh` e `run.bat` attivano il virtual environment, lanciano lo script con le opzioni ricevute, disattivano l'ambiente e restituiscono il codice di uscita dello script. Usali sempre al posto di `python3 startweb_check.py`.

### Disinstallazione

```bash
./install.sh --disinstalla      # toglie le righe da cron e cancella .venv
rm -rf dati                     # solo se vuoi cancellare anche dati, report e configurazione
```

Su Windows basta cancellare la cartella del progetto e le attività pianificate. Per la password salvata, rimuovi la voce `startweb-santanna` da Gestione credenziali.

## Uso

```bash
./run.sh                   # mese corrente
./run.sh --mese 2026-11    # un mese a scelta (AAAA-MM)
./run.sh --mese prec       # il mese appena chiuso
```

Tutto ciò che lo script produce finisce nella sottocartella `dati/` del progetto, esclusa da git (per usare un'altra cartella imposta `STARTWEB_DIR`):

| File | Contenuto |
|---|---|
| `dati/config.json` | utente e ID dipendente |
| `dati/cartellino_AAAA-MM.html` | report completo (si apre da solo; `--no-apri` per evitarlo) |
| `dati/cartellino_AAAA-MM.csv` | una riga per giorno, apribile con Excel |
| `dati/archivio/AAAA-MM/<data-ora>/` | risposte originali del portale e istantanea dei giorni |

Codici di uscita: `0` nessun errore, `1` errori trovati nel cartellino, `2` esecuzione fallita (login, rete, opzioni errate). Il codice 1 serve per farsi avvisare quando lo script gira da solo.

## Cosa controlla

| Controllo | Esempio |
|---|---|
| Anomalie segnalate dal portale | «233 Giustif. autom. magg. max» |
| Richieste chiuse o validate che non compaiono nel cartellino | recupero ore validato ma non applicato al giorno |
| Recuperi richiesti ma non scalati dai residui | saldo ore ecc. missione: richiesti 1:45, scalati 0:00 |
| Giornate lavorative senza presenze né giustificativi | giornata intera in difetto |
| Timbrature mancanti o fuori sequenza | numero dispari di timbrature, due entrate di fila |
| Pausa pranzo decurtata (uscita prima delle 13:00, pausa sotto i 30 min) | uscita 12:45, rientro 13:20 → 10 min tolti |
| Pausa iniziata dopo le 14:30, pausa oltre 1 ora | — |
| Pausa non timbrata (oltre 6:30 minuti tolti, da 6:46 scatto di 45 min e buono perso) | — |
| Buono pasto per giorno (7 ore in presenza e 1 ora dopo la pausa) e confronto con il numero del portale | 8 giorni validi dalle timbrature, 7 secondo il portale |
| Ore conteggiate diverse dal calcolo atteso | decurtazioni che le regole sulla pausa non spiegano |
| Missione: ore richieste e ore conteggiate | 12:45 richieste, 12:45 conteggiate |
| Lavoro agile e timbrature nello stesso giorno | — |
| Richieste in attesa da più di 3 giorni, richieste respinte | — |
| Residui in scadenza entro 45 giorni | ore eccedenti in missione in scadenza il 31/12 |
| Saldo EP trimestrale negativo, chiusura del trimestre (solo categoria EP) | — |
| Cambiamenti rispetto all'esecuzione precedente | giornata passata da «ELAB GG» a «CORR GG» |

### Regole su pausa pranzo e buono pasto

Le regole vengono dal regolamento della Scuola. Sono state verificate confrontandole con i conteggi del portale su due mesi di cartellini: coincidono al minuto.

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

## Esecuzione automatica

Conviene controllare il primo del mese il mese appena chiuso e a metà mese quello in corso.

**macOS / Linux (cron)**

```bash
./install.sh --cron           # aggiunge le due esecuzioni a cron
./install.sh --rimuovi-cron   # le toglie
```

`--cron` aggiunge alla tua crontab queste due righe, con i percorsi assoluti della tua installazione. Le righe già presenti non vengono toccate:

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

I test usano dati di esempio nel formato delle risposte del portale, con nomi e identificativi fittizi. Login e download sono verificati con un finto portale locale.

## Limiti

- Le correzioni vanno fatte da *Le mie richieste* o tramite l'Ufficio Personale: lo script le segnala ma non le esegue.
- Lo script usa le stesse chiamate interne della pagina web di StartWeb (`rpc/*.aspx`). Se il fornitore aggiorna il portale potrebbero cambiare: in quel caso lo script si ferma con un messaggio chiaro (codice 2) invece di produrre dati sbagliati.
- I saldi contano solo i giorni elaborati e precedenti a oggi, come fa il portale.
- Non è uno strumento ufficiale della Scuola: in caso di dubbio fa fede il cartellino del portale.

## Licenza

MIT: vedi il file `LICENSE`.
