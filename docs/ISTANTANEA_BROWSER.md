# Istantanea browser offline – Alpha 6

Primo passaggio: `prepare_snapshot` raccoglie HTML e fino a otto script espliciti della stessa origine tramite `ControlledFetcher`. I dati rimangono in memoria e non vengono eseguiti. Le risorse sono distinte per URL richiesto e finale; i redirect restano vincolati all'origine. Risorse non ammesse o mancanti non eliminano quelle valide. I limiti di rete esistenti restano applicati.

Non è ancora un browser per siti reali: non sono riprodotte richieste dinamiche, moduli dipendenti, iframe o API. Non si presume che l'intercettore Qt costituisca isolamento sufficiente. Prima di eseguire contenuto esterno occorrono un confine OS verificato, trasporto limitato delle risorse e un collaudo con controlli positivi e negativi di rete. Il prossimo passo riguarda il replay offline di una pagina sintetica con script separato, non il lancio di contenuti remoti sull'host.
