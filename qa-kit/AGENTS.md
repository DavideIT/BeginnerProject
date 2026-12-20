# QA per i giochi

Applica le indicazioni di [Ponytail](https://github.com/dietrichgebert/ponytail/tree/c01848810e995f356b91dfcf5d1d24fa8c5dda67) ai cambiamenti di questo progetto. Leggi solo le funzioni interessate, i chiamanti e i relativi test. Riusa la soluzione esistente quando copre il caso. Conserva controlli, errori e copertura. Verifica la modifica prima di chiudere.

Per i comandi ripetitivi usa RTK quando è disponibile. Per i log di Actions usa il workflow game-context con RTK e Headroom in locale sul runner. Scegli la vista più breve che conserva le righe protette. Se il risultato è ambiguo leggi solo il tratto originale interessato. Per calcolare esiti, tempi, hash o SSIM usa sempre i dati completi. Escludi dalla compressione gli input utente, i file binari e le prove di riferimento. Non pubblicare dati privati nei log.

Riporta perimetro e unità del conteggio. Le riduzioni successive sullo stesso input non si sommano.
