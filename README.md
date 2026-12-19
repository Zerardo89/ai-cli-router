# AI CLI Router 0.4

Strumento da riga di comando (Python 3.11+, sola libreria standard) che classifica ogni richiesta e sceglie **quale CLI AI usare, quale modello e quale livello di effort**, avviando il comando in streaming con aggiornamento automatico dei modelli, fallback sicuro e registro JSONL delle decisioni.

## CLI supportate

1. **claude-code** (`claude`): `claude-haiku-5-5` (cheap, esplicito), `sonnet` (default), `opus` (capable/review).
2. **codex** (`codex`): `gpt-6-luna` (prompt inviato su `stdin` tramite `-`, sicuro con `codex.CMD`).
3. **antigravity** (`agy`): `gemini-helium` (cheap/default e classificatore), `gemini-4-neon` (capable/review), fino a 30000 caratteri via `--print=`.

Tutte e tre le CLI supportano `--effort` / `model_reasoning_effort` con valori `low`, `medium`, `high`, `xhigh`, `max` e modalità esplicite di sola lettura o scrittura (nessun flag di bypass permessi).

## Installazione

Richiede Python `>= 3.11`. Nessuna dipendenza runtime esterna.

```powershell
python -m pip install -e .
```

Per eseguire test e controlli statici in locale:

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

### Esecuzione reale

```powershell
ai-router run "Scrivi i test unitari per config.py"
ai-router run "Spiega il modulo process.py" --rules
```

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
ai-router models set antigravity classifier gemini-helium
ai-router models ack <famiglia>
```

- Con `[models] auto_update = true` (predefinito), `route`, `run` e `status` consultano la cache `~/.ai-router/models.json` e interrogano il catalogo delle CLI attive e installate che lo supportano (`agy models` per `antigravity`, timeout 20 s) ogni `refresh_hours` ore (predefinito `12`).
- Se nel catalogo esiste una versione più recente della stessa famiglia, il modello viene aggiornato automaticamente senza cambiare famiglia; se un modello e la sua famiglia spariscono dal catalogo, viene usato il modello risolto della fascia `default` se presente nel catalogo.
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
- `[clis.<nome>]`: `enabled`, `executable`, modelli per fascia, `effort_supported`, `timeout_seconds` (predefinito `3600`, `0` = nessun limite) e `min_quota_fraction` (`0.02` per `agy`).

## Registro decisioni

Ogni decisione (`route`, `run`, `brief` e `plan`, salvo `--no-log`) viene salvata in JSONL in `~/.ai-router/logs/decisions.jsonl`. Con `log_prompt = false` registra solo `prompt_length`; con `log_prompt = true` salva anche `prompt_preview` troncato e oscurato per token, JWT, chiavi, URL con password e blocchi `PRIVATE KEY`. Un errore di scrittura produce un avviso su `stderr` senza bloccare il comando.

## Come aggiungere una nuova CLI

L'architettura separa `Router` (`ai_router/router.py`) dagli adattatori concreti tramite `AdapterRegistry` (`ai_router/registry.py`):

1. Crea un adattatore in `ai_router/adapters/<nuova_cli>.py` che eredita da `CliAdapter` (`ai_router/adapters/base.py`) e implementa `build_command(...) -> Invocation`.
2. Registra la factory in `DEFAULT_ADAPTER_FACTORIES` dentro `ai_router/registry.py`.
3. Aggiungi `[clis.<nuova_cli>]` in `ai_router/default_config.toml` (o in `~/.ai-router/config.toml`).
