# Collaudo Alpha Windows

Questa è una build portatile sperimentale, indipendente da MyCinema. Non richiede una precedente installazione di Python. Il browser dinamico, la selezione delle qualità, la coda e l'installer non sono ancora inclusi.

1. Estrarre interamente lo ZIP in una cartella separata; non spostare soltanto l'eseguibile.
2. Avviare MyCinema-Downloader.exe e verificare che la finestra si apra.
3. Incollare l'URL di un proprio file video pubblico o di un video con download espressamente autorizzato; premere Analizza e verificare il tipo e l'indirizzo rilevati.
4. Selezionare un risultato, salvare in una nuova cartella di prova e aprire il video con un lettore locale. Verificare che il file sia completo.
5. Provare una propria pagina HTML pubblica con un elemento video, quindi un manifest HLS VOD o DASH statico non cifrato di cui si dispone dei diritti.
6. Verificare l'annullamento del download e la gestione di URL errati; non usare cartelle con file importanti.
7. Riportare versione/commit, passaggi, esito atteso e osservato, senza URL riservati, credenziali o dati personali.

Il collaudo CI usa una finestra Qt offscreen; non sostituisce il test visivo e il download reale sul PC dell'utente. Il pacchetto Alpha non è ancora una release stabile. Verificare la licenza e gli avvisi di redistribuzione delle dipendenze prima di una pubblicazione generale.

Se presente il pulsante **Verifica browser (sperimentale)**, premilo per verificare il motore JavaScript su una pagina dimostrativa interna. Non prova la compatibilità con siti esterni e non usa l'URL inserito nella finestra.
