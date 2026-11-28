import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).parent.resolve()
WORK = ROOT / "work"
WORK.mkdir(exist_ok=True)

app = FastAPI(title="AutoRec Web")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="ignore", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def require_ffmpeg():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise HTTPException(500, "FFmpeg/FFprobe non trovati. Installa FFmpeg e aggiungilo al PATH.")


def duration(path: Path) -> float:
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)])
    if r.returncode != 0:
        raise RuntimeError("Impossibile leggere la durata del video.")
    return float(r.stdout.strip())


def find_silences(path: Path, db: float, min_d: float, dur: float):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn",
             "-af", f"silencedetect=noise={db}dB:d={min_d}", "-f", "null", "-"])
    starts = [max(0.0, float(x)) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    if len(starts) > len(ends):
        ends.append(dur)
    return list(zip(starts, ends))


def build_segments(dur, silences, pad=0.15):
    segments, cursor = [], 0.0
    for start, end in silences:
        if end - start <= 2 * pad:
            continue
        a, b = start + pad, end - pad
        if a <= cursor:
            continue
        segments.append((cursor, a, False))
        segments.append((a, b, True))
        cursor = b
    if dur > cursor:
        segments.append((cursor, dur, False))
    return [(a, b, dead) for a, b, dead in segments if b - a > 0.05]


def atempo_chain(speed):
    filters = []
    while speed > 2:
        filters.append("atempo=2")
        speed /= 2
    filters.append(f"atempo={speed:.3f}")
    return ",".join(filters)


def edit_video(src: Path, dst: Path, mode: str, db: float, min_silence: float, speed: int):
    dur = duration(src)
    silences = find_silences(src, db, min_silence, dur)
    segments = build_segments(dur, silences)
    if mode == "cut":
        segments = [seg for seg in segments if not seg[2]]
    if not silences or not segments:
        raise RuntimeError("Non ho trovato tempi morti. Prova una soglia più alta, ad esempio -25 dB.")

    filters, labels = [], ""
    for i, (start, end, dead) in enumerate(segments):
        factor = speed if dead and mode == "speed" else 1
        filters.append(
            f"[0:v]trim=start={start:.3f}:end={end:.3f},"
            f"setpts=(PTS-STARTPTS)/{factor}[v{i}]"
        )
        audio = f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS"
        if factor != 1:
            audio += "," + atempo_chain(factor)
        filters.append(audio + f"[a{i}]")
        labels += f"[v{i}][a{i}]"
    filters.append(f"{labels}concat=n={len(segments)}:v=1:a=1[v][a]")

    script_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(";\n".join(filters))
            script_path = f.name
        r = run(["ffmpeg", "-y", "-hide_banner", "-i", str(src),
                 "-filter_complex_script", script_path, "-map", "[v]", "-map", "[a]",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                 "-movflags", "+faststart", str(dst)])
        if r.returncode != 0:
            raise RuntimeError(r.stderr[-1200:] or "Errore durante l'esportazione.")
    finally:
        if script_path and os.path.exists(script_path):
            os.remove(script_path)
    output_duration = sum((b - a) / (speed if dead and mode == "speed" else 1)
                          for a, b, dead in segments)
    return dur, output_duration


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.post("/api/edit")
async def api_edit(
    video: UploadFile = File(...),
    mode: str = Form("cut"),
    threshold: float = Form(-30),
    min_silence: float = Form(0.8),
    speed: int = Form(8),
):
    require_ffmpeg()
    if mode not in {"cut", "speed"} or speed not in {4, 8, 16}:
        raise HTTPException(400, "Impostazioni non valide.")
    if not -50 <= threshold <= -15 or not 0.3 <= min_silence <= 3:
        raise HTTPException(400, "Soglia o durata della pausa non valide.")

    job_id = uuid.uuid4().hex
    source = WORK / f"{job_id}_source.webm"
    output = WORK / f"{job_id}_editato.mp4"
    try:
        with source.open("wb") as out:
            while chunk := await video.read(1024 * 1024):
                out.write(chunk)
        if source.stat().st_size == 0:
            raise HTTPException(400, "Il file video è vuoto.")
        try:
            original, edited = edit_video(source, output, mode, threshold, min_silence, speed)
        except RuntimeError as exc:
            raise HTTPException(422, str(exc))
        return FileResponse(
            output, media_type="video/mp4", filename="AutoRec_editato.mp4",
            background=None,
            headers={"X-Original-Duration": str(round(original, 2)),
                     "X-Edited-Duration": str(round(edited, 2))}
        )
    finally:
        # Il file di output viene mantenuto per consentire il download della risposta.
        if source.exists():
            source.unlink()


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
