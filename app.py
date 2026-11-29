import os
import re
import json
import base64
import urllib.request
import urllib.error
import shutil
import subprocess
import tempfile
import uuid
import math
from fractions import Fraction
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageDraw, ImageFont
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
    def valid_number(value):
        try:
            number = float(str(value).strip())
            if math.isfinite(number) and number > 0:
                return number
        except (ValueError, TypeError):
            pass
        return None

    # Primo tentativo: durata del contenitore e dei flussi.
    r = run([
        "ffprobe", "-v", "error",
        "-show_entries",
        "format=duration:stream=codec_type,duration,duration_ts,time_base",
        "-of", "json", str(path)
    ])

    if r.returncode == 0:
        try:
            data = json.loads(r.stdout)

            value = valid_number(data.get("format", {}).get("duration"))
            if value is not None:
                return value

            for stream in data.get("streams", []):
                value = valid_number(stream.get("duration"))
                if value is not None:
                    return value

                try:
                    ticks = int(stream.get("duration_ts"))
                    time_base = Fraction(stream.get("time_base"))
                    value = valid_number(float(ticks * time_base))
                    if value is not None:
                        return value
                except (ValueError, TypeError, ZeroDivisionError):
                    pass
        except (ValueError, TypeError):
            pass

    # Secondo tentativo: conta i fotogrammi e calcola la durata.
    r = run([
        "ffprobe", "-v", "error",
        "-count_frames",
        "-select_streams", "v:0",
        "-show_entries",
        "stream=nb_read_frames,avg_frame_rate,r_frame_rate",
        "-of", "json", str(path)
    ])

    if r.returncode == 0:
        try:
            data = json.loads(r.stdout)

            for stream in data.get("streams", []):
                try:
                    frames = int(stream.get("nb_read_frames"))
                except (ValueError, TypeError):
                    continue

                for rate_name in ("avg_frame_rate", "r_frame_rate"):
                    try:
                        rate = Fraction(stream.get(rate_name, "0/0"))
                        if frames > 0 and rate > 0:
                            value = valid_number(float(frames / rate))
                            if value is not None:
                                return value
                    except (ValueError, TypeError, ZeroDivisionError):
                        pass
        except (ValueError, TypeError):
            pass

    raise RuntimeError(
        "Impossibile determinare la durata del video. "
        "FFprobe non ha restituito una durata valida."
    )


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


def extract_video_frames(video_path: Path, job_id: str, count: int = 6):
    """Estrae fotogrammi distribuiti lungo il video per l'analisi visiva."""
    total = duration(video_path)
    if total <= 0:
        raise RuntimeError("La durata del video non è valida.")
    frames = []
    # Evita i primissimi/ultimissimi istanti, spesso poco rappresentativi.
    for i in range(count):
        timestamp = min(max(0.1, total * ((i + 1) / (count + 1))), max(0.1, total - 0.1))
        frame = WORK / f"{job_id}_frame_{i}.jpg"
        r = run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{timestamp:.2f}",
                 "-i", str(video_path), "-frames:v", "1", "-vf", "scale=960:-2", "-q:v", "4", str(frame)])
        if r.returncode == 0 and frame.exists() and frame.stat().st_size:
            frames.append((timestamp, frame))
    if not frames:
        raise RuntimeError("Non è stato possibile estrarre fotogrammi dal video.")
    return frames


def analyze_frames_with_ai(frames, instructions: str):
    """Chiede a un modello visivo di scegliere il frame e proporre un testo breve."""
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Per l'analisi AI delle miniature manca OPENAI_API_KEY nelle variabili d'ambiente di Render.")
    content = [{"type": "input_text", "text": (
        "Analizza i fotogrammi di questo video YouTube. Scegli quello più chiaro e interessante "
        "per una miniatura, senza inventare elementi che non si vedono. Le indicazioni dell'autore sono: "
        + (instructions.strip() or "nessuna indicazione aggiuntiva") + "\n"
        "Rispondi SOLO con JSON valido con queste chiavi: frame (numero da 1 a " + str(len(frames)) + "), "
        "headline (massimo 5 parole in italiano, oppure stringa vuota se non serve), "
        "reason (motivazione breve in italiano). Non affermare dettagli non visibili."
    )}]
    for _timestamp, frame_path in frames:
        encoded = base64.b64encode(frame_path.read_bytes()).decode("ascii")
        content.append({"type": "input_image", "image_url": f"data:image/jpeg;base64,{encoded}"})
    payload = json.dumps({"model": "gpt-4.1-mini", "input": [{"role": "user", "content": content}],
                          "max_output_tokens": 220}).encode("utf-8")
    req = urllib.request.Request("https://api.openai.com/v1/responses", data=payload, headers={
        "Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")[:500]
        raise RuntimeError(f"Servizio AI non disponibile ({exc.code}): {detail}")
    except Exception as exc:
        raise RuntimeError(f"Errore di collegamento al servizio AI: {exc}")
    text_parts = []
    for item in result.get("output", []):
        for part in item.get("content", []):
            if part.get("type") == "output_text":
                text_parts.append(part.get("text", ""))
    raw = "\n".join(text_parts).strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        data = json.loads(raw)
        idx = int(data.get("frame", 1)) - 1
        idx = max(0, min(idx, len(frames) - 1))
        headline = re.sub(r"[^\w\sÀ-ÿ!?'-]", "", str(data.get("headline", "")), flags=re.UNICODE).strip()[:48]
        reason = str(data.get("reason", ""))[:220]
        return idx, headline, reason
    except Exception:
        raise RuntimeError("Il servizio AI ha restituito una risposta non leggibile. Riprova.")


def render_thumbnail(frame_path: Path, output_path: Path, headline: str):
    """Crea una miniatura 1280x720 dal fotogramma reale, con grafica e testo."""
    image = Image.open(frame_path).convert("RGB")
    target_ratio = 16 / 9
    w, h = image.size
    if w / h > target_ratio:
        new_w = int(h * target_ratio)
        left = (w - new_w) // 2
        image = image.crop((left, 0, left + new_w, h))
    else:
        new_h = int(w / target_ratio)
        top = max(0, (h - new_h) // 2)
        image = image.crop((0, top, w, top + new_h))
    image = image.resize((1280, 720), Image.Resampling.LANCZOS).convert("RGBA")
    # Gradiente scuro inferiore per rendere leggibile il testo.
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    pixels = overlay.load()
    for y in range(330, 720):
        alpha = int(205 * ((y - 330) / 390))
        for x in range(1280):
            pixels[x, y] = (5, 7, 15, alpha)
    image = Image.alpha_composite(image, overlay)
    draw = ImageDraw.Draw(image)
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    try:
        font = ImageFont.truetype(font_path, 76)
    except OSError:
        font = ImageFont.load_default()
    text = headline.upper().strip()
    if text:
        # Riduce il font per mantenere la frase dentro i margini.
        while font.size > 34 and draw.textbbox((0, 0), text, font=font, stroke_width=2)[2] > 1160:
            font = ImageFont.truetype(font_path, font.size - 4)
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=3)
        tw = bbox[2] - bbox[0]
        x = max(60, (1280 - tw) // 2)
        y = 545
        draw.text((x, y), text, font=font, fill=(255, 255, 255, 255),
                  stroke_width=4, stroke_fill=(0, 0, 0, 220))
        draw.rounded_rectangle((60, 520, min(76 + tw, 1220), 528), radius=4, fill=(139, 124, 255, 255))
    image.convert("RGB").save(output_path, "JPEG", quality=94, optimize=True)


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


@app.post("/api/thumbnail")
async def api_thumbnail(video: UploadFile = File(...), instructions: str = Form("")):
    require_ffmpeg()
    if len(instructions) > 1200:
        raise HTTPException(400, "Le indicazioni extra sono troppo lunghe (massimo 1200 caratteri).")
    job_id = uuid.uuid4().hex
    source = WORK / f"{job_id}_thumbnail_source"
    output = WORK / f"{job_id}_thumbnail.jpg"
    frames = []
    try:
        with source.open("wb") as out:
            while chunk := await video.read(1024 * 1024):
                out.write(chunk)
        if source.stat().st_size == 0:
            raise HTTPException(400, "Il file video è vuoto.")
        try:
            frames = extract_video_frames(source, job_id)
            selected, headline, _reason = analyze_frames_with_ai(frames, instructions)
            render_thumbnail(frames[selected][1], output, headline)
        except RuntimeError as exc:
            raise HTTPException(422, str(exc))
        return FileResponse(output, media_type="image/jpeg", filename="AutoRec_miniatura_YouTube.jpg")
    finally:
        for _timestamp, frame_path in frames:
            if frame_path.exists(): frame_path.unlink()
        if source.exists(): source.unlink()


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
