import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
STORAGE_DIR = BASE_DIR / "storage"
PROJECTS_DIR = STORAGE_DIR / "projects"
UPLOADS_DIR = STORAGE_DIR / "uploads"
for directory in (PROJECTS_DIR, UPLOADS_DIR):
    directory.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Cinema AI Studio", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ProjectData(BaseModel):
    name: str
    description: str = ""
    project_type: str = "movie"


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip()).strip("-")
    return cleaned[:60] or "progetto"


@app.get("/", response_class=HTMLResponse)
async def home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "app": "Cinema AI Studio",
        "video_generation": "not_configured",
        "note": "Collega un modello video e una GPU per attivare la generazione AI."
    }


@app.get("/api/projects")
async def list_projects():
    projects = []
    for path in sorted(PROJECTS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            projects.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return {"projects": projects}


@app.post("/api/projects")
async def create_project(data: ProjectData):
    project_id = str(uuid.uuid4())
    project = {
        "id": project_id,
        "name": data.name.strip()[:100] or "Nuovo progetto",
        "description": data.description[:2000],
        "project_type": data.project_type,
        "created_at": __import__("datetime").datetime.now().isoformat(timespec="seconds")
    }
    (PROJECTS_DIR / f"{project_id}.json").write_text(
        json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return project


@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    allowed = {
        "image/jpeg", "image/png", "image/webp",
        "video/mp4", "video/webm", "video/quicktime"
    }
    if file.content_type not in allowed:
        raise HTTPException(status_code=415, detail="Formato non supportato. Usa JPG, PNG, WEBP, MP4 o WEBM.")
    suffix = Path(file.filename or "file").suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".webm", ".mov"}:
        raise HTTPException(status_code=415, detail="Estensione file non supportata.")
    file_id = str(uuid.uuid4())
    target = UPLOADS_DIR / f"{file_id}{suffix}"
    size = 0
    max_bytes = 500 * 1024 * 1024
    with target.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                out.close()
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="File troppo grande (massimo 500 MB).")
            out.write(chunk)
    return {
        "id": file_id,
        "filename": file.filename,
        "content_type": file.content_type,
        "size": size,
        "status": "uploaded",
        "message": "File caricato. La generazione AI video richiede il collegamento di un modello compatibile."
    }


@app.get("/api/capabilities")
async def capabilities():
    return {
        "text_to_video": {"available": False, "reason": "Modello video e GPU non ancora configurati."},
        "image_to_video": {"available": False, "reason": "Modello video e GPU non ancora configurati."},
        "ai_editor": {"available": False, "reason": "Serve collegare un modello linguistico e il motore di editing."},
        "green_screen": {"available": True, "mode": "browser_canvas"},
        "project_management": {"available": True},
        "uploads": {"available": True}
    }


@app.get("/api/uploads/{filename}")
async def get_upload(filename: str):
    # UUID-based names only; prevents path traversal.
    if not re.fullmatch(r"[a-f0-9-]{36}\.(jpg|jpeg|png|webp|mp4|webm|mov)", filename):
        raise HTTPException(status_code=400, detail="Nome file non valido.")
    path = UPLOADS_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File non trovato.")
    return FileResponse(path)


@app.get("/api")
async def api_root():
    return {"message": "Cinema AI Studio API", "docs": "/docs"}
