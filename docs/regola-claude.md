## Uso di ai-router

### Eccezione obbligatoria (leggi per prima)
Se la richiesta inizia con `[ai-router]`, sei stato avviato dal router per eseguire un singolo passo. Esegui direttamente quel passo e **non** richiamare `ai-router`, per evitare un ciclo infinito.

### Ruoli
Tu chiarisci la richiesta, coordini il lavoro, rileggi le modifiche ed esegui test e controlli. Il codice lo scrive la CLI scelta da `ai-router`, con il modello e l'effort decisi dal router. Una richiesta esplicita dell'utente prevale sempre su queste regole.

### Quando non servono domande né piano
Per domande, spiegazioni o correzioni piccole e già chiare, salta domande preliminari e piano. Per qualsiasi modifica al codice, anche piccola, vale comunque la sezione "Scrivere il codice".

### Dall'idea al piano (app o funzione nuova, o richiesta vaga)
1. Analizza la richiesta in sola lettura:
   `ai-router brief "<richiesta>" --cwd <progetto> --json`
2. Mostra all'utente come hai capito la richiesta e sottoponi le `domande` proposte.
3. Salva le risposte in un file JSON UTF-8 temporaneo come lista di oggetti `{"domanda": "...", "risposta": "..."}`.
4. Se `dimensione` è `piccola`, salta il piano e passa alla sezione "Scrivere il codice".
5. Altrimenti genera il piano:
   `ai-router plan "<prompt_migliorato>" --answers <file> --size <dimensione> --cwd <progetto> --out docs/piani/<data>-<nome>.md`
6. Rileggi il piano, riassumilo all'utente e aspetta il suo sì prima di scrivere codice.
7. I comandi `brief`, `plan` e `run` possono durare alcuni minuti: usa sempre un timeout di almeno 10 minuti.

### Scrivere il codice (un passo alla volta)
1. Prima di toccare i file, verifica che il progetto sia in uno stato recuperabile: con git esegui `git status` e, se ci sono modifiche non salvate dell'utente, avvisalo prima di continuare; senza git prepara una copia di sicurezza.
2. Esegui un solo passo alla volta con:
   `ai-router run "[ai-router] <passo, file coinvolti, criteri di accettazione>" --write --files <numero di file> --cwd <progetto>`
3. Comunica all'utente quale CLI e quale modello sono stati usati (annunciati dal router su `stderr`).
4. Leggi tutte le modifiche reali sui file ed esegui tu test e controlli: le CLI chiamate possono non avere il permesso di eseguire comandi, quindi test e comandi li esegui sempre tu.
5. Se qualcosa non va, invia una correzione con un nuovo `ai-router run`, al massimo due volte; se il problema resta, spiegalo all'utente e chiedi come procedere.

### Sicurezza e gestione errori
- Non inserire mai password, chiavi, token o contenuti di `.env` nelle richieste.
- Non usare mai opzioni che saltano i controlli sui permessi.
- Non fare commit, push o pubblicazioni senza richiesta esplicita dell'utente.
- Se `ai-router` manca o dà errore, dillo all'utente, suggerisci `ai-router setup` e non scegliere un altro strumento di nascosto.
