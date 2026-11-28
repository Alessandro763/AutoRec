# AutoRec Web — versione pronta per Render

Questa cartella contiene l'app web AutoRec, con backend FastAPI e FFmpeg installato nel container Docker.

## Pubblicazione gratuita su Render (senza dominio)

Render assegna automaticamente un indirizzo `https://nome-servizio.onrender.com`.

1. Crea un account su GitHub e accedi.
2. Crea un nuovo repository, ad esempio `autorec-web`.
3. Carica nel repository **tutti i file e le cartelle** contenuti in questo ZIP, mantenendo la struttura (`app.py`, `Dockerfile`, `requirements.txt`, `static/`, ecc.).
4. Crea un account su Render e scegli **New → Web Service**.
5. Collega GitHub e seleziona il repository `autorec-web`.
6. Seleziona il piano **Free** e avvia il deploy. Render userà il `Dockerfile`.
7. Quando il deploy termina, apri l'indirizzo `onrender.com` mostrato nella pagina del servizio.

Non serve acquistare un dominio né inserire dati di pagamento per scegliere il piano gratuito, ma verifica sempre le condizioni mostrate dalla piattaforma.

## Limiti importanti del piano gratuito

- Il servizio va in pausa dopo 15 minuti senza richieste e può impiegare circa un minuto a riattivarsi.
- I file salvati sul disco del servizio sono temporanei: non usare il server come archivio di video.
- Le risorse gratuite sono limitate: video lunghi o grandi potrebbero richiedere troppo tempo o memoria.
- Per un utilizzo pubblico stabile e per conservare i video servono risorse e storage adeguati.

## Privacy e sicurezza

I video caricati vengono elaborati dal server. Evita di caricare registrazioni con informazioni private o di altre persone senza autorizzazione. Il sito, in questa versione dimostrativa, non ha account utente né autenticazione.
