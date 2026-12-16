# Prossimo blocco: analisi dinamica

Obiettivo: riconoscere video propri o esplicitamente autorizzati su pagine che creano elementi multimediali mediante JavaScript. Nessun adattatore per siti specifici, nessuna elusione di login, DRM, paywall o restrizioni.

Il browser non deve ereditare cookie, profilo utente, password o dati di MyCinema. Deve essere isolato e temporaneo. Prima di abilitare la navigazione dinamica occorre verificare il blocco effettivo delle connessioni a rete privata, loopback, file locali, protocolli non consentiti e redirect non validi, inclusi DNS rebinding, richieste secondarie e iframe. Una semplice intercettazione degli URL non garantisce il DNS pinning del socket del browser. Se il requisito non è verificato, la modalità rimane disabilitata.

Prove previste: pagine sintetiche e contenuti con licenza esplicita, DOM generato da JavaScript, nessun accesso alla rete privata, scadenza temporale e annullamento, memoria limitata, deduplicazione, comportamento in assenza di risultati, blocco contenuti protetti. La suite e il collaudo del pacchetto Windows devono passare prima della prossima Alpha.

## Prototipo di verifica Windows (fase 1)

`scripts/probe_browser.py` esegue soltanto una pagina sintetica incorporata, in un processo separato con timeout, profilo non persistente, richieste bloccate e impostazioni restrittive. Il test tenta di raggiungere un server HTTP di prova su loopback e controlla che non riceva richieste, oltre a verificare la creazione di un elemento DOM mediante JavaScript. Il test effettivo è Windows-only; la suite ordinaria resta attiva anche su Ubuntu. Non costituisce una prova completa di isolamento a livello di sistema operativo, DNS, WebRTC o altri canali. Non viene invocato dall'applicazione e non accetta URL o HTML esterni. Nessun supporto dinamico è dichiarato finché i requisiti precedenti non saranno verificati.
