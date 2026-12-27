# Soglie di quota a due livelli per Antigravity in ai-cli-router

Generato da antigravity / gemini-4-neon / high il 2026-12-27. Da approvare prima di scrivere codice.

## Obiettivo

Introdurre soglie di quota configurabili per famiglia di modello ed effort in ai-cli-router (attive di base su Antigravity) così che, tra la soglia bassa (5% predefinito) e la soglia alta (10% predefinito), il router scenda automaticamente ai modelli economici della stessa CLI con effort al massimo medio, e passi alla riserva o alla CLI successiva solo quando anche i modelli economici scendono alla soglia bassa o sotto.

## Richiesta originale

> Soglie di quota a due livelli in ai-cli-router per Antigravity: sotto una soglia alta (predefinita 10%) il router non usa più i modelli performanti (famiglie neon e opus) né effort alto, e scende al modello economico della stessa CLI (helium, o sonnet nella riserva) con effort al massimo medio; sotto una soglia bassa (predefinita 5%) la quota è esaurita e si passa alla riserva o alla CLI successiva. Soglie configurabili per famiglia di modello ed effort, con la regola più precisa che vince, attive di base e compatibili con min_quota_fraction esistente.

## Risposte ricevute

- **Quando la quota residua è sotto la soglia prevista per quel lavoro, cosa deve fare il router?**: Quando la quota residua è al 10% o meno, il router smette di usare i modelli performanti (oggi gemini-4-neon, e nella riserva claude-opus) e scende ai modelli più economici della stessa CLI (oggi gemini-helium, nella riserva claude-sonnet) con effort medio o basso per i compiti richiesti. Fino al 5% o meno usa solo questi modelli economici; sotto il 5% la quota è considerata esaurita e si passa alla riserva o alla CLI successiva come oggi.
- **Come vuoi scrivere le regole delle soglie nella configurazione?**: Per famiglia di modello ed effort (es. neon+high), vale la regola più precisa, e deve restare valida quando esce una nuova versione della stessa famiglia.
- **Per chi installa ai-router dalla repo pubblica, le soglie diverse devono essere già attive?**: Già attive di base, con valori preimpostati e modificabili.
- **Che valori vuoi nella tua configurazione personale?**: 10% come soglia sotto cui non si usano più i modelli performanti (neon, opus) né effort alto; 5% come soglia sotto cui la quota è esaurita anche per i modelli economici.
- **Fatti noti sul codice**: AntigravityAdapter.is_quota_exhausted(model) in ai_router/adapters/antigravity.py confronta i bucket gemini-* o 3p-* con l'unico min_quota_fraction (config.py, default 0.10; nella configurazione personale dell'utente 0.05). router.py verso la riga 145 controlla la quota del modello scelto, poi della riserva (fallback models), poi passa alla CLI successiva; subito dopo normalizza l'effort (righe 159-166). Le fasce sono cheap, default, capable, review; per antigravity cheap/default = gemini-helium, capable/review = gemini-4-neon, riserva default = claude-sonnet-5-5, capable/review = claude-opus-5-5 (nella config personale capable_fallback_model = claude-sonnet-5-5). La motivazione della scelta (reason) deve dire quando si è scesi di modello per quota bassa. Test con pytest, ruff, mypy --strict; README in italiano e inglese da aggiornare.

## Requisiti

- **Correzione dell'utente (27/12): la qualità non cambia mai.** Fascia di modello ed effort di ogni compito restano quelli decisi dalle regole esistenti; la quota decide solo chi lo esegue. Quando la quota residua di Antigravity è al 10% o meno (e sopra il 5%), Antigravity accetta solo i compiti semplici (modelli economici con effort basso o medio); un compito che richiede un modello performante (famiglie neon e claude-opus) o effort high o superiore passa alla riserva della stessa CLI o alla CLI successiva con la stessa fascia ed effort, senza nessuna discesa di modello o effort.
- Quando la quota residua è al 5% o meno, la quota è considerata esaurita anche per i modelli economici e il router passa alla riserva della stessa CLI (se disponibile e sopra soglia) oppure alla CLI successiva, come nel comportamento attuale.
- Le soglie sono configurabili per famiglia di modello ed effort in TOML (es. neon+high, neon, claude-opus, *+high), con precedenza alla regola più precisa: famiglia+effort > famiglia > *+effort > min_quota_fraction.
- Il riconoscimento della famiglia ignora il numero di versione del modello (riusando parse_model_id), così una regola scritta per neon o claude-opus resta valida automaticamente quando esce una nuova versione (es. gemini-5-neon).
- Le soglie a due livelli (10% e 5%) sono attive di base nella configurazione predefinita del pacchetto (default_config.toml) e completamente modificabili in ~/.ai-router/config.toml.
- Piena compatibilità all'indietro con min_quota_fraction esistente: chi configura solo min_quota_fraction continua a vederlo rispettato come soglia minima garantita.
- Il campo motivo della decisione di routing (Route.motivo) segnala chiaramente quando una CLI o un modello di riserva è stato saltato perché la quota è sotto la soglia richiesta da quel compito (indicando la soglia).
- Aggiornare i test automatici (pytest, ruff, mypy --strict) e la documentazione nei due README (italiano e inglese).

## Fuori ambito

- Lettura locale della quota per Claude Code o Codex (non supportata dalle rispettive CLI).
- Modifica dei comandi di gestione modelli (ai-router models) o aggiunta di nuovi sottocomandi CLI per modificare le soglie.
- Modifica del comportamento del classificatore automatico a modello (ModelClassifier), che usa già gemini-helium con effort low.
- Modifica della configurazione personale locale dell'utente fuori dal repository (~/.ai-router/config.toml).

## Scelte tecniche

- **Aggiungere la tabella opzionale [clis.<id>.quota_thresholds] in CliConfig e impostare min_quota_fraction = 0.05 con le regole predefinite al 10% in [clis.antigravity.quota_thresholds]**: Si integra direttamente con la fusione ricorsiva già presente in config.py (_deep_merge_dicts), permette all'utente di sovrascrivere solo singole chiavi nel proprio config.toml e mantiene min_quota_fraction come pavimento unico e retrocompatibile.
- **Riusare parse_model_id e strip_effort_suffix da ai_router/model_ids.py per ricavare la famiglia del modello**: Garantisce coerenza con l'aggiornamento automatico dei modelli e con known_families (es. gemini-4-neon e gemini-5-neon mappano entrambi a neon; claude-opus-5-5 mappa a claude-opus) senza duplicare logica di parsing.
- **Valutare la soglia effettiva con precedenza famiglia+effort > famiglia > *+effort > min_quota_fraction e pavimento max(soglia_regola, min_quota_fraction)**: Rispetta la regola più precisa indicata dall'utente e allo stesso tempo assicura che chi ha impostato un min_quota_fraction più alto (es. 0.15) non venga mai abbassato dalle regole predefinite.
- **Mantenere il confronto <= coerente con l'attuale AntigravityAdapter.is_quota_exhausted**: La logica esistente considera esaurita una quota quando fraction <= soglia; applicare la stessa regola a 0.10 e 0.05 rende il comportamento al bordo uniforme e prevedibile (es. al 10% scatta la discesa al modello economico, al 5% la quota è esaurita).
- **Eseguire la discesa di effort e modello in Router.select_routes_for_requirements sia sul gruppo primario sia sul gruppo riserva della stessa CLI**: Il Router conosce le fasce configurate (capable/review -> default -> cheap e le rispettive riserve) mentre l'adattatore conosce i bucket e le soglie; questo separa le responsabilità e preserva il comportamento attuale quando una CLI non usa soglie differenziate.

## Ipotesi

- Le famiglie di modello usate nelle regole seguono i nomi canonici restituiti da parse_model_id e già presenti in known_families (es. neon, helium, claude-opus, claude-sonnet).
- Con quota esattamente pari alla soglia (<= 0.10 e <= 0.05) scatta il relativo vincolo, in continuità con il confronto <= già usato in AntigravityAdapter.
- Nella configurazione personale dell'utente (~/.ai-router/config.toml), dove min_quota_fraction è già 0.05, le regole di [clis.antigravity.quota_thresholds] definite in default_config.toml vengono ereditate automaticamente dalla fusione TOML senza interventi obbligatori.
- Quando la quota è bassa e il router scende di modello o riduce l'effort rispetto a quanto richiesto, fallback_used viene impostato a true così da risultare tracciabile anche nel registro decisions.jsonl.

## Rischi

- Un utente con una vecchia configurazione personale che ha impostato min_quota_fraction = 0.10 vedrà entrambe le soglie appiattite al 10% finché non rimuove quel valore o non lo abbassa a 0.05; va spiegato chiaramente nel README.
- Una chiave scritta con il nome breve opus invece della famiglia canonica claude-opus non corrisponderebbe al modello claude-opus-5-5 se non documentata bene; va chiarita la convenzione nel README e verificata nei test.
- Alcuni test esistenti usano sottoclassi personalizzate di FakeAdapter che definiscono is_quota_exhausted(self, model=None) con un solo argomento e contano le chiamate; la firma e l'invocazione nel Router devono restare retrocompatibili per non rompere questi test né eventuali adattatori esterni.

## Serve l'utente

- Dopo l'installazione o l'aggiornamento, controllare il proprio ~/.ai-router/config.toml (fuori dal repository) se si desiderano soglie diverse dal predefinito 10% / 5% o se vi era impostato un min_quota_fraction che si vuole adeguare.
- Verificare sul proprio PC con agy installato il comportamento reale tramite ai-router status e ai-router route quando la quota si trova tra il 5% e il 10%.

## Passi

### Passo 1: Configurazione e validazione delle soglie di quota

Obiettivo: Aggiungere il supporto a quota_thresholds in CliConfig, impostare i valori predefiniti a due livelli (10% e 5%) per Antigravity in default_config.toml e validare chiavi e valori in caricamento.
File: `ai_router/config.py`, `ai_router/default_config.toml`, `tests/test_config.py`

Criteri di accettazione:
- [x] CliConfig include quota_thresholds (dizionario normalizzato chiave -> float) e default_config.toml imposta per [clis.antigravity] min_quota_fraction = 0.05 e [clis.antigravity.quota_thresholds] con neon = 0.10, claude-opus = 0.10, *+high = 0.10, *+xhigh = 0.10, *+max = 0.10.
- [x] load_config accetta chiavi valide nei formati <famiglia>, <famiglia>+<effort> e *+<effort> con valori numerici tra 0.0 e 1.0, normalizzandole in minuscolo.
- [x] load_config solleva ConfigError con messaggio chiaro su tipi non validi, valori fuori da [0.0, 1.0], effort non riconosciuti o chiavi malformate.
- [x] La fusione tra default_config.toml e il file utente preserva le soglie predefinite non sovrascritte e permette di personalizzare singole chiavi o aggiungere regole più precise come neon+high.

Verifiche:
- [x] pytest tests/test_config.py
- [x] ruff check .
- [x] mypy --strict ai_router tests

### Passo 2: Risoluzione delle soglie per famiglia ed effort in AntigravityAdapter

Obiettivo: Implementare la risoluzione della soglia più specifica per coppia (modello, effort), collegarla a AntigravityAdapter tramite il registro e mantenere la compatibilità di CliAdapter.
File: `ai_router/adapters/base.py`, `ai_router/adapters/antigravity.py`, `ai_router/registry.py`, `tests/test_adapters.py`
Dipende da: Passo 1

Criteri di accettazione:
- [x] Una funzione dedicata risolve la soglia con precedenza famiglia+effort > famiglia > *+effort > min_quota_fraction, applicando max(soglia_regola, min_quota_fraction) come pavimento.
- [x] La famiglia viene estratta con parse_model_id dopo strip_effort_suffix, quindi le regole per neon e claude-opus valgono automaticamente anche per versioni future (es. gemini-5-neon, claude-opus-6-0).
- [x] AntigravityAdapter accetta quota_thresholds, li riceve da create_default_registry in registry.py e valuta is_quota_exhausted tenendo conto sia del modello sia dell'effort (con effort opzionale per compatibilità).
- [x] Con quota al 8% su gemini-* e soglie predefinite, gemini-4-neon (qualsiasi effort) e gemini-helium con high risultano sopra soglia, mentre gemini-helium con medium o low risulta utilizzabile; al 5% o meno risulta esaurito anche gemini-helium.

Verifiche:
- [x] pytest tests/test_adapters.py
- [x] ruff check .
- [x] mypy --strict ai_router tests

### Passo 3: Scelta della CLI in base alla soglia del compito nel router

Obiettivo: Aggiornare Router.select_routes_for_requirements perché controlli la quota con modello ed effort del compito (soglia per famiglia ed effort) e, se la quota è sotto la soglia richiesta, passi alla riserva della stessa CLI o alla CLI successiva con la stessa fascia ed effort, senza mai abbassare modello o effort. Route.motivo indica la soglia che ha fatto saltare la CLI.
File: `ai_router/router.py`, `tests/conftest.py`, `tests/test_router.py`
Dipende da: Passo 2

Criteri di accettazione:
- [x] Con quota Gemini all'8%, un compito semplice (gemini-helium, effort low o medium) resta su Antigravity con lo stesso modello ed effort.
- [x] Con quota Gemini all'8%, un compito difficile (gemini-4-neon, effort high) passa alla riserva claude-opus-5-5 con effort high se la quota 3p è sopra il 10%, altrimenti alla CLI successiva con la stessa fascia; nessuna discesa di modello o effort.
- [x] Con quota Gemini al 4%, anche i compiti semplici passano alla riserva (claude-sonnet-5-5) o alla CLI successiva.
- [x] Il motivo della Route indica la CLI o la riserva saltata e la soglia richiesta (es. "quota sotto la soglia 10% per gemini-4-neon/high").
- [x] Il router passa l'effort richiesto a is_quota_exhausted in modo compatibile con adattatori che accettano solo il modello (test esistenti con FakeAdapter invariati e verdi).

Verifiche:
- [x] pytest tests/test_router.py
- [x] pytest
- [x] ruff check .
- [x] mypy --strict ai_router tests

### Passo 4: Documentazione nei README e verifica complessiva

Obiettivo: Aggiornare README.md e README.en.md con il funzionamento delle soglie a due livelli e gli esempi di configurazione, poi eseguire tutti i controlli automatici del progetto.
File: `README.md`, `README.en.md`
Dipende da: Passo 3

Criteri di accettazione:
- [x] README.md spiega in modo chiaro il comportamento predefinito su Antigravity (sotto il 10% solo compiti semplici, i difficili passano alla CLI successiva con la stessa qualità; sotto il 5% quota esaurita), la sezione [clis.antigravity.quota_thresholds], la precedenza della regola più precisa, i nomi canonici di famiglia e la compatibilità con min_quota_fraction.
- [x] README.en.md è allineato in inglese con le stesse informazioni principali e rimanda al README italiano per il dettaglio completo delle chiavi.
- [x] L'intera suite di test e i controlli statici risultano verdi senza errori né avvisi.

Verifiche:
- [x] pytest
- [x] ruff check .
- [x] mypy --strict ai_router tests
- [x] ai-router route "Correggi il controllo della password nel login" --write --files 2 --rules --json
