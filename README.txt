AUTOREC WEB - AGGIORNAMENTO

Contenuto del progetto pronto per Render.
Mantieni questa struttura nella root del repository:
- app.py
- Dockerfile
- requirements.txt
- render.yaml
- static/index.html
- static/app.js
- static/style.css

INSTALLAZIONE NEL REPOSITORY GITHUB ESISTENTE
1. Fai una copia/backup del repository attuale.
2. Sostituisci i file app.py, Dockerfile, requirements.txt e render.yaml con quelli inclusi.
3. Nella cartella static, sostituisci index.html, app.js e style.css.
4. Non caricare la cartella AutoRec_Upgrade come sottocartella: i file devono stare nella root del repository e static/ al suo interno.
5. Fai commit/push su GitHub. Render rileverà il commit e avvierà un nuovo deploy.

NUOVE FUNZIONI
- Facecam incorporata nel video durante la registrazione (webcam rettangolare/circolare, quattro posizioni e dimensione regolabile).
- Sottotitoli temporizzati e impressi nel video esportato.
- Effetti: colori vivaci, bianco e nero, vintage, contrasto cinema, nitidezza.
- Il taglio/accelerazione dei silenzi resta disponibile.

NOTA WEBCAM
La cattura webcam usa le API del browser e richiede il consenso dell'utente. Il video composito viene creato nel browser, quindi la webcam non viene trasmessa al server separatamente.
Per la registrazione schermo usa Chrome o Edge aggiornato su Windows. Alcune finestre protette o contenuti DRM possono apparire neri.
Il preset 60 FPS è una richiesta al browser: gli FPS effettivi dipendono da PC, scheda grafica, browser e contenuto condiviso.

SOTTOTITOLI
Una riga per sottotitolo, formato:
00:00:02,000 --> 00:00:05,000 | Ciao a tutti!
00:00:05,000 --> 00:00:08,000 | Benvenuti su AutoRec.
I tempi sono riferiti al video dopo il taglio dei silenzi? Se applichi tagli o accelerazione, i tempi possono non corrispondere più perfettamente: per sincronizzazione precisa usa "Non modificare i silenzi" oppure crea i tempi dopo il montaggio.

FUNZIONI AGGIUNTE
- Download automatico della registrazione originale al termine della cattura.
- Download automatico del video finale dopo l'editing.
- Limite di durata selezionabile per il video esportato.
- Sottotitoli automatici dal parlato con rilevamento della lingua tramite Whisper.
Nota: il primo uso dei sottotitoli automatici scarica il modello AI e può richiedere più tempo. I video sono scaricati nella cartella Download predefinita del browser.
