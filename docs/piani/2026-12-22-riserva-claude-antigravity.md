# Riserva con i modelli Claude di Antigravity quando finisce la quota Gemini

Generato da claude-code / opus / high il 2026-12-22. Approvato e completato il 2026-12-22.

## Obiettivo

Quando la quota Gemini di Antigravity è esaurita, ai-router deve usare i modelli Claude inclusi nell'abbonamento Antigravity (claude-sonnet-5-5 e claude-opus-5-5, quota separata con bucket '3p-') prima di passare alla CLI successiva (claude-code). La riserva è attiva nella configurazione predefinita, viene saltata in automatico se il modello non compare in 'agy models' e non richiede modifiche alle configurazioni utente esistenti.

## Richiesta originale

> Obiettivo: fare in modo che ai-cli-router usi i modelli Claude inclusi nell'abbonamento Antigravity (claude-sonnet-5-5 e claude-opus-5-5, quota separata 'Claude and GPT models': 3p-weekly e 3p-5h) come riserva quando la quota Gemini di Antigravity è esaurita, prima di passare alla CLI successiva (claude-code, che consuma l'abbonamento Claude dell'utente). Per chi: l'utente e gli altri utenti del repository pubblico (MIT): la riserva è attiva nella configurazione predefinita e salta automaticamente i modelli che non compaiono in 'agy models'. Cosa deve fare: (1) in [clis.antigravity] una riserva configurabile per fascia (economica, predefinita, capace, revisione), predefinita claude-sonnet-5-5 per economica e predefinita, claude-opus-5-5 per capace e revisione; (2) quando AntigravityAdapter.is_quota_exhausted(modello principale) è vero, usare il modello di riserva se la sua quota (prefisso '3p-') non è esaurita, altrimenti passare alla CLI successiva come oggi; (3) indicare nel 'motivo' della Route e nel log che è stata usata la riserva e perché; (4) i modelli di riserva seguono l'aggiornamento automatico alla versione più recente della stessa famiglia; (5) aggiornare ai-router setup, ai-router models set, README italiano e inglese e i test. Limiti: i modelli Gemini restano gemini-helium e gemini-4-neon; nessun cambio a claude-code e codex; Codex resta disattivato; la configurazione esistente degli utenti continua a funzionare senza modifiche; l'effort viene limitato ai livelli supportati dal modello (i Claude non hanno xhigh).

## Risposte ricevute

- **Quando vuoi che il router usi i modelli Claude inclusi in Antigravity?**: Come riserva: quando finisce la quota Gemini, prima di passare al tuo abbonamento Claude
- **Vuoi usare anche i modelli Gemini che oggi restano fermi (hydrogen, carbon, pro-orchestrator)?**: No, restano gemini-helium e gemini-4-neon: si aggiungono solo i modelli Claude di Antigravity
- **Nella configurazione predefinita del repository pubblico, la riserva con i modelli Claude di Antigravity deve essere già attiva?**: Attiva per tutti, con salto automatico se il modello non compare in 'agy models'

## Requisiti

- In [clis.antigravity] quattro nuove chiavi piatte: cheap_fallback_model, default_fallback_model, capable_fallback_model, review_fallback_model. Valori predefiniti: claude-sonnet-5-5 per economica e predefinita, claude-opus-5-5 per capace e revisione.
- Nel dataclass CliConfig le nuove chiavi valgono "" (nessuna riserva) quando mancano. claude-code e codex restano senza riserva e il loro comportamento non cambia.
- Le configurazioni utente esistenti ricevono la riserva in automatico tramite la fusione con default_config.toml. Un utente può disattivarla scrivendo "" nella chiave.
- Nel Router, se AntigravityAdapter.is_quota_exhausted(modello principale) è vero ed esiste una riserva per quella fascia, si controlla is_quota_exhausted(riserva), che legge i bucket '3p-'. Se la riserva ha quota si usa la riserva, altrimenti si passa alla CLI successiva come oggi.
- Il campo motivo della Route indica la riserva e il perché, ad esempio 'riserva=claude-sonnet-5-5 (quota gemini esaurita)'. Se sono esaurite entrambe le quote, lo salto viene annotato come 'antigravity (quote gemini e 3p esaurite)'.
- Quando si usa la riserva, fallback_used vale true. Il registro decisioni e la riga '[ai-router] Tentativo' di run riportano il motivo senza cambiare lo schema del log.
- L'effort riportato nella Route viene limitato ai livelli supportati dal modello: per i modelli claude-* di Antigravity xhigh diventa high, con una nota nel motivo. Il comando costruito da build_command usa lo stesso valore.
- I modelli di riserva seguono l'aggiornamento automatico alla versione più recente della stessa famiglia (claude-sonnet, claude-opus).
- Con un catalogo noto e non vuoto, una riserva che non compare in 'agy models' diventa "" e quindi viene saltata. Non si deve mai ripiegare sul modello Gemini predefinito.
- 'ai-router models set antigravity <fascia>-fallback <modello>' salva la riserva con lo stesso controllo sul catalogo già usato per le fasce. 'ai-router models' mostra le riserve risolte.
- 'ai-router setup' indica nel riepilogo quali modelli di riserva sono presenti nel catalogo di agy e quali verranno saltati, senza consumare quota.
- brief e plan passano dallo stesso Router, quindi usano anche loro la riserva quando la quota Gemini è esaurita.
- README.md e README.en.md descrivono la riserva e riportano i modelli di riserva nelle tabelle. I test esistenti restano verdi e se ne aggiungono di nuovi per ogni comportamento.

## Fuori ambito

- Modifiche agli adattatori claude-code e codex. Codex resta disattivato.
- Uso dei modelli Gemini oggi non usati (hydrogen, carbon, pro-orchestrator): restano gemini-helium e gemini-4-neon.
- Riserva per il provider del classificatore, che resta gemini-helium anche a quota esaurita.
- Passaggio alla riserva dopo un errore di quota ricevuto durante l'esecuzione: la riserva si attiva solo con il controllo preventivo della quota, mentre gli errori in esecuzione proseguono verso la CLI successiva come oggi.
- Prova reale dei modelli Claude durante setup, che consumerebbe la quota 3p.
- Modifiche al progetto antigravity-flow.
- Nuovi valori speciali (ad esempio 'none') in models set per disattivare la riserva: basta "" nel file di configurazione.

## Scelte tecniche

- **Chiavi piatte <fascia>_fallback_model dentro [clis.antigravity] e non una sottotabella**: _set_cli_field in config.py riscrive solo righe piatte della sezione [clis.<id>]: con chiavi piatte models set funziona senza nuovo codice di scrittura TOML.
- **Valore predefinito "" nel dataclass e valori Claude solo nella sezione antigravity di default_config.toml**: claude-code e codex non cambiano. Gli utenti esistenti ereditano la riserva tramite _deep_merge_dicts senza toccare il proprio file.
- **Controllo 'presente in agy models' dentro resolve_models (models.py), con una regola dedicata alla riserva**: Il Router non conosce il catalogo. _resolve_single_model ripiega sul modello predefinito (gemini-helium, quello esaurito), quindi per la riserva serve una regola propria: versione più nuova della stessa famiglia, altrimenti tenerla se presente, altrimenti "" se il catalogo è noto, altrimenti lasciarla invariata.
- **Riusare AntigravityAdapter.is_quota_exhausted(model) per la riserva**: Associa già i modelli non gemini ai bucket '3p-': non serve nuovo codice per leggere la quota.
- **Nuovo metodo normalize_effort(model, effort) in CliAdapter, che di base restituisce l'effort invariato, sovrascritto in AntigravityAdapter**: antigravity-flow legge l'effort dall'output JSON di route, quindi il valore limitato deve essere già nella Route e non solo in build_command.
- **Aggiungere i modelli di riserva a supported_models in registry._models_from_config e in cli._sync_injected_registry_models**: L'adattatore e il registro iniettato nei test restano coerenti con i modelli effettivamente usabili.
- **Nessuna modifica allo schema del log**: log.py registra già route.motivo e fallback_used: basta che il motivo contenga la riserva.

## Ipotesi

- In 'agy models' i modelli si chiamano esattamente claude-sonnet-5-5 e claude-opus-5-5, eventualmente con suffissi di effort che parse_model_catalog toglie.
- In 'agy usage --output-format json' i bucket dei modelli Claude/GPT hanno prefisso '3p-' (3p-weekly, 3p-5h).
- I modelli Claude in agy accettano low, medium e high ma non xhigh. xhigh viene limitato a high. Il supporto di max va verificato con 'agy models' prima di fissare la tabella.
- Se il catalogo di agy non è noto (prima lettura fallita o cache assente), la riserva resta configurata. Se il modello non esiste, l'errore 'is not recognized as a known model' già presente in safe_write_fallback_patterns porta comunque a claude-code.
- Con [models] auto_update = false il controllo sul catalogo non viene eseguito e la riserva si usa così com'è configurata.
- Se agy usage non riporta bucket '3p-', is_quota_exhausted(riserva) restituisce false e la riserva viene tentata.
- claude-sonnet e claude-opus sono già in known_families, quindi non compaiono avvisi di 'nuova famiglia'.

## Rischi

- I nomi o i livelli di effort dei modelli Claude in agy potrebbero essere diversi da quelli ipotizzati: la tabella di limitazione va confermata con 'agy models'.
- La quota 3p è condivisa con i modelli GPT e ha un limite settimanale: claude-opus-5-5 per capace e revisione può esaurirla in fretta.
- antigravity-flow potrebbe non accettare modelli claude-* in start_code_task: va verificato a parte, perché è fuori da questo progetto.
- Un catalogo vecchio in cache potrebbe far saltare o tenere la riserva in modo non aggiornato fino alla rilettura successiva, che avviene ogni 12 ore.
- Il test che confronta README e default_config.toml va esteso alle nuove chiavi, altrimenti le tabelle italiana e inglese possono divergere.

## Serve l'utente

- Eseguire 'agy models' e confermare che compaiano claude-sonnet-5-5 e claude-opus-5-5, indicando quali suffissi di effort hanno (per esempio -low, -medium, -high, -max).
- Eseguire 'agy usage --output-format json' e confermare gli id dei bucket 3p (3p-weekly, 3p-5h), senza incollare dati di account.
- Facoltativo: quando la quota Gemini è davvero esaurita, lanciare 'ai-router route "prova riserva" --json' e controllare che il modello scelto sia quello di riserva.
- Decidere a fine lavoro sul commit locale e, più avanti, sul push del repository pubblico.

## Passi

### Passo 1: Nuove chiavi di riserva nella configurazione

Obiettivo: Aggiungere le quattro chiavi <fascia>_fallback_model a CliConfig, leggerle in _parse_cli_section con valore predefinito "", impostare i valori Claude solo in [clis.antigravity] di default_config.toml e rendere le chiavi scrivibili tramite _CLI_MODEL_TIERS.
File: `ai_router/config.py`, `ai_router/default_config.toml`, `tests/test_config.py`

Criteri di accettazione:
- [x] load_config() senza file utente restituisce per antigravity cheap/default_fallback_model = claude-sonnet-5-5 e capable/review_fallback_model = claude-opus-5-5.
- [x] claude-code e codex hanno le quattro chiavi di riserva uguali a "".
- [x] Un file utente che non nomina le chiavi di riserva continua a caricarsi senza errori e riceve i valori predefiniti.
- [x] Un file utente con cheap_fallback_model = "" disattiva la riserva per quella fascia.
- [x] Un valore non stringa nelle nuove chiavi produce ConfigError.
- [x] set_cli_model(..., 'cheap-fallback', 'x') scrive cheap_fallback_model preservando il resto del file.

Verifiche:
- [x] python -m pytest tests/test_config.py -q
- [x] python -m ruff check ai_router tests
- [x] python -m mypy ai_router

### Passo 2: Aggiornamento automatico e salto delle riserve assenti dal catalogo

Obiettivo: In resolve_models risolvere anche le riserve con una regola dedicata: versione più nuova della stessa famiglia, altrimenti tenerla se presente nel catalogo, altrimenti "" con catalogo non vuoto, altrimenti lasciarla invariata. Annotare in updates le sostituzioni e i salti. Allineare supported_models in registry e in _sync_injected_registry_models.
File: `ai_router/models.py`, `ai_router/registry.py`, `ai_router/cli.py`, `tests/test_models.py`
Dipende da: Passo 1

Criteri di accettazione:
- [x] Con il catalogo ['gemini-helium','gemini-4-neon','claude-sonnet-5-5','claude-opus-5-5'] le riserve restano invariate.
- [x] Con claude-sonnet-5-6 nel catalogo, la riserva economica e quella predefinita diventano claude-sonnet-5-6 e updates contiene la sostituzione.
- [x] Con un catalogo non vuoto senza modelli claude-*, le quattro riserve diventano "" e non diventano mai gemini-helium.
- [x] Senza catalogo per antigravity le riserve restano quelle configurate.
- [x] Con auto_update = false le riserve non vengono toccate.
- [x] L'adattatore Antigravity creato dal registro include i modelli di riserva in supported_models, e il test sul registro iniettato resta coerente.

Verifiche:
- [x] python -m pytest tests/test_models.py tests/test_cli_and_log.py -q
- [x] python -m ruff check ai_router tests
- [x] python -m mypy ai_router

### Passo 3: Limitazione dell'effort per i modelli Claude di Antigravity

Obiettivo: Aggiungere normalize_effort(model, effort) a CliAdapter, che di base restituisce l'effort invariato, e sovrascriverlo in AntigravityAdapter: per i modelli claude-* xhigh diventa high, gli altri livelli supportati restano uguali. build_command usa il valore limitato.
File: `ai_router/adapters/base.py`, `ai_router/adapters/antigravity.py`, `tests/test_adapters.py`

Criteri di accettazione:
- [x] AntigravityAdapter.normalize_effort('claude-opus-5-5', 'xhigh') restituisce 'high'.
- [x] normalize_effort('gemini-4-neon', 'xhigh') restituisce 'xhigh'.
- [x] build_command con modello claude-opus-5-5 ed effort xhigh produce '--effort high'.
- [x] Gli adattatori claude-code e codex restituiscono l'effort invariato.

Verifiche:
- [x] python -m pytest tests/test_adapters.py -q
- [x] python -m ruff check ai_router tests
- [x] python -m mypy ai_router

### Passo 4: Scelta della riserva nel Router

Obiettivo: In Router.select_routes_for_requirements, nel punto del controllo is_quota_exhausted(model), usare la riserva della fascia quando il modello principale è esaurito e la riserva ha quota 3p. La Route riporta l'effort già limitato, un motivo con 'riserva=<modello> (quota gemini esaurita)' e fallback_used = true. Se manca la riserva o anche la quota 3p è finita, si salta alla CLI successiva come oggi, con un motivo esplicito.
File: `ai_router/router.py`, `tests/test_router.py`
Dipende da: Passo 1, Passo 3

Criteri di accettazione:
- [x] Con quota gemini esaurita e 3p disponibile, il task di scrittura economica restituisce cli=antigravity e model=claude-sonnet-5-5, il motivo contiene 'riserva=claude-sonnet-5-5' e fallback_used è true.
- [x] Con la fascia capable e effort xhigh la Route ha model=claude-opus-5-5, effort=high e una nota sulla limitazione nel motivo.
- [x] Con quote gemini e 3p esaurite la prima Route è claude-code e il motivo contiene 'antigravity (quote gemini e 3p esaurite)'.
- [x] Con la riserva "" e quota gemini esaurita il comportamento è identico a oggi (salto a claude-code con 'quota esaurita').
- [x] Con quota gemini disponibile la scelta è identica a oggi.
- [x] Il registro decisioni (try_log_decision) salva il motivo con la riserva, e la riga '[ai-router] Tentativo' di run lo mostra.
- [x] brief e plan, che usano lo stesso Router, scelgono la riserva nelle stesse condizioni (un test con un adattatore finto).

Verifiche:
- [x] python -m pytest tests/test_router.py tests/test_cli_and_log.py tests/test_planner.py -q
- [x] python -m ruff check ai_router tests
- [x] python -m mypy ai_router

### Passo 5: Comandi models set e models per le riserve

Obiettivo: Aggiungere a 'ai-router models set' i ruoli cheap-fallback, default-fallback, capable-fallback e review-fallback, con lo stesso controllo sul catalogo delle fasce. Mostrare le riserve risolte nell'output di 'ai-router models', sia testuale sia JSON.
File: `ai_router/cli.py`, `tests/test_cli_and_log.py`
Dipende da: Passo 1, Passo 2

Criteri di accettazione:
- [x] 'ai-router models set antigravity capable-fallback claude-opus-5-5' scrive capable_fallback_model in ~/.ai-router/config.toml (o nel file passato con --config) preservando il resto.
- [x] Un modello non presente nel catalogo viene rifiutato con il messaggio già usato per le fasce.
- [x] 'ai-router models --json' contiene per antigravity i campi cheap_fallback, default_fallback, capable_fallback e review_fallback, vuoti per claude-code e codex.
- [x] L'output testuale di 'ai-router models' mostra una riga 'riserva:' per antigravity.

Verifiche:
- [x] python -m pytest tests/test_cli_and_log.py -q
- [x] python -m ruff check ai_router tests
- [x] python -m mypy ai_router

### Passo 6: Riepilogo nel setup e documentazione

Obiettivo: In 'ai-router setup' stampare nel riepilogo, per Antigravity collegata e installata, i modelli di riserva presenti nel catalogo letto con adapter.list_models() e quelli che verranno saltati, senza prove che consumano quota. Aggiornare README.md e README.en.md con la spiegazione della riserva, le tabelle con i modelli di riserva e l'esempio di models set. Estendere test_public_docs alle chiavi *_fallback_model.
File: `ai_router/setup_wizard.py`, `tests/test_setup_wizard.py`, `README.md`, `README.en.md`, `tests/test_public_docs.py`
Dipende da: Passo 1, Passo 2, Passo 4, Passo 5

Criteri di accettazione:
- [x] Con un catalogo finto che contiene i due modelli Claude, il riepilogo del setup mostra 'Riserva Antigravity:' con i modelli disponibili.
- [x] Con un catalogo senza modelli Claude il riepilogo indica che la riserva verrà saltata. Se il catalogo non è leggibile lo dice, senza errori.
- [x] Il setup non lancia prove sui modelli Claude.
- [x] I due README spiegano quando si attiva la riserva, come disattivarla ("" nella chiave) e il limite di effort, e le tabelle contengono claude-sonnet-5-5 e claude-opus-5-5.
- [x] test_readmes_model_tables_contain_default_config_models controlla anche le chiavi *_fallback_model.
- [x] L'intera suite di test è verde.

Verifiche:
- [x] python -m pytest -q
- [x] python -m ruff check ai_router tests
- [x] python -m mypy ai_router
- [x] Prova manuale: 'ai-router setup --clis antigravity --skip-test' e controllo della riga sulla riserva nel riepilogo
- [x] Prova manuale: 'ai-router models' e controllo delle riserve mostrate per antigravity
