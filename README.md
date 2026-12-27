# AI CLI Router 0.5

**Italiano** | [English](README.en.md)

[![Buy me a coffee](https://img.shields.io/badge/Buy_me_a_coffee-Ko--fi-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white)](https://ko-fi.com/zerardo89)

## Cos'è

Se usi più assistenti AI da terminale (Claude Code, Codex, Antigravity), ogni volta devi decidere quale lanciare, quale modello scegliere e quale livello di impegno (effort) impostare. Ogni strumento ha opzioni e nomi diversi.

AI CLI Router è un comando da terminale che legge la tua richiesta, sceglie al posto tuo la CLI, il modello e l'effort, e la esegue con il programma già installato sul tuo PC. Se la prima CLI non è disponibile o ha esaurito la quota, passa alla successiva configurata quando è sicuro farlo.

È utile a chi ha almeno una (meglio due o più) di queste CLI installate e lavora da terminale su progetti di codice.

Cosa **non** è:
- non è un modello AI;
- non è un servizio online;
- non dà accesso gratuito ai modelli;
- non sostituisce gli abbonamenti alle singole CLI.

## Come funziona

```text
richiesta -> analisi -> scelta -> esecuzione -> risposta
```

1. **Analisi.** Per impostazione predefinita un modello veloce di una CLI collegata classifica la richiesta (prima `gemini-helium` via Antigravity, poi `claude-haiku-5-5` via Claude Code). Se non risponde, oppure se passi `--rules`, decidono regole locali basate su parole chiave. La classificazione individua il tipo di compito (sola lettura, scrittura, revisione, coordinamento), la complessità (`low`, `medium`, `high`) e la presenza di argomenti delicati (sicurezza, autenticazione, password, database, pagamenti e simili).

2. **Scelta.** In base alla classificazione, il router sceglie la fascia del modello, l'effort e l'ordine delle CLI:

   | Tipo di richiesta | Fascia del modello | Effort | Prima CLI predefinita |
   | --- | --- | --- | --- |
   | domanda semplice | economica (`cheap`) | `low` | Claude Code |
   | domanda di media complessità | predefinita (`default`) | `medium` | Claude Code |
   | domanda complessa | avanzata (`capable`) | `high` | Claude Code |
   | scrittura semplice | predefinita (`default`) | `low` | Antigravity |
   | scrittura media | predefinita (`default`) | `medium` | Antigravity |
   | scrittura complessa o su argomenti delicati | avanzata (`capable`) | `high` | Antigravity |
   | revisione | revisione (`review`) | `medium` o `high` | Antigravity |
   | coordinamento | predefinita (`default`) o avanzata (`capable`) | `medium` o `high` | Claude Code |

   Regole fisse:
   - 4 o più file indicati con `--files` fanno trattare il compito come complesso (`high`).
   - I livelli `xhigh` e `max` non vengono mai scelti automaticamente.
   - Ordine delle CLI e modelli per ogni fascia si cambiano in `~/.ai-router/config.toml`.

   Modelli predefiniti per CLI e fascia (da `ai_router/default_config.toml`):

   | CLI | Economica (`cheap`) | Predefinita (`default`) | Avanzata (`capable`) | Revisione (`review`) |
   | --- | --- | --- | --- | --- |
   | Claude Code (`claude-code`) | `claude-haiku-5-5` | `sonnet` | `opus` | `opus` |
   | Codex (`codex`) | `gpt-6-luna` | `gpt-6-luna` | `gpt-6-luna` | `gpt-6-luna` |
   | Antigravity (`antigravity`) | `gemini-helium` | `gemini-helium` | `gemini-4-neon` | `gemini-4-neon` |
   | Antigravity, riserva (`antigravity`) | `claude-sonnet-5-5` | `claude-sonnet-5-5` | `claude-opus-5-5` | `claude-opus-5-5` |

3. **Disponibilità.** Il router salta le CLI disattivate, non installate, incompatibili con il prompt o con quota esaurita. La quota è leggibile localmente solo per Antigravity.

   - Quando la quota Gemini di Antigravity è esaurita, il router usa i modelli Claude inclusi nell'abbonamento Antigravity (quota separata "Claude and GPT models"), prima di passare a Claude Code.
   - Se è finita anche quella, passa alla CLI successiva.
   - La qualità non cambia mai: fascia di modello ed effort restano quelli decisi dalle regole; la quota di Antigravity decide solo chi esegue il compito. Con quota sopra il 10% Antigravity fa tutto. Dal 10% al 5% accetta solo i compiti semplici (modelli economici come `gemini-helium` con effort `low` o `medium`); quelli che richiedono un modello performante (`neon`, `claude-opus`) o effort `high`, `xhigh` e `max` passano alla riserva Claude di Antigravity o alla CLI successiva, con la stessa fascia ed effort. Al 5% o meno la quota è esaurita per tutti i compiti. Vale per entrambi i gruppi di quota di Antigravity (Gemini e riserva Claude/GPT). Claude Code e Codex non mostrano la quota in locale, quindi per loro le soglie non si applicano. Il motivo della scelta indica la soglia (es. "quota sotto la soglia 10% per gemini-4-neon/high"); le soglie si configurano come spiegato in «Configurazione».
   - I modelli di riserva assenti da `agy models` vengono saltati; `xhigh` e `max` diventano `high` sui modelli Claude.
   - Per disattivare una fascia: `cheap_fallback_model = ""` (o la chiave della fascia) in `[clis.antigravity]` di `~/.ai-router/config.toml`.

4. **Esecuzione.** Lancia la CLI scelta nella cartella del progetto, in sola lettura oppure in scrittura a seconda del compito, e mostra la risposta mentre arriva.

5. **Riserva.** Se una CLI fallisce, passa alla successiva solo quando è sicuro. In scrittura il passaggio avviene solo per errori riconosciuti di modello non disponibile, accesso o quota, per non far lavorare due CLI sugli stessi file. Non passa mai ad un'altra CLI dopo timeout o Ctrl+C.

Esempio reale:

```powershell
ai-router route "Correggi il controllo della password nel login" --write --files 2
```

Anche se i file sono solo 2, la richiesta viene forzata in scrittura (`--write`) e riguarda un argomento delicato (la password). Il router la classifica quindi come critica, sceglie un modello di fascia avanzata con effort `high` e propone come prima CLI Antigravity (seguita da Claude Code e Codex se la prima non è disponibile). `route` non esegue il compito e non modifica file, ma l'analisi iniziale può interrogare un modello veloce e usare una piccola parte della quota (con `--rules` l'analisi resta locale).

## Dall'idea al piano

Quando non hai ancora le idee chiare su cosa costruire, puoi passare da un'idea grezza al lavoro vero a passi separati:

```text
brief (domande) -> risposte -> plan (specifica e passi) -> run (un passo alla volta)
```

- `brief` analizza l'idea e prepara domande mirate senza scrivere file del progetto.
- Tu rispondi alle domande (a mano o in un file JSON passato con `--answers`).
- `plan` usa l'idea e le risposte per produrre una specifica e un piano di lavoro a passi, sempre in sola lettura.
- `run` esegue un singolo passo alla volta.

Il router non esegue mai da solo tutto il piano: ogni passo viene lanciato da te, oppure da Claude Code se attivi la regola facoltativa.

## Collegamento, dati e sicurezza

- Usa le CLI già installate sul PC con l'accesso già effettuato.
- Non chiede né salva password, token o chiavi API: quando serve autenticarsi, apre la procedura di accesso ufficiale della singola CLI.
- Le richieste vengono inviate ai fornitori delle CLI usate, anche per l'analisi iniziale. Con `--rules` l'analisi resta sul PC, ma l'esecuzione usa comunque la CLI scelta e consuma la quota del tuo abbonamento.
- Non inserire segreti (password, chiavi, token) nelle richieste.
- Il registro locale (`~/.ai-router/logs/decisions.jsonl`) per impostazione predefinita salva solo la lunghezza della richiesta, non il testo.
- Non usa opzioni che saltano i permessi delle CLI.

## Cosa serve

- **Sistema operativo**: Windows (macOS e Linux non sono ancora stati provati).
- **Python 3.11 o superiore**: scaricabile da https://www.python.org/downloads/windows/ (durante l'installazione spunta *Add python.exe to PATH*).
- **Almeno una CLI AI installata**:
  - **Claude Code** (`claude`): https://code.claude.com/docs/en/setup
  - **Codex** (`codex`): https://github.com/openai/codex
  - **Antigravity** (`agy`): https://antigravity.google/download

## Installazione

### Metodo rapido (doppio clic)

1. Scarica il progetto in formato ZIP dalla pagina GitHub (**Code > Download ZIP**).
2. Estrai la cartella sul tuo PC.
3. Fai doppio clic su `installa.cmd`: installa `ai-router` e avvia subito la configurazione guidata per scegliere quali CLI collegare.

### Alternativa da terminale

Apri PowerShell o il Prompt dei comandi nella cartella estratta ed esegui:

```powershell
python -m pip install .
ai-router setup
```

Per l'uso non interattivo (ad esempio in uno script) puoi indicare subito le CLI da collegare:

```powershell
ai-router setup --clis claude-code,antigravity
```

## Esempio della configurazione guidata

Durante `ai-router setup` vedrai domande simili a queste:

```text
Configurazione guidata di ai-router
Usa le CLI già installate sul PC con i tuoi account: non chiede né salva password o chiavi.

CLI rilevate:
- Claude Code (claude-code): installata (2.1.300)
- Codex (codex): non installata — https://github.com/openai/codex
- Antigravity (antigravity): installata (1.5.30)

Le CLI non installate restano disattivate. Rilancia 'ai-router setup' dopo averle installate.
Vuoi collegare Claude Code? [S/n] s
Vuoi collegare Antigravity? [S/n] s
Configurazione salvata in C:\Users\tuo-utente\.ai-router\config.toml.
Provo se rispondono? Usa una piccola parte della quota. [S/n] s
Prova di Claude Code...
  Claude Code: OK
Prova di Antigravity...
  Antigravity: OK

Riepilogo configurazione:
- Collegate e funzionanti: Claude Code (claude-code), Antigravity (antigravity)
- Collegate ma non verificate/non funzionanti: nessuna
- Non collegate: Codex (codex)

Prova: ai-router run "Spiega cosa fa questo progetto" --read-only
```

## Primi comandi

```powershell
# Controlla le CLI collegate, le versioni e lo stato della quota
ai-router status

# Vedi quale CLI e modello verrebbero scelti senza eseguire il compito (l'analisi iniziale può usare quota; con --rules resta locale)
ai-router route "Spiega cosa fa questo progetto" --read-only

# Esegui la tua prima richiesta in sola lettura
ai-router run "Spiega cosa fa questo progetto" --read-only

# Analizza un'idea e prepara domande prima di scrivere codice
ai-router brief "Voglio un'app per tenere nota delle spese"
```

## Cambiare idea dopo l'installazione

Puoi modificare le CLI collegate in qualsiasi momento:

```powershell
# Ripeti la configurazione guidata (propone come predefinite le scelte attuali)
ai-router setup

# Attiva o disattiva una singola CLI al volo
ai-router enable codex
ai-router disable codex
```

## Uso automatico con Claude Code (facoltativo)

Senza alcuna regola aggiuntiva, usi i comandi di `ai-router` a mano dal terminale. Se usi Claude Code e preferisci che sia Claude a chiamare `ai-router` da solo (per fare domande, preparare piani e far scrivere il codice alle CLI collegate), puoi aggiungere la regola pronta all'uso:

1. Apri [docs/regola-claude.md](docs/regola-claude.md) e copiane tutto il contenuto.
2. Incollalo in fondo a `C:\Users\<tuo-utente>\.claude\CLAUDE.md` per usarlo su tutti i progetti (crea il file se manca), oppure nel `CLAUDE.md` di un solo progetto.
3. Apri una nuova sessione di Claude Code.

Alla prima volta Claude può chiederti il permesso di eseguire `ai-router`. Per tornare indietro basta togliere quel testo dal file `CLAUDE.md`.

Tieni presente che ogni passo consuma la quota delle CLI collegate e che le CLI modificano davvero i file del progetto: meglio usare `git` per controllare sempre le modifiche e poter tornare indietro facilmente.

## Problemi comuni

- **Avviso di Windows (SmartScreen) al doppio clic su `installa.cmd`**: Windows può mostrare un avviso di sicurezza perché il file è stato scaricato da internet e non è firmato digitalmente. Puoi fare clic destro su `installa.cmd` e aprirlo con il Blocco note per leggerlo tutto; se ti fidi, nell'avviso scegli **Ulteriori informazioni** > **Esegui comunque**, oppure usa l'alternativa da terminale (`python -m pip install .` e `ai-router setup`).
- **CLI non trovata**: installa la CLI dal link nella sezione *Cosa serve*, apri un nuovo terminale per aggiornare il `PATH` e rilancia `ai-router setup`.
- **Accesso scaduto**: esegui di nuovo l'accesso ufficiale della CLI (`claude auth login`, `codex login` oppure `agy login`), oppure rilancia `ai-router setup` per farti guidare.
- **Comando `ai-router` non trovato**: chiudi e riapri il terminale; se il problema resta, puoi sempre sostituire `ai-router` con `py -3 -m ai_router.cli` (oppure `python -m ai_router.cli`).
- **Quota finita**: verifica con `ai-router status`. Se hai collegato più di una CLI, il router passa automaticamente a un'altra CLI disponibile; altrimenti attendi il rinnovo della quota o collega un'altra CLI con `ai-router setup`.

## Disinstallazione

Per rimuovere il comando esegui:

```powershell
python -m pip uninstall ai-router
```

Se vuoi eliminare anche le impostazioni salvate, la cache modelli e i registri, cancella la cartella `.ai-router` dentro la tua cartella utente (su Windows `C:\Users\<tuo-utente>\.ai-router`).

---

## CLI supportate

1. **claude-code** (`claude`): `claude-haiku-5-5` (cheap, esplicito), `sonnet` (default), `opus` (capable/review).
2. **codex** (`codex`): `gpt-6-luna` (prompt inviato su `stdin` tramite `-`, sicuro con `codex.CMD`).
3. **antigravity** (`agy`): `gemini-helium` (cheap/default e classificatore), `gemini-4-neon` (capable/review), con riserva `claude-sonnet-5-5` / `claude-opus-5-5` quando la quota Gemini è esaurita, fino a 30000 caratteri via `--print=`.

Tutte e tre le CLI supportano `--effort` / `model_reasoning_effort` con valori `low`, `medium`, `high`, `xhigh`, `max` e modalità esplicite di sola lettura o scrittura (nessun flag di bypass permessi).

## Sviluppo e controlli locali

Richiede Python `>= 3.11`. Nessuna dipendenza runtime esterna.

```powershell
python -m pip install -e ".[dev]"
pytest
pytest -m live
ruff check .
mypy --strict ai_router tests
```

## Uso

### Anteprima della decisione (dry-run)

```powershell
ai-router route "Implementa una funzione di validazione input"
ai-router route "Spiega come funziona il router" --json
ai-router route "Modifica schema autenticazione" --files 5
ai-router route "Sistema il bug del login" --rules
```

Come per `brief` e `plan`, con `-` al posto della richiesta il testo viene letto da stdin in UTF-8 (utile per testi lunghi o con virgolette): `$OutputEncoding = [System.Text.Encoding]::UTF8; Get-Content richiesta.txt -Raw | ai-router route - --json`. L'assegnazione serve perché Windows PowerShell 5.1, di default, invia il testo in ASCII e gli accenti diventano `?`.

### Esecuzione reale

```powershell
ai-router run "Scrivi i test unitari per config.py"
ai-router run "Spiega il modulo process.py" --rules
```

- Anche `run` accetta `-` per leggere la richiesta da stdin in UTF-8 (utile per testi lunghi o con virgolette), come `brief` e `plan`.
- L'output della CLI viene mostrato in streaming mentre viene prodotto.
- `stdout` contiene solo la risposta della CLI; tentativi e passaggi di fallback vengono annunciati in una riga su `stderr`.
- Su Windows l'avvio risolve l'eseguibile con `shutil.which`, usa `CREATE_NO_WINDOW` con pipe e termina l'intero albero (`taskkill /PID <pid> /T /F`) su timeout (uscita `124`) o Ctrl+C (uscita `130`).
- In `run`, il fallback alla CLI successiva avviene solo quando è sicuro (processo non avviato, richiesta in sola lettura fallita, o errore di scrittura corrispondente a modello non disponibile / autenticazione / quota); mai dopo timeout o Ctrl+C.

### Analisi dell'idea e pianificazione (`brief` e `plan`)

I comandi `brief` e `plan` eseguono sempre un modello di fascia `capable` in **sola lettura** (`read_only=True`), senza scrivere codice né modificare file, usando l'ordine e le impostazioni di `[planning]`.

```powershell
# 1. Analizza un'idea grezza e prepara domande mirate in JSON
ai-router brief "Voglio un'app che verifichi quanti passi faccio al giorno" --json

# 2. Passa un testo lungo da stdin con '-' e un file di risposte per un secondo giro
# ($OutputEncoding serve a Windows PowerShell 5.1, che altrimenti invia ASCII e gli accenti diventano '?')
$OutputEncoding = [System.Text.Encoding]::UTF8
Get-Content idea.txt -Raw | ai-router brief - --answers risposte.json --json

# 3. Genera specifica e piano a passi salvandolo in Markdown (relativo a --cwd)
ai-router plan "Voglio un'app che verifichi quanti passi faccio al giorno" `
  --answers risposte.json --size media --out docs/piani/contapassi.md

# Sovrascrive un piano esistente
ai-router plan "Voglio un'app che verifichi quanti passi faccio al giorno" `
  --answers risposte.json --out docs/piani/contapassi.md --force
```

Formato del file `--answers` (JSON UTF-8, accetta anche BOM):

```json
[
  {
    "domanda": "Su quale dispositivo vuoi usare l'app?",
    "risposta": "Solo su smartphone Android"
  }
]
```

- Con `--size piccola`, `plan` riduce l'effort a `medium`; altrimenti usa `planning.plan_effort`.
- `--out` salva in UTF-8 (LF) in modo atomico creando le cartelle mancanti; se il file esiste senza `--force`, il comando termina con errore prima di interrogare qualsiasi modello.
- `stdout` contiene solo il risultato (JSON, testo leggibile o Markdown); tentativi e passaggi di fallback sono annunciati su `stderr`.

### Gestione e aggiornamento automatico dei modelli

```powershell
ai-router models
ai-router models --json
ai-router models refresh
ai-router models set antigravity default gemini-helium
ai-router models set antigravity capable-fallback claude-opus-5-5
ai-router models set antigravity classifier gemini-helium
ai-router models ack <famiglia>
```

- Con `[models] auto_update = true` (predefinito), `route`, `run` e `status` consultano la cache `~/.ai-router/models.json` e interrogano il catalogo delle CLI attive e installate che lo supportano (`agy models` per `antigravity`, timeout 20 s) ogni `refresh_hours` ore (predefinito `12`).
- Se nel catalogo esiste una versione più recente della stessa famiglia, il modello viene aggiornato automaticamente senza cambiare famiglia; se un modello e la sua famiglia spariscono dal catalogo, viene usato il modello risolto della fascia `default` se presente nel catalogo.
- Anche i modelli di riserva seguono l'aggiornamento alla versione più recente della stessa famiglia (e vengono saltati se assenti dal catalogo); `ai-router models` li mostra nella riga `Riserva:`.
- Le famiglie nuove (non presenti in `known_families` né confermate) vengono segnalate su `stderr` e nel JSON di `route` (`model_updates` e `new_models`), senza essere adottate automaticamente; usa `ai-router models ack <famiglia>` per non riceverne più la segnalazione.
- Se la lettura del catalogo fallisce, viene mantenuta la cache precedente senza riprovare per 15 minuti. Con `auto_update = false` non avviene alcuna lettura né sostituzione.
- `models set` salva la modifica in `~/.ai-router/config.toml` (o nel file passato con `--config`) in modo atomico preservando il resto del file e i fine riga (`CRLF`/`LF`), rifiutando modelli non presenti nel catalogo per le CLI che lo espongono.

### Stato, quota e attivazione/disattivazione CLI

```powershell
ai-router status
ai-router disable codex
ai-router enable codex
```

`status` legge la quota di `agy` tramite `agy usage --output-format json` (una sola volta per esecuzione, timeout 20 s). Per `claude-code` e `codex` indica che la quota non è leggibile localmente.

`enable` e `disable` senza `--config` creano `~/.ai-router/config.toml` se manca (con la sola sezione necessaria, senza modificare il file predefinito del pacchetto) e salvano in modo atomico preservando byte per byte il resto del file e i fine riga (`CRLF`/`LF`).

## Configurazione

Ordine di ricerca della configurazione:

1. `--config <percorso>`
2. variabile d'ambiente `AI_ROUTER_CONFIG`
3. `~/.ai-router/config.toml`
4. predefinito del pacchetto (`ai_router/default_config.toml`)

La directory corrente non viene cercata per evitare configurazioni locali non attendibili. Il file utente viene fuso per sezione e per campo con `ai_router/default_config.toml`, quindi può contenere solo le differenze.

- `[general]`: `default_cwd`, `log_path` (se relativo è risolto in `~/.ai-router/`), `prompt_preview_chars`, `log_prompt` (predefinito `false`).
- `[classifier]`: `mode` (`"auto"` o `"rules"`), `provider_timeout_seconds` (`45`), `providers`, soglie e `[classifier.rules]`.
- `[routing]`: priorità CLI per categoria, `review_mode`, `safe_write_fallback_patterns`.
- `[models]`: `auto_update` (predefinito `true`), `refresh_hours` (`12`, `> 0`), `known_families`.
- `[planning]`: `clis` (ordine di preferenza, predefinito `["antigravity", "claude-code", "codex"]`), `brief_effort` (`"medium"`), `plan_effort` (`"high"`), `max_questions` (`5`, `1..10`), `timeout_seconds` (`900`, `> 0`).
- `[clis.<nome>]`: `enabled`, `executable`, modelli per fascia, `effort_supported`, `timeout_seconds` (predefinito `3600`, `0` = nessun limite) e `min_quota_fraction` (`0.05` per `agy`).
- `[clis.antigravity.quota_thresholds]`: soglie di quota per tipo di compito, solo per Antigravity.
  - Chiavi: `<famiglia>` (es. `neon`), `<famiglia>+<effort>` (es. `neon+high`) e `*+<effort>` (es. `"*+high"`).
  - Precedenza: famiglia+effort > famiglia > `*+effort` > `min_quota_fraction`. La soglia non scende mai sotto `min_quota_fraction`.
  - La famiglia è il nome del modello senza versione (`neon`, `helium`, `claude-opus`, `claude-sonnet`): una regola per `neon` vale anche per le versioni future.
  - Valori predefiniti: `neon = 0.10`, `claude-opus = 0.10`, `"*+high"`, `"*+xhigh"` e `"*+max"` = `0.10`, `min_quota_fraction = 0.05`.
  - Esempio per alzare la soglia dei compiti Neon con effort alto al 15%:

    ```toml
    [clis.antigravity.quota_thresholds]
    "neon+high" = 0.15
    ```

## Registro decisioni

Ogni decisione (`route`, `run`, `brief` e `plan`, salvo `--no-log`) viene salvata in JSONL in `~/.ai-router/logs/decisions.jsonl`. Con `log_prompt = false` registra solo `prompt_length`; con `log_prompt = true` salva anche `prompt_preview` troncato e oscurato per token, JWT, chiavi, URL con password e blocchi `PRIVATE KEY`. Un errore di scrittura produce un avviso su `stderr` senza bloccare il comando.

## Come aggiungere una nuova CLI

L'architettura separa `Router` (`ai_router/router.py`) dagli adattatori concreti tramite `AdapterRegistry` (`ai_router/registry.py`):

1. Crea un adattatore in `ai_router/adapters/<nuova_cli>.py` che eredita da `CliAdapter` (`ai_router/adapters/base.py`) e implementa `build_command(...) -> Invocation`.
2. Registra la factory in `DEFAULT_ADAPTER_FACTORIES` dentro `ai_router/registry.py`.
3. Aggiungi `[clis.<nuova_cli>]` in `ai_router/default_config.toml` (o in `~/.ai-router/config.toml`).

## Licenza

Questo progetto è distribuito con licenza MIT. Vedi il file [LICENSE](LICENSE) per il testo completo.

## Sostieni il progetto

AI CLI Router è gratuito. Se ti è utile, puoi [offrirmi un caffè su Ko-fi](https://ko-fi.com/zerardo89). ☕
