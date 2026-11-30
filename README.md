# Cinema AI Studio — starter 0.1

Base web app con:
- Dashboard responsive.
- Creazione e salvataggio locale dei progetti (JSON).
- Upload di immagini e video.
- Green screen base nel browser tramite chroma key su immagini.
- Stato esplicito delle funzioni AI non ancora collegate.

## Avvio su Windows

1. Installa Python 3.11 o superiore.
2. Apri il terminale nella cartella del progetto.
3. Esegui:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app:app --reload
```

4. Apri http://127.0.0.1:8000

Se PowerShell blocca l'attivazione, puoi eseguire direttamente:
` .\.venv\Scripts\python.exe -m pip install -r requirements.txt `
e poi:
` .\.venv\Scripts\python.exe -m uvicorn app:app --reload `

## Deploy Render

Il repository contiene `Dockerfile` e `render.yaml`. Per pubblicare:
- carica la cartella su un repository GitHub;
- crea un nuovo servizio su Render collegando il repository;
- Render rileverà il Dockerfile.

Il piano gratuito è adatto alla demo e alle funzioni leggere, non alla generazione video AI pesante.

## Stato AI

Text-to-video, image-to-video e AI editor sono intenzionalmente segnalati come non configurati: non vengono simulati. Per attivarli occorre scegliere un modello con licenza compatibile, predisporre una GPU adeguata e implementare il relativo worker. La GPU non è inclusa nel piano web gratuito standard di Render.

## API

- `GET /api/health`
- `GET /api/capabilities`
- `GET /api/projects`
- `POST /api/projects`
- `POST /api/upload`
- `GET /docs`
