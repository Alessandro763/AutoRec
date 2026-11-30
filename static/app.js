const $ = (id) => document.getElementById(id);
let greenImage = null;
let uploadedImageId = null;

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => node.classList.remove("show"), 2800);
}

function showView(name) {
  document.querySelectorAll(".view").forEach(v => v.classList.remove("active"));
  document.querySelectorAll(".nav").forEach(v => v.classList.toggle("active", v.dataset.view === name));
  const target = $(`view-${name}`);
  if (target) target.classList.add("active");
}

document.querySelectorAll(".nav").forEach(button => button.addEventListener("click", () => showView(button.dataset.view)));
document.querySelectorAll("[data-go]").forEach(button => button.addEventListener("click", () => showView(button.dataset.go)));

async function api(url, options = {}) {
  const response = await fetch(url, options);
  const raw = await response.text();
  let data = {};
  try { data = raw ? JSON.parse(raw) : {}; } catch { data = { detail: raw }; }
  if (!response.ok) throw new Error(data.detail || `Errore HTTP ${response.status}`);
  return data;
}

async function refreshProjects() {
  try {
    const data = await api("/api/projects");
    const host = $("projectsList");
    host.innerHTML = "";
    if (!data.projects.length) {
      host.innerHTML = '<div class="empty">Ancora nessun progetto. Creane uno per iniziare.</div>';
      return;
    }
    data.projects.forEach(project => {
      const card = document.createElement("div");
      card.className = "project-item";
      const title = document.createElement("strong");
      title.textContent = project.name;
      const desc = document.createElement("small");
      desc.textContent = project.description || "Nessuna descrizione";
      card.append(title, desc);
      host.appendChild(card);
    });
  } catch (error) {
    toast(`Errore caricamento progetti: ${error.message}`);
  }
}

$("newProjectBtn").addEventListener("click", () => $("projectDialog").showModal());
$("projectForm").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: $("projectName").value,
        description: $("projectDescription").value,
        project_type: "movie"
      })
    });
    $("projectDialog").close();
    $("projectName").value = "";
    $("projectDescription").value = "";
    await refreshProjects();
    toast("Progetto creato!");
  } catch (error) {
    toast(error.message);
  }
});

async function upload(file) {
  const form = new FormData();
  form.append("file", file);
  return api("/api/upload", { method: "POST", body: form });
}

$("imageFile").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  $("imageFileInfo").textContent = `Selezionato: ${file.name} · ${(file.size / 1048576).toFixed(1)} MB`;
});

$("imagePrepare").addEventListener("click", async () => {
  const file = $("imageFile").files[0];
  if (!file) return toast("Seleziona prima una fotografia.");
  if (!$("imagePrompt").value.trim()) return toast("Descrivi il movimento desiderato.");
  $("imagePrepare").disabled = true;
  try {
    const result = await upload(file);
    uploadedImageId = result.id;
    $("imageNotice").textContent = `Foto caricata correttamente (ID ${result.id}). La generazione richiede ancora il collegamento del modello video e di una GPU.`;
    toast("Caricamento completato.");
  } catch (error) {
    toast(error.message);
  } finally {
    $("imagePrepare").disabled = false;
  }
});

$("textGenerate").addEventListener("click", () => {
  if (!$("textPrompt").value.trim()) return toast("Scrivi prima la descrizione della scena.");
  $("textNotice").textContent = "Descrizione pronta. Per generare il video dobbiamo collegare un modello AI video e una GPU: questa versione non finge di averlo generato.";
  toast("Prompt preparato: generazione AI da configurare.");
});

$("editorPrepare").addEventListener("click", () => {
  const prompt = $("editPrompt").value.trim();
  if (!prompt) return toast("Scrivi le modifiche che desideri.");
  const result = $("editorResult");
  result.hidden = false;
  result.textContent = `Istruzione salvata per il prossimo modulo AI: “${prompt}”. Nessuna modifica video è stata applicata in questa versione.`;
});

$("greenFile").addEventListener("change", event => {
  const file = event.target.files[0];
  if (!file) return;
  if (!file.type.startsWith("image/")) return toast("Seleziona un'immagine.");
  const url = URL.createObjectURL(file);
  const img = new Image();
  img.onload = () => {
    greenImage = img;
    $("greenPlaceholder").hidden = true;
    drawGreenScreen();
    URL.revokeObjectURL(url);
  };
  img.onerror = () => toast("Impossibile leggere l'immagine.");
  img.src = url;
});

function drawGreenScreen() {
  if (!greenImage) return;
  const canvas = $("greenCanvas");
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const maxWidth = 1200;
  const scale = Math.min(1, maxWidth / greenImage.width);
  canvas.width = Math.round(greenImage.width * scale);
  canvas.height = Math.round(greenImage.height * scale);
  ctx.drawImage(greenImage, 0, 0, canvas.width, canvas.height);
  const image = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const pixels = image.data;
  const tolerance = Number($("tolerance").value);
  const softness = Number($("softness").value);
  const bg = $("backgroundColor").value;
  const br = parseInt(bg.slice(1, 3), 16);
  const bgc = parseInt(bg.slice(3, 5), 16);
  const bb = parseInt(bg.slice(5, 7), 16);

  for (let i = 0; i < pixels.length; i += 4) {
    const r = pixels[i], g = pixels[i + 1], b = pixels[i + 2];
    const greenStrength = g - Math.max(r, b);
    if (g > 65 && greenStrength > tolerance * 0.35) {
      const alpha = softness === 0 ? 0 : Math.max(0, Math.min(255, 255 - ((greenStrength - tolerance) / Math.max(1, softness)) * 255));
      if (alpha <= 8) {
        pixels[i] = br; pixels[i + 1] = bgc; pixels[i + 2] = bb; pixels[i + 3] = 255;
      } else {
        const blend = alpha / 255;
        pixels[i] = Math.round(r * blend + br * (1 - blend));
        pixels[i + 1] = Math.round(g * blend + bgc * (1 - blend));
        pixels[i + 2] = Math.round(b * blend + bb * (1 - blend));
        pixels[i + 3] = 255;
      }
    }
  }
  ctx.putImageData(image, 0, 0);
  $("greenDownload").disabled = false;
}

$("greenApply").addEventListener("click", () => {
  if (!greenImage) return toast("Carica prima un'immagine.");
  drawGreenScreen();
  toast("Chroma key applicato.");
});
["tolerance", "softness", "backgroundColor"].forEach(id => $(id).addEventListener("input", () => {
  if (greenImage) drawGreenScreen();
}));
$("greenDownload").addEventListener("click", () => {
  const canvas = $("greenCanvas");
  if (!canvas.width) return;
  canvas.toBlob(blob => {
    if (!blob) return toast("Esportazione non riuscita.");
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "cinema-ai-green-screen.png";
    link.click();
    URL.revokeObjectURL(url);
  }, "image/png");
});

(async function init() {
  try {
    const health = await api("/api/health");
    $("serverStatus").textContent = health.status === "ok" ? "Server connesso" : "Server non disponibile";
    $("serverStatus").previousElementSibling.style.background = health.status === "ok" ? "#63d6a0" : "#e8b65b";
  } catch {
    $("serverStatus").textContent = "Server non raggiungibile";
  }
  await refreshProjects();
})();
