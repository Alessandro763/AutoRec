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
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8",
        errors="ignore", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )


def require_ffmpeg():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise HTTPException(500, "FFmpeg/FFprobe non trovati nel server.")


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


def silence_edit(src: Path, dst: Path, mode: str, db: float, min_silence: float, speed: int):
    dur = duration(src)
    silences = find_silences(src, db, min_silence, dur)
    if not silences:
        shutil.copyfile(src, dst)
        return dur, dur

    segments = build_segments(dur, silences)
    if mode == "cut":
        segments = [seg for seg in segments if not seg[2]]
    if not segments:
        shutil.copyfile(src, dst)
        return dur, dur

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
            raise RuntimeError(r.stderr[-1600:] or "Errore durante il taglio dei silenzi.")
    finally:
        if script_path and os.path.exists(script_path):
            os.remove(script_path)
    output_duration = sum((b - a) / (speed if dead and mode == "speed" else 1)
                          for a, b, dead in segments)
    return dur, output_duration


def make_srt(raw: str, path: Path):
    """Formato per riga: HH:MM:SS,mmm --> HH:MM:SS,mmm | testo sottotitolo."""
    entries = []
    for line_no, line in enumerate(raw.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        match = re.match(
            r"^(\d{2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*"
            r"(\d{2}:\d{2}:\d{2}[,.]\d{1,3})\s*\|\s*(.+)$", line
        )
        if not match:
            raise ValueError(
                f"Riga sottotitoli {line_no} non valida. Usa: "
                "00:00:02,000 --> 00:00:05,000 | Testo"
            )
        start, end, caption = match.groups()
        start, end = start.replace(".", ","), end.replace(".", ",")
        entries.append((start, end, caption))
    if not entries:
        return False
    with path.open("w", encoding="utf-8-sig", newline="\n") as f:
        for i, (start, end, caption) in enumerate(entries, 1):
            f.write(f"{i}\n{start} --> {end}\n{caption}\n\n")
    return True


def auto_transcribe_to_srt(video_path: Path, srt_path: Path):
    """Genera sottotitoli sincronizzati usando faster-whisper."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise RuntimeError("Modulo faster-whisper non installato: verifica requirements.txt e il deploy.")
    try:
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _info = model.transcribe(str(video_path), vad_filter=True, beam_size=3)
        count = 0
        with srt_path.open("w", encoding="utf-8-sig", newline="\n") as f:
            for segment in segments:
                caption = (segment.text or "").strip()
                if not caption: continue
                count += 1
                def stamp(seconds):
                    ms = int(round(max(0, seconds) * 1000))
                    hh, ms = divmod(ms, 3600000); mm, ms = divmod(ms, 60000); ss, ms = divmod(ms, 1000)
                    return f"{hh:02}:{mm:02}:{ss:02},{ms:03}"
                f.write(f"{count}\n{stamp(segment.start)} --> {stamp(segment.end)}\n{caption}\n\n")
        if not count: raise RuntimeError("Non è stato rilevato parlato nel video.")
        return True
    except RuntimeError: raise
    except Exception as exc: raise RuntimeError(f"Errore nella generazione dei sottotitoli: {exc}")


def ffmpeg_escape_path(path: Path) -> str:
    # FFmpeg filter syntax needs escaping for drive/colon, quotes and backslashes.
    value = str(path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    return value.replace(",", "\\,")


def apply_look_and_subtitles(src: Path, dst: Path, effect: str, srt_path: Path | None):
    looks = {
        "none": "",
        "vivid": "eq=saturation=1.35:contrast=1.06",
        "bw": "hue=s=0",
        "vintage": "eq=saturation=0.78:contrast=1.08:brightness=0.02,colorbalance=rs=0.06:gs=0.02:bs=-0.04",
        "cinema": "eq=contrast=1.12:saturation=1.12:brightness=-0.02",
        "sharp": "unsharp=5:5:0.7:3:3:0.0",
    }
    filters = []
    if effect not in looks:
        raise ValueError("Effetto video non valido.")
    if looks[effect]:
        filters.append(looks[effect])
    if srt_path:
        filters.append(f"subtitles='{ffmpeg_escape_path(srt_path)}'")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-i", str(src)]
    if filters:
        cmd += ["-vf", ",".join(filters)]
    cmd += ["-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)]
    r = run(cmd)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1800:] or "Errore durante effetti/sottotitoli.")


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
    effect: str = Form("none"),
    subtitles: str = Form(""),
    auto_subtitles: bool = Form(False),
    max_duration: int = Form(0),
):
    require_ffmpeg()
    if mode not in {"cut", "speed", "none"} or speed not in {4, 8, 16}:
        raise HTTPException(400, "Impostazioni di montaggio non valide.")
    if mode != "none" and (not -50 <= threshold <= -15 or not 0.3 <= min_silence <= 3):
        raise HTTPException(400, "Soglia o durata della pausa non valide.")
    if effect not in {"none", "vivid", "bw", "vintage", "cinema", "sharp"}:
        raise HTTPException(400, "Effetto video non valido.")
    if max_duration not in {0, 60, 180, 300, 600, 900, 1200, 1800}:
        raise HTTPException(400, "Durata massima non valida.")

    job_id = uuid.uuid4().hex
    source = WORK / f"{job_id}_source.webm"
    stage = WORK / f"{job_id}_stage.mp4"
    output = WORK / f"{job_id}_AutoRec.mp4"
    srt = WORK / f"{job_id}_captions.srt"
    try:
        with source.open("wb") as out:
            while chunk := await video.read(1024 * 1024):
                out.write(chunk)
        if source.stat().st_size == 0:
            raise HTTPException(400, "Il file video è vuoto.")
        try:
            if mode == "none":
                original = duration(source)
                shutil.copyfile(source, stage)
                edited = original
            else:
                original, edited = silence_edit(source, stage, mode, threshold, min_silence, speed)
            if auto_subtitles:
                has_subtitles = auto_transcribe_to_srt(stage, srt)
            else:
                has_subtitles = make_srt(subtitles, srt) if subtitles.strip() else False
            if max_duration > 0 and duration(stage) > max_duration:
                limited = WORK / f"{job_id}_limited.mp4"
                r = run(["ffmpeg", "-y", "-hide_banner", "-i", str(stage), "-t", str(max_duration), "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-movflags", "+faststart", str(limited)])
                if r.returncode != 0: raise RuntimeError(r.stderr[-1200:] or "Impossibile applicare la durata massima.")
                stage.unlink(); limited.replace(stage)
            apply_look_and_subtitles(stage, output, effect, srt if has_subtitles else None)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(422, str(exc))
        return FileResponse(
            output, media_type="video/mp4", filename="AutoRec_editato.mp4",
            headers={"X-Original-Duration": str(round(original, 2)),
                     "X-Edited-Duration": str(round(edited, 2))}
        )
    finally:
        for path in (source, stage, srt, WORK / f"{job_id}_limited.mp4"):
            if path.exists():
                path.unlink()


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
