# MyCinema Downloader

Applicazione Windows indipendente per individuare e scaricare contenuti video pubblicamente accessibili e che l'utente è autorizzato a salvare.

Il progetto è separato da MyCinema; l'integrazione con la Raccolta verrà affrontata in una fase successiva.

## Stato

Prototipo iniziale. Questa base implementa:
- validazione URL HTTP/HTTPS e protezioni SSRF con DNS pinning;
- riconoscimento di file video diretti e manifest HLS/DASH pubblici; il tipo MIME dichiarato prevale sul nome del file, le pagine HTML vengono analizzate anche quando terminano in .mp4/.m3u8/.mpd e l'estensione da sola è un indizio soltanto per risposte generiche o prive di tipo; i manifest dichiarati esplicitamente come testo semplice non vengono identificati direttamente;
- individuazione di riferimenti video espliciti in pagine HTML statiche e stringhe URL presenti in JSON/script incorporati, senza eseguire JavaScript; lettura di metadati VideoObject.contentUrl, sorgenti JSON con MIME video/HLS/DASH, link preload/alternate/enclosure e object/embed tipizzati, anche per indirizzi privi di estensione;
- ricerca estesa opzionale negli script esterni HTTPS della pagina iniziale, limitata alla stessa origine e senza esecuzione JavaScript;
- prototipo interno di raccolta HTML/script in memoria per una futura riproduzione offline isolata; non esegue ancora contenuti esterni;
- ricerca configurabile nell'interfaccia da 1 a 100 pagine e profondità da 0 a 5 (predefiniti 15 e 2; 0 analizza solo la pagina iniziale), seguendo collegamenti della stessa origine e iframe; l'opzione disattivata inizialmente Analizza anche i player incorporati su altri domini permette di leggere iframe espliciti pubblici (anche data-src e data-embed-url) nello stesso budget. Non segue link esterni generici, non usa sessioni autenticate e non esegue JavaScript; ogni richiesta e redirect rimangono soggetti alla validazione della rete pubblica;
- annullamento cooperativo dell'analisi statica e degli script esterni, anche alla chiusura: interrompe le richieste successive, ma attende il ritorno delle operazioni DNS/HTTP già in corso; i risultati parziali dell'analisi annullata non vengono mostrati;
- interfaccia desktop con diagnostica di analisi (pagine visitate, errori, troncamento e limite di ricerca), avviso per pagine con JavaScript e conservazione dei risultati validi;
- download di file video diretti con avanzamento e annullamento;
- coda sequenziale in memoria fino a 100 elementi, aggiunta dai risultati correnti, stato individuale, rimozione dei non attivi e annullamento del download attivo; nessuna persistenza o esecuzione parallela;
- avanzamento in MiB anche quando la dimensione totale non è nota; il 100% compare soltanto dopo il salvataggio;
- nomi suggeriti senza query o caratteri non validi per Windows. Per HLS/DASH o file di formato ignoto viene suggerita l’estensione neutra `.video`: prima della pubblicazione il programma tenta di riconoscere MP4, MOV, AVI, MPEG-TS, MKV e WebM dal prefisso del file. Per MKV/WebM viene letto il DocType EBML, non soltanto la firma iniziale. Se il formato non è identificato o il nome rilevato esiste già, conserva `.video`. Le estensioni esplicitamente scelte diverse da `.video` non cambiano. Il controllo è euristico, non verifica codec, contenuto o riproducibilità. Non viene effettuata conversione;
- rifiuto di risposte HTTP parziali e documenti HTML/JSON/XML dichiarati come tali durante un download diretto (non è una verifica del codec o dell'integrità del contenitore);
- salvataggio tramite file temporanei esclusivi, senza sovrascrivere file esistenti; i download diretti incompleti non vengono pubblicati;
- download HLS VOD non cifrati, anche da playlist master con selezione automatica di una variante;
- download di MPD DASH statici non cifrati con singola rappresentazione video, SegmentTemplate o SegmentList;
- verifica dei segmenti HLS/DASH contro risposte parziali, vuote, documenti dichiarati o lunghezze incoerenti; limite complessivo di 20 GiB per entrambi. Non costituisce una verifica di integrità del contenitore.

HLS seleziona la variante compatibile con risoluzione e banda più elevate entro i limiti configurati. Le varianti con gruppi audio dichiarati interamente incorporati sono ammesse; quelle con tracce audio/video/sottotitoli esterne o gruppi audio non identificati vengono scartate, consentendo altre varianti compatibili. Sono rifiutate playlist master annidate, live, cifrate, I-frame, byte-range, discontinuità, segmenti mancanti e cambi di inizializzazione. Il motore HLS sperimentale può ora unire tracce separate quando riceve esplicitamente un percorso FFmpeg affidabile e una destinazione MKV o automatica: seleziona il gruppo esterno con una sola traccia o una sola DEFAULT=YES, verifica entrambe le playlist finite e non cifrate, limita congiuntamente segmenti e byte, usa file temporanei locali e unisce in MKV. La modalità è disponibile per HLS tramite la casella Audio separato HLS, disattivata inizialmente, e il pulsante Scegli FFmpeg. Il percorso selezionato viene memorizzato soltanto nella sessione e copiato nel singolo elemento della coda. Usare il formato automatico .video per gestire anche varianti con audio incorporato; se le tracce sono separate il risultato è MKV. Non è disponibile la scelta manuale della lingua audio. DASH supporta MPD statici con un solo Period e una sola rappresentazione video non cifrata. La selezione HLS è automatica per impostazione iniziale; per playlist master è possibile impostare una risoluzione massima (2160p, 1080p, 720p, 480p o 360p). Se nessuna variante dichiara una risoluzione compatibile, il download viene rifiutato anziché superare il limite. Le playlist senza varianti richiedono modalità automatica. Non viene effettuata alcuna conversione. Funzionalità più complesse vengono rifiutate in modo esplicito. La ricerca statica non garantisce il rilevamento su tutti i siti: le pagine dinamiche che non espongono riferimenti video espliciti non sono ancora supportate. Non vengono aggirati DRM, paywall, autenticazioni o altre protezioni tecniche.

## Requisiti

- Windows 10/11
- Python 3.11+

## Avvio

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m mycinema_downloader
```

## Test

```powershell
python -m pytest
```

## Struttura

- `src/mycinema_downloader/`: interfaccia e motore.
- `tests/`: test automatici.
- Motore e UI separati per consentire una futura integrazione in MyCinema.

## Sicurezza e uso consentito

Gli URL sono input non attendibili. Sono rifiutati protocolli diversi da HTTP/HTTPS, localhost, indirizzi IP privati/link-local e redirect verso destinazioni non pubbliche. Il client verifica e blocca gli indirizzi DNS non pubblici e disabilita i proxy automatici.

Utilizzare esclusivamente contenuti che si è autorizzati a scaricare. Non sono previste funzioni per aggirare DRM, paywall, login o restrizioni di accesso.

## Unione locale sperimentale (Alpha 8)

Il modulo interno `local_mux.py` permette una prova di multiplexing locale MKV senza ricodifica, con FFmpeg affidabile indicato esplicitamente dal chiamante. Accetta tracce complete MP4/MOV/M4A o MPEG-TS, limita i protocolli a file, forza i demuxer previsti, disabilita i riferimenti esterni MOV e non passa URL a FFmpeg. Non è un confine OS per contenuti non attendibili. Il risultato è pubblicato senza sovrascrittura, con annullamento e timeout. FFmpeg non è incluso né scaricato automaticamente; il modulo è collegato al motore HLS sperimentale e all'interfaccia, ma non ancora a DASH. Le prove simulate sono obbligatorie; la prova reale usa FFmpeg e FFprobe soltanto se già disponibili nell'ambiente.
