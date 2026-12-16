# Prossimo blocco: analisi dinamica

Obiettivo: riconoscere video propri o esplicitamente autorizzati su pagine che creano elementi multimediali mediante JavaScript. Nessun adattatore per siti specifici, nessuna elusione di login, DRM, paywall o restrizioni.

Il browser non deve ereditare cookie, profilo utente, password o dati di MyCinema. Deve essere isolato e temporaneo. Prima di abilitare la navigazione dinamica occorre verificare il blocco effettivo delle connessioni a rete privata, loopback, file locali, protocolli non consentiti e redirect non validi, inclusi DNS rebinding, richieste secondarie e iframe. Una semplice intercettazione degli URL non garantisce il DNS pinning del socket del browser. Se il requisito non è verificato, la modalità rimane disabilitata.

Prove previste: pagine sintetiche e contenuti con licenza esplicita, DOM generato da JavaScript, nessun accesso alla rete privata, scadenza temporale e annullamento, memoria limitata, deduplicazione, comportamento in assenza di risultati, blocco contenuti protetti. La suite e il collaudo del pacchetto Windows devono passare prima della prossima Alpha.

## Prototipo sperimentale 1

La prova in `tests/fixtures/browser_probe.py` usa una pagina sintetica fissa e un profilo Qt WebEngine temporaneo. Verifica che JavaScript crei un elemento video nel DOM e che una richiesta immagine HTTPS venga bloccata. Non accetta URL dall'utente, non carica siti esterni e non è collegata all'interfaccia o al downloader. Non dimostra l'isolamento completo di codice JavaScript non attendibile; la navigazione dinamica rimane disabilitata. La prova gira in un processo separato con timeout, senza disattivare la sandbox Chromium.

## Prototipo di verifica Windows (fase 1)

`scripts/probe_browser.py` esegue soltanto una pagina sintetica incorporata, in un processo separato con timeout, profilo non persistente, richieste bloccate e impostazioni restrittive. Il test tenta di raggiungere un server HTTP di prova su loopback e controlla che non riceva richieste, oltre a verificare la creazione di un elemento DOM mediante JavaScript. Il test effettivo è Windows-only; la suite ordinaria resta attiva anche su Ubuntu. Non costituisce una prova completa di isolamento a livello di sistema operativo, DNS, WebRTC o altri canali. Non viene invocato dall'applicazione e non accetta URL o HTML esterni. Nessun supporto dinamico è dichiarato finché i requisiti precedenti non saranno verificati.

## Consolidamento

Le due verifiche sono complementari: fixture JavaScript e richiesta HTTPS intercettata sui quattro ambienti, più server loopback di controllo su Windows. Entrambe restano prove sperimentali, non funzionalità dell'applicazione. L'assenza di richieste al server di test non prova l'isolamento completo del browser. Nessuna navigazione esterna abilitata.

## Diagnostica distribuita

La fixture JavaScript è stata spostata nel modulo `mycinema_downloader.browser_probe` e può essere eseguita tramite il pulsante Verifica browser o il comando `--browser-check`. Il processo separato accetta solo la fixture fissa, non legge l'URL inserito nella finestra. Controlla il DOM, il profilo temporaneo e il blocco della richiesta HTTPS prevista. Il pacchetto Windows deve superare anche il comando di verifica. Non è un browser di navigazione né una verifica completa dell'isolamento.

## Verifica rete multipiattaforma

La prova locale controlla su Windows e Ubuntu tre richieste della fixture fissa (immagine, fetch e iframe). Il server loopback viene prima raggiunto da un client di controllo senza proxy, poi deve rimanere senza richieste durante l'esecuzione JavaScript. Il DOM deve confermare gli errori di immagine e fetch e la creazione dell'iframe di prova. Questa verifica riguarda esclusivamente la fixture e non dimostra l'isolamento a livello di sistema, DNS rebinding, WebRTC o altri canali. Non abilita pagine esterne.

## Collaudo con confine di sistema operativo

Aggiunta una configurazione Windows Sandbox offline con cartella di build dedicata in sola lettura, rete e reindirizzamenti disabilitati. Vedere `docs/COLLAUDO_SANDBOX.md`. La suite controlla il profilo XML; il collaudo reale dell'hypervisor richiede un PC compatibile e non è ancora eseguito. Nessuna navigazione esterna abilitata. Non abilitare la rete nel profilo offline.

## Client HTTPS sperimentale

`controlled_fetch.py` prepara un componente separato di accesso GET, senza cookie o credenziali, a una sola origine HTTPS porta 443 dichiarata dal chiamante. Riusa la validazione DNS e il socket con indirizzo verificato, rifiuta i redirect fuori origine prima di richiederli, limita richieste, redirect, tipi e dimensioni delle risorse testuali. Non esegue script, non espone un server proxy e non è collegato a Qt WebEngine. L'origine indicata non costituisce prova di autorizzazione. I timeout dei socket non equivalgono a una scadenza complessiva; la suite usa risposte simulate, non prova isolamento di rete del browser. Rimangono indispensabili un confine verificabile e prove reali prima di abilitare navigazione esterna.

## Ricerca esplicita negli script esterni

Il componente sperimentale `script_discovery.py` usa una sola sessione HTTPS controllata per leggere la pagina e fino a otto riferimenti script della stessa origine. Estrae fino a cinquanta URL video espliciti della stessa origine, senza eseguire JavaScript, seguire import dinamici, scaricare video o abilitare la navigazione. I riferimenti relativi sono interpretati rispetto alla pagina HTML: è una ricerca euristica, non un interprete JS. Errori secondari non eliminano i risultati già ottenuti. Non è ancora collegato all'interfaccia; il confine di rete del browser rimane da verificare.

## Integrazione desktop sperimentale

La casella Cerca anche negli script esterni è disattivata per impostazione iniziale. Se selezionata e l'analisi statica rileva script, il worker esamina anche gli script espliciti della pagina iniziale HTTPS. I risultati sono uniti senza duplicati; gli errori della ricerca aggiuntiva non cancellano quelli statici. Non è navigazione dinamica. I timeout dei socket non garantiscono una scadenza complessiva: la chiusura attende il worker, come per l'analisi statica.
