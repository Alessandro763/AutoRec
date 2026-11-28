const $ = id => document.getElementById(id);
let recorder = null, chunks = [], mediaStream = null, micStream = null;
let audioContext = null, timerInterval = null, startedAt = 0, selectedFile = null;

function formatTime(seconds) {
  const m = Math.floor(seconds / 60).toString().padStart(2, "0");
  const s = Math.floor(seconds % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}
function setFile(file) {
  if (!file) return;
  selectedFile = file;
  $("fileName").textContent = file.name;
  $("fileInfo").textContent = `${(file.size / 1024 / 1024).toFixed(1)} MB · pronto per l'editing`;
  $("editBtn").disabled = false;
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
$("mode").addEventListener("change", e => $("speedWrap").style.opacity = e.target.value === "speed" ? "1" : ".45");

async function startRecording() {
  if (!navigator.mediaDevices?.getDisplayMedia) {
    alert("La registrazione schermo non è supportata da questo browser. Usa una versione recente di Chrome o Edge.");
    return;
  }
  try {
    const height = $("resolution").value;
    const video = { frameRate: Number($("fps").value) };
    if (height !== "native") video.height = { ideal: Number(height) };
    mediaStream = await navigator.mediaDevices.getDisplayMedia({ video, audio: true });
    const tracks = [...mediaStream.getVideoTracks()];
    audioContext = new AudioContext();
    const destination = audioContext.createMediaStreamDestination();
    let hasAudioInput = false;

    const sharedAudio = mediaStream.getAudioTracks();
    if (sharedAudio.length) {
      const sharedStream = new MediaStream(sharedAudio);
      audioContext.createMediaStreamSource(sharedStream).connect(destination);
      hasAudioInput = true;
    }
    if ($("mic").checked) {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioContext.createMediaStreamSource(micStream).connect(destination);
      hasAudioInput = true;
    }
    if (!hasAudioInput) {
      const oscillator = audioContext.createOscillator();
      const gain = audioContext.createGain();
      gain.gain.value = 0;
      oscillator.connect(gain).connect(destination);
      oscillator.start();
    }
    tracks.push(destination.stream.getAudioTracks()[0]);
    const combined = new MediaStream(tracks);
    const mime = MediaRecorder.isTypeSupported("video/webm;codecs=vp9,opus")
      ? "video/webm;codecs=vp9,opus" : "video/webm";
    recorder = new MediaRecorder(combined, { mimeType: mime });
    chunks = [];
    recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = () => {
      const blob = new Blob(chunks, { type: "video/webm" });
      setFile(new File([blob], `AutoRec_${new Date().toISOString().replace(/[:.]/g, "-")}.webm`, { type: "video/webm" }));
      cleanupRecording();
      $("recordTitle").textContent = "Registrazione completata";
      $("recordHint").textContent = "Il video è pronto per l'auto-editing";
      $("recordBtn").innerHTML = '<span class="button-dot"></span> Avvia registrazione';
      $("timer").textContent = formatTime((Date.now() - startedAt) / 1000);
    };
    mediaStream.getVideoTracks()[0].addEventListener("ended", () => {
      if (recorder?.state === "recording") recorder.stop();
    });
    recorder.start(1000);
    startedAt = Date.now();
    $("recordTitle").textContent = "Registrazione in corso";
    $("recordHint").textContent = "Puoi interromperla in qualsiasi momento";
    $("recordBtn").textContent = "■  Ferma registrazione";
    timerInterval = setInterval(() => $("timer").textContent = formatTime((Date.now() - startedAt) / 1000), 500);
  } catch (err) {
    cleanupRecording();
    if (err.name !== "NotAllowedError") alert(`Impossibile avviare la registrazione: ${err.message}`);
  }
}
function cleanupRecording() {
  clearInterval(timerInterval);
  mediaStream?.getTracks().forEach(t => t.stop());
  micStream?.getTracks().forEach(t => t.stop());
  audioContext?.close();
  mediaStream = micStream = audioContext = null;
  $("recordBtn").disabled = false;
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
  $("editBtn").disabled = true;
  $("progressWrap").hidden = false;
  $("result").hidden = true;
  $("progressText").textContent = "Analisi audio e montaggio in corso…";
  try {
    const response = await fetch("/api/edit", { method: "POST", body: form });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || "Errore durante l'elaborazione.");
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url; link.download = "AutoRec_editato.mp4";
    $("result").innerHTML = '✓ Video pronto. <a href="#">Scarica MP4</a>';
    $("result").querySelector("a").addEventListener("click", e => {
      e.preventDefault(); link.click();
    });
    $("result").hidden = false;
    $("progressText").textContent = "Montaggio completato.";
  } catch (err) {
    $("progressText").textContent = err.message;
    $("progressText").style.color = "#ff9c9c";
  } finally {
    $("editBtn").disabled = false;
  }
});
