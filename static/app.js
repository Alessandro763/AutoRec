const $ = id => document.getElementById(id);
let recorder = null, chunks = [], displayStream = null, micStream = null, cameraStream = null;
let audioContext = null, timerInterval = null, startedAt = 0, selectedFile = null;
let canvasStream = null, drawFrame = 0;

function formatTime(seconds) {
  const m = Math.floor(seconds / 60).toString().padStart(2, "0");
  const s = Math.floor(seconds % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}
function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a"); link.href = url; link.download = filename;
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
function setFile(file) {
  if (!file) return;
  selectedFile = file;
  $("fileName").textContent = file.name;
  $("fileInfo").textContent = `${(file.size / 1024 / 1024).toFixed(1)} MB · pronto per l'editing`;
  $("editBtn").disabled = false;
  $("thumbnailBtn").disabled = false;
}
$("chooseBtn").addEventListener("click", () => $("videoFile").click());
$("videoFile").addEventListener("change", e => setFile(e.target.files[0]));
$("dropZone").addEventListener("dragover", e => { e.preventDefault(); $("dropZone").classList.add("drag"); });
$("dropZone").addEventListener("dragleave", () => $("dropZone").classList.remove("drag"));
$("dropZone").addEventListener("drop", e => {
  e.preventDefault(); $("dropZone").classList.remove("drag");
  const file = e.dataTransfer.files[0];
  if (file && file.type.startsWith("video/")) setFile(file);
});
$("threshold").addEventListener("input", e => $("thresholdValue").textContent = `${e.target.value} dB`);
$("pause").addEventListener("input", e => $("pauseValue").textContent = `${Number(e.target.value).toFixed(1).replace(".", ",")} sec`);
$("camSize").addEventListener("input", e => $("camSizeValue").textContent = `${e.target.value}%`);
$("mode").addEventListener("change", e => {
  $("speedWrap").style.opacity = e.target.value === "speed" ? "1" : ".45";
  $("threshold").disabled = $("pause").disabled = e.target.value === "none";
});

function drawComposite(ctx, canvas, screenVideo, cameraVideo) {
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  ctx.drawImage(screenVideo, 0, 0, w, h);
  if (!cameraVideo || cameraVideo.readyState < 2) return;
  const fraction = Number($("camSize").value) / 100;
  const boxW = Math.round(w * fraction);
  const boxH = Math.round(boxW * 3 / 4);
  const margin = Math.round(Math.min(w, h) * 0.025);
  const pos = $("camPosition").value;
  const x = pos.endsWith("r") ? w - boxW - margin : margin;
  const y = pos.startsWith("t") ? margin : h - boxH - margin;
  ctx.save();
  if ($("camShape").value === "circle") {
    const diameter = Math.min(boxW, boxH);
    const cx = x + boxW / 2, cy = y + boxH / 2, radius = diameter / 2;
    ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2); ctx.clip();
    ctx.drawImage(cameraVideo, cx - radius, cy - radius, diameter, diameter);
    ctx.restore();
    ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2);
    ctx.lineWidth = Math.max(3, w * 0.003); ctx.strokeStyle = "#b0a7ff"; ctx.stroke(); ctx.restore();
  } else {
    const radius = Math.max(8, w * 0.012);
    ctx.beginPath(); ctx.roundRect(x, y, boxW, boxH, radius); ctx.clip();
    ctx.drawImage(cameraVideo, x, y, boxW, boxH);
    ctx.restore();
    ctx.save(); ctx.beginPath(); ctx.roundRect(x, y, boxW, boxH, radius);
    ctx.lineWidth = Math.max(3, w * 0.003); ctx.strokeStyle = "#b0a7ff"; ctx.stroke(); ctx.restore();
  }
}
function cleanupRecording() {
  clearInterval(timerInterval);
  if (drawFrame) cancelAnimationFrame(drawFrame);
  [displayStream, micStream, cameraStream, canvasStream].forEach(s => s?.getTracks().forEach(t => t.stop()));
  audioContext?.close();
  displayStream = micStream = cameraStream = canvasStream = audioContext = null;
  $("screenVideo").srcObject = null;
  $("cameraVideo").srcObject = null;
  $("recordBtn").disabled = false;
}
async function startRecording() {
  if (!navigator.mediaDevices?.getDisplayMedia) {
    alert("La registrazione schermo non è supportata. Usa una versione recente di Chrome o Edge.");
    return;
  }
  try {
    const height = $("resolution").value;
    const fps = Number($("fps").value);
    const constraints = { frameRate: { ideal: fps, max: fps } };
    if (height !== "native") constraints.height = { ideal: Number(height) };
    displayStream = await navigator.mediaDevices.getDisplayMedia({ video: constraints, audio: true });
    const displayTrack = displayStream.getVideoTracks()[0];
    const settings = displayTrack.getSettings();
    const canvas = $("recordCanvas");
    canvas.width = settings.width || (height === "native" ? 1920 : Number(height) * 16 / 9);
    canvas.height = settings.height || (height === "native" ? 1080 : Number(height));
    const screenVideo = $("screenVideo");
    screenVideo.srcObject = displayStream;
    await screenVideo.play();

    if ($("webcam").checked) {
      cameraStream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 } }, audio: false });
      const cameraVideo = $("cameraVideo");
      cameraVideo.srcObject = cameraStream;
      await cameraVideo.play();
    }
    const ctx = canvas.getContext("2d", { alpha: false });
    const render = () => {
      drawComposite(ctx, canvas, screenVideo, $("webcam").checked ? $("cameraVideo") : null);
      drawFrame = requestAnimationFrame(render);
    };
    render();
    canvasStream = canvas.captureStream(fps);

    audioContext = new AudioContext();
    const destination = audioContext.createMediaStreamDestination();
    let hasAudioInput = false;
    const sharedAudio = displayStream.getAudioTracks();
    if (sharedAudio.length) {
      audioContext.createMediaStreamSource(new MediaStream(sharedAudio)).connect(destination);
      hasAudioInput = true;
    }
    if ($("mic").checked) {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioContext.createMediaStreamSource(micStream).connect(destination);
      hasAudioInput = true;
    }
    if (!hasAudioInput) {
      const oscillator = audioContext.createOscillator();
      const gain = audioContext.createGain(); gain.gain.value = 0;
      oscillator.connect(gain).connect(destination); oscillator.start();
    }
    const combined = new MediaStream([
      ...canvasStream.getVideoTracks(),
      ...destination.stream.getAudioTracks()
    ]);
    const mime = MediaRecorder.isTypeSupported("video/webm;codecs=vp9,opus")
      ? "video/webm;codecs=vp9,opus" : "video/webm";
    recorder = new MediaRecorder(combined, { mimeType: mime, videoBitsPerSecond: 8_000_000 });
    chunks = [];
    recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = () => {
      const blob = new Blob(chunks, { type: "video/webm" });
      const originalName = `AutoRec_originale_${new Date().toISOString().replace(/[:.]/g, "-")}.webm`;
      setFile(new File([blob], originalName, { type: "video/webm" }));
      downloadBlob(blob, originalName);
      cleanupRecording();
      $("recordTitle").textContent = "Registrazione completata";
      $("recordHint").textContent = "Il video con webcam è pronto per l'editing";
      $("recordBtn").innerHTML = '<span class="button-dot"></span> Avvia registrazione';
      $("timer").textContent = formatTime((Date.now() - startedAt) / 1000);
    };
    displayTrack.addEventListener("ended", () => { if (recorder?.state === "recording") recorder.stop(); });
    recorder.start(1000);
    startedAt = Date.now();
    $("recordTitle").textContent = "Registrazione in corso";
    $("recordHint").textContent = $("webcam").checked ? "Gameplay e webcam vengono registrati insieme" : "Puoi interromperla in qualsiasi momento";
    $("recordBtn").textContent = "■  Ferma registrazione";
    timerInterval = setInterval(() => $("timer").textContent = formatTime((Date.now() - startedAt) / 1000), 500);
  } catch (err) {
    cleanupRecording();
    if (err.name !== "NotAllowedError") alert(`Impossibile avviare la registrazione: ${err.message}`);
  }
}
$("recordBtn").addEventListener("click", () => {
  if (recorder?.state === "recording") {
    $("recordBtn").disabled = true;
    recorder.stop();
  } else startRecording();
});

$("editBtn").addEventListener("click", async () => {
  if (!selectedFile) return;
  const form = new FormData();
  form.append("video", selectedFile);
  form.append("mode", $("mode").value);
  form.append("threshold", $("threshold").value);
  form.append("min_silence", $("pause").value);
  form.append("speed", $("speed").value);
  form.append("effect", $("effect").value);
  form.append("subtitles", $("subtitles").value);
  form.append("auto_subtitles", $("autoSubtitles").checked ? "true" : "false");
  form.append("max_duration", $("maxDuration").value || "0");
  $("editBtn").disabled = true;
  $("progressWrap").hidden = false;
  $("result").hidden = true;
  $("progressText").textContent = "Analisi audio, sottotitoli ed effetti in corso…";
  $("progressText").style.color = "";
  try {
    const response = await fetch("/api/edit", { method: "POST", body: form });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || "Errore durante l'elaborazione.");
    }
    const blob = await response.blob();
    downloadBlob(blob, "AutoRec_editato.mp4");
    $("result").textContent = "✓ Video finale scaricato automaticamente sul PC. Se il browser lo richiede, autorizza il download.";
    $("result").hidden = false;
    $("progressText").textContent = "Montaggio completato.";
  } catch (err) {
    $("progressText").textContent = err.message;
    $("progressText").style.color = "#ff9c9c";
  } finally {
    $("editBtn").disabled = false;
  }
});


let thumbnailObjectUrl = null;
$("thumbnailBtn").addEventListener("click", async () => {
  if (!selectedFile) return;
  const form = new FormData();
  form.append("video", selectedFile);
  form.append("instructions", $("thumbnailInstructions").value);
  const button = $("thumbnailBtn");
  button.disabled = true;
  $("thumbnailStatus").hidden = false;
  $("thumbnailStatus").textContent = "Analisi dei fotogrammi e creazione della miniatura in corso…";
  $("thumbnailStatus").classList.remove("error");
  $("thumbnailPreview").hidden = true;
  try {
    const response = await fetch("/api/thumbnail", { method: "POST", body: form });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || "Errore durante la creazione della miniatura.");
    }
    const blob = await response.blob();
    if (thumbnailObjectUrl) URL.revokeObjectURL(thumbnailObjectUrl);
    thumbnailObjectUrl = URL.createObjectURL(blob);
    $("thumbnailImage").src = thumbnailObjectUrl;
    $("thumbnailDownload").href = thumbnailObjectUrl;
    $("thumbnailPreview").hidden = false;
    $("thumbnailStatus").textContent = "Miniatura pronta! Controlla l'anteprima e scarica il JPG.";
  } catch (err) {
    $("thumbnailStatus").textContent = err.message;
    $("thumbnailStatus").classList.add("error");
  } finally {
    button.disabled = false;
  }
});
