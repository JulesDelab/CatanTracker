const field = id => document.getElementById(id);
const source = field("source");
const reference = field("reference");
const kernels = ["gaussianKernel", "medianKernel"];
const pixelSliders = ["bilateralDiameter", "bilateralSpace"];
const sliders = [...kernels, "sigma", "tolerance", "change", ...pixelSliders, "bilateralColor"];
const previews = ["filtered", "mask"];
const filterNames = {none: "No filter", gaussian: "Gaussian", median: "Median", bilateral: "Bilateral"};
const photoState = {reference: {revision: 0}, source: {revision: 0}};
const defaults = {
  gaussianKernel: 11, sigma: 1.5, medianKernel: 5,
  tolerance: 19, change: 28, color: "#000000",
  bilateralDiameter: 7, bilateralColor: 25, bilateralSpace: 5,
};
const maxBytes = 20 * 1024 * 1024;
let colorSelected = false;
let inputRevision = 0;
let revision = 0;
let timer;
let rendering = false;

function notice(message, error = false) {
  field("filter-notice").textContent = message;
  field("filter-notice").classList.toggle("error", error);
}

function mode() {
  return document.querySelector('input[name="mode"]:checked').value;
}

function chooseMode(value) {
  document.querySelector(`input[name="mode"][value="${value}"]`).checked = true;
}

function activeFilter() {
  return document.querySelector('input[name="filter"]:checked').value;
}

function updateControls() {
  for (const name of sliders) {
    const value = field(name).value;
    let display = value;
    if (kernels.includes(name)) display = `${value} × ${value}`;
    if (pixelSliders.includes(name)) display = `${value} px`;
    if (name === "sigma") display = `${Number(value).toFixed(1)} px`;
    field(`${name}-value`).textContent = display;
  }
  field("hex-value").textContent = colorSelected ? field("color").value.toUpperCase() : "Choose a color";
  const method = activeFilter();
  for (const name of ["gaussian", "median", "bilateral"]) field(`${name}-controls`).hidden = method !== name;
  field("color-controls").hidden = mode() === "change";
  field("change-controls").hidden = mode() === "color";
}

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const {error} = await response.json();
    throw new Error(error ?? "The playground could not read the request.");
  }
  return response;
}

function clearResults() {
  for (const id of previews) {
    field(id).hidden = true;
    field(id).removeAttribute("src");
    field(`save-${id}`).removeAttribute("href");
    field(`save-${id}`).hidden = true;
  }
}

async function previewPhoto(side) {
  const state = photoState[side];
  const current = field(side).value;
  const query = new URLSearchParams({source: current, view: field("view").value});
  const key = current ? query.toString() : "";
  if (key === state.key) return;
  state.key = key;
  const job = ++state.revision;
  const photo = field(`${side}-photo`);
  const status = field(`${side}-status`);
  photo.hidden = true;
  photo.removeAttribute("src");
  if (state.url) {
    URL.revokeObjectURL(state.url);
    state.url = null;
  }

  if (side === "source") field("filter-dimensions").textContent = "";
  status.hidden = false;
  status.textContent = current ? "Loading photo…" : `Choose a ${side} image.`;
  if (!current) return;
  try {
    const response = await request(`/api/filters/photo?${query}`);
    const image = await response.blob();
    if (job !== state.revision) return;
    state.url = URL.createObjectURL(image);
    photo.src = state.url;
    await photo.decode();
    if (job !== state.revision) return;
    photo.hidden = false;
    status.hidden = true;
    if (side === "source") {
      field("filter-dimensions").textContent = `Source · ${photo.naturalWidth} × ${photo.naturalHeight} px`;
    }
  } catch (error) {
    if (job === state.revision) {
      state.key = undefined;
      status.textContent = error.message;
    }
  }
}

function changeImage(...sides) {
  clearResults();
  field("pixel-info").textContent = "Click a photo to sample a pixel.";
  for (const side of sides) previewPhoto(side);
  schedule();
}

function schedule() {
  revision += 1;
  updateControls();
  clearTimeout(timer);
  const ready = Boolean(source.value && (mode() === "color" || reference.value)
    && (mode() === "change" || colorSelected));
  field("filter-form").querySelector('button[type="submit"]').disabled = !ready;
  if (ready) timer = setTimeout(render, 120);
  else {
    clearResults();
    notice(!source.value ? "Choose a source image to start."
      : mode() !== "color" && !reference.value ? "Choose a reference image." : "Choose or sample a color.");
  }
}

function currentSettings() {
  return {
    source: source.value,
    reference: reference.value || null,
    view: field("view").value,
    mode: mode(),
    color: colorSelected ? field("color").value : null,
    clean: field("clean").checked,
    filter: activeFilter(),
    ...Object.fromEntries(sliders.map(name => [name, Number(field(name).value)])),
  };
}

async function render() {
  if (rendering || field("filter-form").querySelector('button[type="submit"]').disabled) return;
  rendering = true;
  const job = revision;
  const settings = currentSettings();
  notice("Processing…");
  try {
    const response = await request("/api/filters/process", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(settings),
    });
    const result = await response.json();
    if (job !== revision) return;
    const method = settings.filter;
    field("filtered-method").textContent = filterNames[method];
    field("filtered").alt = method === "none" ? "Unfiltered source image" : `${filterNames[method]}-filtered source image`;
    field("save-filtered").download = method === "none" ? "catan-source.png" : `catan-${method}.png`;
    for (const id of previews) {
      const url = `data:image/png;base64,${result[id]}`;
      field(id).src = url;
      field(id).hidden = false;
      const link = field(`save-${id}`);
      link.href = url;
      link.hidden = false;
    }
    notice(`${result.coverage}% mask coverage · ${result.elapsed} ms OpenCV`);
  } catch (error) {
    if (job === revision) {
      clearResults();
      notice(error.message, true);
    }
  } finally {
    rendering = false;
    if (job !== revision) {
      clearTimeout(timer);
      timer = setTimeout(render, 0);
    }
  }
}

function samplePixel(event) {
  const photo = event.currentTarget;
  const bounds = photo.getBoundingClientRect();
  const width = photo.naturalWidth;
  const height = photo.naturalHeight;
  if (!width || !height) return;
  const scale = Math.min(bounds.width / width, bounds.height / height);
  const x = Math.floor((event.clientX - bounds.left - (bounds.width - width * scale) / 2) / scale);
  const y = Math.floor((event.clientY - bounds.top - (bounds.height - height * scale) / 2) / scale);
  if (x < 0 || y < 0 || x >= width || y >= height) return;

  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 1;
  const context = canvas.getContext("2d", {willReadFrequently: true});
  context.drawImage(photo, x, y, 1, 1, 0, 0, 1, 1);
  const rgb = Array.from(context.getImageData(0, 0, 1, 1).data).slice(0, 3);
  colorSelected = true;
  field("color").value = `#${rgb.map(value => value.toString(16).padStart(2, "0")).join("")}`;
  field("pixel-info").textContent = `RGB ${rgb.join(", ")} · (${x}, ${y})`;
  if (mode() === "change") chooseMode(reference.value ? "both" : "color");
  schedule();
}

async function upload(input, select) {
  const file = input.files[0];
  if (!file) return;
  const generation = inputRevision;
  input.disabled = true;
  try {
    if (!file.size || file.size > maxBytes) throw new Error("Choose a PNG or JPEG up to 20 MiB.");
    notice("Uploading image…");
    const response = await request(`/api/filters/upload?name=${encodeURIComponent(file.name)}`, {
      method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file,
    });
    const {id} = await response.json();
    if (generation !== inputRevision) return;
    for (const menu of [source, reference]) {
      if (![...menu.options].some(item => item.value === id)) menu.add(new Option(file.name, id));
    }
    select.value = id;
    select.disabled = false;
    changeImage(select === source ? "source" : "reference");
  } catch (error) {
    notice(error.message, true);
  } finally {
    input.disabled = false;
    input.value = "";
  }
}

field("open-filter-library").addEventListener("click", async () => {
  const generation = inputRevision;
  try {
    const response = await request("/api/filters/options");
    const options = await response.json();
    if (generation !== inputRevision) return;
    field("runtime").lastChild.textContent = `OpenCV ${options.opencv} · Local`;
    for (const {id, name} of options.samples) {
      for (const menu of [source, reference]) {
        if (![...menu.options].some(item => item.value === id)) menu.add(new Option(name, id));
      }
    }
    for (const item of options.settings) addExperiment(item);
    field("filter-settings").focus();
  } catch (error) {
    if (generation === inputRevision) notice(error.message, true);
  }
});

for (const name of sliders) field(name).addEventListener("input", schedule);
field("color").addEventListener("input", () => {
  colorSelected = true;
  field("pixel-info").textContent = "Click a photo to sample a pixel.";
  schedule();
});
source.addEventListener("change", () => {
  ++inputRevision;
  changeImage("source");
});
reference.addEventListener("change", () => {
  ++inputRevision;
  changeImage("reference");
});
field("view").addEventListener("change", () => changeImage("reference", "source"));
field("clean").addEventListener("change", schedule);
for (const radio of document.querySelectorAll('input[name="mode"], input[name="filter"]')) {
  radio.addEventListener("change", schedule);
}
for (const photo of document.querySelectorAll(".sampleable")) photo.addEventListener("click", samplePixel);
field("source-file").addEventListener("change", event => upload(event.currentTarget, source));
field("reference-file").addEventListener("change", event => upload(event.currentTarget, reference));
function resetFilters() {
  ++inputRevision;
  source.value = reference.value = field("filter-settings").value = field("filter-name").value = "";
  field("view").value = "full";
  for (const [name, value] of Object.entries(defaults)) field(name).value = value;
  document.querySelector('input[name="filter"][value="none"]').checked = true;
  field("clean").checked = colorSelected = false;
  field("filtered-method").textContent = "";
  chooseMode("color");
  changeImage("reference", "source");
}
field("reset").addEventListener("click", resetFilters);

const experiments = new Map();

function addExperiment(item) {
  if (experiments.has(item.id)) return;
  experiments.set(item.id, item);
  field("filter-settings").add(new Option(item.name, item.id));
}

field("filter-settings").addEventListener("change", event => {
  const item = experiments.get(event.target.value);
  if (!item) return resetFilters();
  ++inputRevision;
  const settings = item.settings;
  field("filter-name").value = item.name;
  source.value = settings.source;
  reference.value = settings.reference ?? "";
  field("view").value = settings.view;
  field("color").value = settings.color ?? defaults.color;
  colorSelected = Boolean(settings.color);
  field("clean").checked = settings.clean;
  for (const name of sliders) field(name).value = settings[name] ?? defaults[name];
  for (const radio of document.querySelectorAll('input[name="mode"], input[name="filter"]')) {
    radio.checked = radio.value === settings[radio.name];
  }
  changeImage("source", "reference");
});

field("filter-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (field("filter-form").querySelector('button[type="submit"]').disabled) return;
  const generation = inputRevision;
  try {
    const response = await request("/api/filters/settings", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({name: field("filter-name").value, settings: currentSettings()}),
    });
    const item = await response.json();
    addExperiment(item);
    if (generation !== inputRevision) return;
    field("filter-settings").value = item.id;
    notice(`Saved ${item.name}.`);
  } catch (error) {
    notice(error.message, true);
  }
});

resetFilters();
