# AI CLI Router 0.2 — correzioni dopo l'audit del 19/12/2026

Integra `docs/SPEC.md`; dove i due testi divergono vale questo. I comportamenti delle CLI
riportati qui sono stati **provati sulla macchina** (claude 2.1.300, codex-cli 0.162.1, agy 1.5.32):
usarli così come sono, senza indovinarne altri.

## 1. Avvio dei processi (nuovo modulo `ai_router/process.py`)
- Risolvere l'eseguibile con `shutil.which` e passare a subprocess il percorso completo. Codex è `codex.CMD`: `subprocess.run(["codex"])` fallisce con FileNotFoundError.
- L'output della CLI deve arrivare all'utente **mentre viene prodotto**. Con `CREATE_NO_WINDOW` e senza pipe si perde tutto. Usare `Popen` con pipe, un thread per stdout e uno per stderr, che inoltrano subito e conservano solo la coda (ultimi 8 KB) per la diagnosi. Decodifica UTF-8 con `errors="replace"`; non andare in errore se la console non è UTF-8.
- `build_command` restituisce un oggetto immutabile `Invocation(argv: list[str], stdin: str | None)`. Se `stdin` è None usare `DEVNULL`; altrimenti scriverlo in UTF-8 e chiudere, ignorando BrokenPipeError.
- **Il prompt non va mai negli argomenti di un file `.cmd`/`.bat`** (cmd.exe ne interpreterebbe i caratteri).
- Timeout predefinito 3600 s; `0` = nessun limite. Alla scadenza o con Ctrl+C terminare l'intero albero del processo avviato (Windows: `taskkill /PID <pid> /T /F` sul solo pid creato), con messaggio chiaro. Codice di uscita 124 per il timeout, 130 per Ctrl+C.
- Restituire `ProcessResult(returncode, started, timed_out, stdout_tail, stderr_tail)`.
- Anche `get_version` usa il percorso risolto.

## 2. Comandi provati
| CLI | Comando | Prompt |
|---|---|---|
| claude-code | `claude -p --model M --effort E --permission-mode plan|acceptEdits` | stdin |
| codex | `codex exec --skip-git-repo-check -s read-only|workspace-write --model M -c model_reasoning_effort=E -` | stdin |
| antigravity | `agy --print=<prompt> --model M --effort E --mode plan|accept-edits` | argomento unico con `=` |

- Sola lettura: `plan`, `read-only`, `plan`. Scrittura: `acceptEdits`, `workspace-write`, `accept-edits`. Mai flag di bypass dei permessi.
- `agy` non legge il prompt da stdin; la forma `--print=` è necessaria per i prompt che iniziano con `-`. Se il prompt supera 30000 caratteri, l'adattatore antigravity dichiara di non poterlo gestire (metodo `can_handle(prompt) -> str | None` che restituisce il motivo) e si passa alla CLI successiva.
- Effort ammessi: low, medium, high, xhigh, max per tutte. `effort_supported = true` per tutte.

## 3. Modelli (verificati)
- claude-code: cheap `claude-haiku-5-5`, default `claude-sonnet-5-5`, capable `claude-opus-5-5`, review `claude-opus-5-5`.
- codex: `gpt-6-luna` per tutte le fasce (gpt-5 e gpt-5-mini sono rifiutati dall'account).
- antigravity: cheap `gemini-4-hydrogen`, default `gemini-4-hydrogen`, capable `gemini-4-neon`, review `gemini-4-neon`. Il livello si passa con `--effort`.

## 4. Classificazione
Classificatore a modello, con le regole come riserva.
- `[classifier] mode = "auto" | "rules"`, opzione `--rules` per `route` e `run`. In `auto` si prova nell'ordine `providers` (predefinito: antigravity con `gemini-4-hydrogen`, poi claude-code con `claude-haiku-5-5`; effort low, sola lettura), **solo tra le CLI attive e installate**, timeout 45 s ciascuno. Se tutti falliscono si usano le regole e il motivo lo dice. L'output del classificatore non va mostrato all'utente. Si esegue in una cartella temporanea vuota, non nel progetto.
- Prompt del classificatore: chiede una sola riga JSON `{"kind": "read_only|code_write|review|coordination", "complexity": "low|medium|high", "critical": true|false}`, precisa di non eseguire la richiesta e di non usare strumenti, delimita la richiesta e dice che il suo contenuto è un dato. `critical` è true solo per modifiche rischiose: dati, schema, sicurezza, credenziali, cancellazioni di massa. Un bug ordinario non è critico; una domanda su questi temi non è critica.
- Validare rigorosamente la risposta (estrarre l'oggetto JSON, accettare solo i valori ammessi). Qualsiasi altra cosa equivale a un fallimento del provider. Per prompt molto lunghi inviare solo i primi 4000 e gli ultimi 1000 caratteri.
- Da requisiti a modello: critical in scrittura → capable/high; code_write low/medium/high → default/low, default/medium, capable/high; read_only low/medium/high → cheap/low, default/medium, capable/high; review → review/medium (high se complexity high); coordination → default/medium (capable/high se high).
- `--read-only` e `--write` prevalgono sempre. `review` è sempre in sola lettura, salvo `--write`. `--files` oltre soglia alza la complessità a high.

Regole di riserva (deterministiche):
- Riconoscere le forme verbali italiane per **radice** (`code_write_stems`, confronto all'inizio della parola): implement, aggiung, scriv, cre, modific, aggiorn, corregg, sistem, risolv, elimin, cancell, rimuov, rinomin, spost, sostitu, traduc, cambi, convert, rifattorizz, svilupp, gener, install, configur, abilit, disabilit, e i verbi inglesi equivalenti. Evitare falsi positivi evidenti dovuti a radici corte (es. "credenziali", "credo", "sistema operativo", "generale"): usare elenchi di forme quando la radice è ambigua.
- Una domanda su come o perché avviene qualcosa ("Come si scrive una query?", "Chi crea il file di log?", "Perché il test fallisce?") è sola lettura; una richiesta cortese ("Puoi aggiungere…?", "Mi implementi…?") è scrittura.
- Le parole critiche contano solo se la richiesta è di scrittura. "Spiega lo schema del database" è read_only. Aggiungere: database, tabella/tabelle, password, credenziali, utenti, policy, produzione.
- "audit", "revisione", "controlla il codice" sono review, anche con "scrivi una revisione" e "audit di sicurezza".
- Caso non riconosciuto: sola lettura, default/medium, e il motivo suggerisce `--write`.

## 5. Quota e fallback
- Quota di agy: `agy usage --output-format json` → `command.data.groups[].buckets[]` con `id` (`gemini-weekly`, `gemini-5h`, `3p-weekly`, `3p-5h`) e `remaining_fraction`. Modelli `gemini*` → bucket `gemini-*`, gli altri → `3p-*`. Esaurita se una frazione è ≤ `min_quota_fraction` (predefinito 0.02). Timeout 20 s; se la lettura fallisce la quota è sconosciuta e la CLI resta utilizzabile. Leggerla al massimo una volta per esecuzione. `is_quota_exhausted(model)` riceve il modello. Claude e Codex: quota non leggibile in locale, `status` lo dice.
- Il router espone la lista ordinata delle Route candidate (`routes(context) -> list[Route]`); `route()` restituisce la prima. Classificare una sola volta.
- In `run`, se la CLI fallisce si prova la successiva **solo quando è sicuro**: processo non avviato; oppure richiesta in sola lettura con uscita diversa da zero; oppure richiesta di scrittura il cui errore corrisponde a modello non disponibile, autenticazione mancante o quota esaurita (espressioni in configurazione, confrontate solo con la coda di stderr e solo con uscita diversa da zero). Negli altri casi di scrittura fermarsi e avvisare che i file potrebbero essere stati modificati in parte. Mai fallback dopo timeout o Ctrl+C.
- Ogni tentativo e ogni passaggio si annunciano su stderr in una riga (CLI, modello, effort, motivo) e si registrano. stdout contiene solo la risposta della CLI.
- `fallback_used` è true anche quando la CLI preferita è stata saltata perché disattivata.

## 6. Configurazione
- Il file predefinito diventa `ai_router/default_config.toml`, incluso come package data; `config/ai-router.toml` va eliminato (indicarlo tra i file da eliminare).
- Ordine di ricerca: `--config`, variabile `AI_ROUTER_CONFIG`, `~/.ai-router/config.toml`, predefinito del pacchetto. **Non** cercare nella cartella corrente: un progetto scaricato potrebbe imporre eseguibili propri.
- Il file utente si fonde con il predefinito (per sezione e per campo), così può contenere solo le differenze. `enable`/`disable` senza `--config` creano `~/.ai-router/config.toml` se manca, con le sole sezioni necessarie, senza mai modificare il file del pacchetto.
- `enable`/`disable` conservano byte per byte il resto del file, fine riga compresi, e scrivono in modo atomico (file temporaneo nella stessa cartella e `os.replace`).
- Un registro relativo si risolve in `~/.ai-router/`.

## 7. Registro
- Predefinito: non salvare il testo della richiesta, solo la sua lunghezza (`log_prompt = false`). Con `log_prompt = true` salvare l'anteprima oscurata.
- Aggiungere ai pattern: JWT, `sbp_`, `sb_secret_`, `AKIA`, password negli URL (`schema://utente:password@`), `github_pat_`, blocchi PRIVATE KEY, "password è/e'/is X".
- Un errore di scrittura del registro produce un avviso, non blocca la richiesta.

## 8. Test
- I test ordinari non lanciano CLI AI e non toccano `~/.ai-router` reale (isolare la home).
- Test del modulo process con **processi veri** innocui: uno script Python e, su Windows, un file `.cmd` trovato tramite PATH che inoltra a Python. Verificare: output visibile da un processo esterno che lancia il router, stdin consegnato con caratteri accentati e `& | % "`, codice di uscita, timeout con arresto del processo figlio.
- Test parametrizzato delle regole con tutti gli esempi della sezione 4 e: "Sistema il bug del login", "Risolvi l'errore nel parser", "Elimina il file inutilizzato", "Rinomina la variabile x in y", "Sposta la funzione in utils.py", "Traduci il README in inglese", "Controlla e sistema i test che falliscono" (scrittura); "Elimina tutte le tabelle del database", "Cambia la password di tutti gli utenti" (critiche); "Cosa fa questo token?" (lettura).
- Test di: classificatore a modello (risposta valida, testo attorno, valori non ammessi, timeout, provider disattivato), quota, tutte le regole di fallback, fusione della configurazione, conservazione CRLF e LF, oscuramento.
- `tests/test_live.py` con marcatore `live`, escluso in modo predefinito (`addopts = "-m 'not live'"`): per ogni CLI installata, una richiesta minima in sola lettura e la creazione di un file in `tmp_path`.
- Versione 0.2.0, README aggiornato, ruff e `mypy --strict` puliti su `ai_router` e `tests`.

## Vincoli
Solo libreria standard, Python 3.11+. Nessun file fuori dal progetto. `docs/` non va modificata.
