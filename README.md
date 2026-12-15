# MyCinema Downloader

Applicazione Windows indipendente per individuare e scaricare contenuti video pubblicamente accessibili e che l'utente è autorizzato a salvare.

Il progetto è separato da MyCinema; l'integrazione con la Raccolta verrà affrontata in una fase successiva.

## Stato

Prototipo iniziale. Questa base implementa:
- validazione URL HTTP/HTTPS e protezioni SSRF di base;
- riconoscimento di file video diretti e manifest HLS/DASH pubblici;
- individuazione di riferimenti video espliciti in pagine HTML statiche;
- interfaccia desktop essenziale;
- download di file video diretti con avanzamento e annullamento;\n- download di playlist HLS VOD non cifrate;\n- download di MPD DASH statici non cifrati con singola rappresentazione video, SegmentTemplate o SegmentList.

HLS supporta playlist VOD non cifrate con segmenti completi e file di inizializzazione; playlist master, live, cifrate e byte-range non sono supportate. DASH supporta MPD statici con un solo Period e una sola rappresentazione video non cifrata, usando SegmentTemplate o SegmentList. Funzionalità più complesse vengono rifiutate in modo esplicito. Non vengono aggirati DRM, paywall, autenticazioni o altre protezioni tecniche.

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

Gli URL sono input non attendibili. Sono rifiutati protocolli diversi da HTTP/HTTPS, localhost, indirizzi IP privati/link-local e redirect verso destinazioni non pubbliche. Queste protezioni riducono i rischi SSRF ma non sostituiscono un ambiente di rete isolato.

Utilizzare esclusivamente contenuti che si è autorizzati a scaricare. Non sono previste funzioni per aggirare DRM, paywall, login o restrizioni di accesso.
