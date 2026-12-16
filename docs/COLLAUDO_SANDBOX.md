# Collaudo offline in Windows Sandbox

Stato: configurazione sperimentale; avvio reale della macchina virtuale NON ancora verificato. Il test automatico controlla l'XML, non l'isolamento dell'hypervisor.

## Requisiti

Windows Sandbox già disponibile e attivo su un'edizione Windows compatibile (Pro, Enterprise o Education), con virtualizzazione abilitata. Windows Home non supporta questa funzionalità. Non modificare automaticamente funzionalità di Windows, firewall o impostazioni di sistema.

## Procedura manuale

1. Crea una cartella dedicata e vuota `C:\MyCinemaDownloaderSandbox`. Copia al suo interno solo i file estratti del pacchetto ufficiale Alpha (EXE e dipendenze), verificando il checksum dello ZIP. Non includere dati personali, film, configurazioni, credenziali, collegamenti o junction. Se la cartella contiene altri dati, non usare questa configurazione.
2. Avvia `browser-offline.wsb`. Se Windows Sandbox non parte, interrompi la prova; non riabilitare la rete o disattivare Protected Client.
3. Nella sandbox, apri `C:\BrowserProbe` e avvia MyCinema-Downloader.exe. Premi Verifica browser. La fixture deve riuscire.
4. Verifica nella sandbox che una normale connessione HTTPS esterna non riesca, che le cartelle personali dell'host non siano disponibili e che la cartella mappata non consenta di creare un file di prova. Registra eventuali errori senza dati personali.
5. Chiudi la sandbox e verifica che la sessione sia stata eliminata. Rimuovi la cartella dedicata solo dopo aver verificato che contenga esclusivamente le copie di prova.

## Limiti

Il profilo spegne la rete, il reindirizzamento di clipboard, stampanti, microfono e videocamera, disabilita vGPU e usa Protected Client. La sola cartella mappata è in lettura. Non contiene comandi automatici. È una prova offline, non un meccanismo per analizzare siti remoti. La protezione effettiva deve essere collaudata su un sistema compatibile. Per una futura modalità online serve un confine di rete verificabile con accesso mediato e rifiuto predefinito delle destinazioni non autorizzate; non basta attivare Networking nella configurazione.

Riferimenti Microsoft:
- https://learn.microsoft.com/it-it/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file
- https://learn.microsoft.com/it-it/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-overview

## Diagnostica guidata Alpha 7

Dall'host, prima di aprire la sandbox, verificare con PowerShell `Test-NetConnection 1.1.1.1 -Port 443`: TcpTestSucceeded deve essere True. Nella sandbox, aprire PowerShell e lanciare `& 'C:\BrowserProbe\MyCinema-Downloader.exe' --sandbox-check`. Confermare solo se si è nella sandbox offline prevista. Il comando tenta una creazione esclusiva di un file vuoto temporaneo nella cartella mappata (rimuove il file se la scrittura è possibile), una connessione TCP senza dati al medesimo endpoint pubblico, poi esegue la fixture sintetica in un processo separato solo se le prime condizioni risultano quelle attese. Mostra i tre esiti e distingue gli errori indeterminati. Non è un'attestazione di isolamento; la connessione può fallire anche per motivi diversi dalla sandbox. Non sostituisce le verifiche manuali dei file personali, rete locale, DNS, hypervisor e reindirizzamenti. Nessuna modalità remota viene abilitata. I test unitari simulano le risposte di rete e non avviano Windows Sandbox.
