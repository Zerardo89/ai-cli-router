# AI CLI Router — specifica

## Obiettivo
Uno strumento da riga di comando che, per ogni richiesta, sceglie automaticamente **quale CLI usare, quale modello e quale effort**, e lancia il comando. Le CLI sono **selezionabili**: l'utente può disattivarne una o due senza modificare il codice.

## CLI iniziali
1. **claude-code** (Claude Code): coordinamento, revisione, analisi.
2. **codex** (Codex CLI, OpenAI): compiti generali alternativi.
3. **antigravity** (`agy`, Antigravity CLI): scrittura del codice (regola del progetto: il codice lo scrive Antigravity).

Il progetto deve essere **estendibile**: aggiungere una nuova CLI (es. Gemini CLI) significa aggiungere un solo file adattatore e una voce nel registro, senza toccare il router.

## Requisiti funzionali
- **Selezione CLI attive**: file di configurazione `config/ai-router.toml` con una sezione per CLI e il campo `enabled = true|false`. Il comando `ai-router enable <cli>` / `ai-router disable <cli>` modifica solo quel campo. Una CLI disattivata non viene mai scelta, nemmeno come fallback.
- **Scelta automatica** (nessuna domanda all'utente): un classificatore basato su regole deterministiche analizza il prompt e il contesto (lunghezza, parole chiave di rischio come schema, sicurezza, autenticazione, multi-tenant, logica di business, numero di file coinvolti, richiesta di sola lettura o di scrittura) e produce una `Route(cli, model, effort, motivo)`.
  - Richiesta di sola lettura o domanda semplice: modello economico, effort basso.
  - Scrittura di codice: CLI `antigravity`, modello predefinito `gemini-4-hydrogen`, effort medio.
  - Compito critico (schema, sicurezza, logica di business, isolamento): modello più capace, effort alto.
  - Revisione: `gemini-4-neon` in sola lettura, oppure `claude-code` secondo configurazione.
  - Le soglie e le parole chiave stanno nel file di configurazione, non nel codice.
- **Fallback**: se la CLI scelta non è installata o è esaurita (quota), il router passa alla successiva tra quelle attive e lo registra nel motivo.
- **Modalità**:
  - `ai-router route "<prompt>"` mostra la decisione senza eseguire (dry-run, predefinita per test);
  - `ai-router run "<prompt>"` esegue il comando scelto;
  - `ai-router status` mostra CLI attive, versioni trovate e quota dove disponibile.
- **Registro decisioni**: ogni decisione è scritta in un file jsonl (prompt troncato, CLI, modello, effort, motivo). Mai credenziali, mai chiavi, mai variabili d'ambiente.

## Requisiti tecnici
- Python 3.11+, solo libreria standard. Nessuna dipendenza esterna non necessaria.
- Windows come piattaforma principale: nessuna finestra nera (usare `CREATE_NO_WINDOW`), impostare `AGY_CLI_DISABLE_AUTO_UPDATE=true` quando si lancia `agy`.
- **Vietato** usare `--dangerously-skip-permissions` o equivalenti. Non passare segreti nel prompt o nei comandi.
- I flag delle CLI (es. `-p`, `--model`, `--effort`, `--profile`, `-c`) vanno **verificati** con `--help` sulla versione installata prima di scriverli nell'adattatore. Non indovinarli: se un flag non esiste, la CLI va marcata come "non supportata per effort" e il router ripiega sul modello.
- Ogni adattatore espone: `id`, `is_available()`, `supported_models`, `supported_efforts`, `build_command(prompt, model, effort, cwd) -> list[str]`. La costruzione del comando è pura (nessuna esecuzione) e testabile.

## Struttura attesa
```
ai_router/
  __init__.py
  cli.py            # comandi: route, run, status, enable, disable
  config.py         # lettura di config/ai-router.toml
  classifier.py     # regole: prompt + contesto -> Requisiti
  router.py         # Requisiti + CLI attive -> Route (con fallback)
  registry.py       # elenco adattatori disponibili
  log.py            # registro decisioni jsonl
  adapters/
    base.py
    claude_code.py
    codex.py
    antigravity.py
config/ai-router.toml
tests/
docs/SPEC.md
pyproject.toml
README.md
```

## Criteri di accettazione
1. `ai-router disable codex` seguito da `ai-router route "..."` non sceglie mai `codex`, neanche come fallback.
2. Stesso prompt e stessa configurazione danno sempre la stessa Route (deterministico).
3. Un prompt di scrittura codice produce `antigravity`; una domanda di sola lettura produce un modello economico.
4. Con tutte le CLI disattivate, il router termina con errore chiaro e codice di uscita diverso da zero.
5. Aggiungere un adattatore fittizio nel registro non richiede modifiche a `router.py`.
6. Test pytest per classificatore, router (incluso fallback e disattivazione), e costruzione dei comandi di ogni adattatore. I test non lanciano le CLI reali.
7. `ruff` e `mypy` puliti.
8. `README.md` con istruzioni di installazione, uso e come aggiungere una CLI.

## Fuori scope (per ora)
- Classificatore basato su un modello linguistico (si valuterà in seguito; l'interfaccia deve permetterlo).
- Esecuzione parallela di più CLI.
- Interfaccia grafica.
- Commit e push: li decide l'utente a fine lavoro.
