# Prossimo blocco: analisi dinamica

Obiettivo: riconoscere video propri o esplicitamente autorizzati su pagine che creano elementi multimediali mediante JavaScript. Nessun adattatore per siti specifici, nessuna elusione di login, DRM, paywall o restrizioni.

Il browser non deve ereditare cookie, profilo utente, password o dati di MyCinema. Deve essere isolato e temporaneo. Prima di abilitare la navigazione dinamica occorre verificare il blocco effettivo delle connessioni a rete privata, loopback, file locali, protocolli non consentiti e redirect non validi, inclusi DNS rebinding, richieste secondarie e iframe. Una semplice intercettazione degli URL non garantisce il DNS pinning del socket del browser. Se il requisito non è verificato, la modalità rimane disabilitata.

Prove previste: pagine sintetiche e contenuti con licenza esplicita, DOM generato da JavaScript, nessun accesso alla rete privata, scadenza temporale e annullamento, memoria limitata, deduplicazione, comportamento in assenza di risultati, blocco contenuti protetti. La suite e il collaudo del pacchetto Windows devono passare prima della prossima Alpha.

## Prototipo sperimentale 1

La prova in `tests/fixtures/browser_probe.py` usa una pagina sintetica fissa e un profilo Qt WebEngine temporaneo. Verifica che JavaScript crei un elemento video nel DOM e che una richiesta immagine HTTPS venga bloccata. Non accetta URL dall'utente, non carica siti esterni e non è collegata all'interfaccia o al downloader. Non dimostra l'isolamento completo di codice JavaScript non attendibile; la navigazione dinamica rimane disabilitata. La prova gira in un processo separato con timeout, senza disattivare la sandbox Chromium.
