import {byId, node, notice, get, post, fill, markPage} from "./client.js";
import {drawPhoto} from "./canvas.js";

const frameMenu = byId("frame");
const modelMenu = byId("model");
const image = byId("image");
const canvas = byId("boxes");
const labels = byId("labels");
const handoff = new URLSearchParams(location.search);
let catalog, review;
let selection = 0;
let drawStart, drawEnd;
let busy = false;

const selectedFrame = () => catalog.frames.find(item => item.id === Number(frameMenu.value));
const selectedModel = () => catalog.models.find(item => item.id === modelMenu.value);
const modelFrame = () => ({model: modelMenu.value, frame: Number(frameMenu.value)});
const reviewInfo = () => ({...modelFrame(), reviewer: byId("reviewer").value,
  notes: byId("review-notes").value, reviewed_empty: byId("empty").checked});

async function action(callback) {
  if (busy) return;
  busy = true;
  notice();
  try {
    await callback();
  } catch (error) {
    notice(error.message, true);
  } finally {
    busy = false;
  }
}

async function refresh(frame, media) {
  catalog = await get("/api/dataset");
  fill(frameMenu, catalog.frames.map(item => [String(item.id), item.image_id + " · " + item.source_id + " · " + item.split]),
    "Choose a catalog image", frame === undefined ? undefined : String(frame));
  fill(modelMenu, catalog.models.map(item => [item.id, item.id + " · " + item.training_status]), null);
  fill(byId("media"), catalog.media.map(item => [String(item.id),
    item.path.split(/[\\/]/).at(-1) + " · " + item.source_id]), "Choose a recording",
    media === undefined ? undefined : String(media));
  fill(byId("attach-source"), catalog.sources.map(item => [item.id, item.title + " · " + item.split]), "Choose a source");
  await loadReview();
}

async function loadReview() {
  const generation = ++selection;
  const frame = selectedFrame();
  const model = selectedModel();
  byId("comparison").hidden = byId("review-panel").hidden = !frame || !model;
  byId("select-image").disabled = !frame || frame.selected;
  byId("suitability").disabled = !frame;
  byId("image-info").textContent = frame ? [frame.path.split(/[\\/]/).at(-1), frame.group_id, frame.split,
    frame.selected ? "Model copy ready" : "Original image",
    frame.source_seconds == null ? null : "Source time " + frame.source_seconds.toFixed(3) + " s",
    frame.crop_xyxy ? "Crop " + frame.crop_xyxy : null].filter(Boolean).join(" · ") : "";
  if (!frame || !model) return;
  byId("suitability").value = frame.review;
  fill(byId("box-class"), model.classes.map((name, index) => [String(index), name.replaceAll("_", " ")]), null);
  labels.value = "";
  review = null;
  byId("suggestions").checked = false;
  byId("suggestions").disabled = true;
  byId("review-status").textContent = "Loading annotations…";
  byId("history").replaceChildren();
  const ready = get("/api/dataset/review", {frame: frame.id, model: model.id});
  image.src = "/api/dataset/image?" + new URLSearchParams({frame: frame.id});
  const [data] = await Promise.all([ready, image.decode()]);
  if (generation !== selection) return;
  review = data;
  const current = data.history[0];
  labels.value = data.label_present ? current?.yolo_text ?? "" : "";
  byId("empty").checked = !!current?.reviewed_empty && data.label_present;
  byId("review-status").textContent = data.external_edit ? "The model label file has external edits to import." :
    (data.label_present && current ? "Current reviewed revision " + current.id : "This model has no current reviewed label.");
  byId("import-external").hidden = !data.external_edit;
  byId("suggestions").disabled = !data.predictions.length;
  byId("suggestions").checked = false;
  byId("image-dimensions").textContent = image.naturalWidth + " × " + image.naturalHeight + " px";
  byId("history").replaceChildren(...data.history.map(item => {
    const details = node("details");
    const summary = "Revision " + item.id + " · " + item.reviewer + " · " + item.created_at +
      (item.source_revision_id ? " · From revision " + item.source_revision_id : "");
    details.append(node("summary", summary), node("pre", item.reviewed_empty ? "Reviewed empty" : item.yolo_text));
    if (item.notes) details.append(node("p", item.notes, "muted"));
    return details;
  }));
  if (!data.history.length) byId("history").append(node("p", "No reviewed revisions yet.", "muted"));
  fill(byId("foreign-revision"), data.foreign.map(item => [String(item.id),
    item.annotation_set_id + " · revision " + item.id + " · " + item.reviewer]), "Choose a source revision");
  byId("import-revision").disabled = !data.foreign.length;
  draw();
}

function parseLabels() {
  return labels.value.trim().split("\n").map(line => line.trim().split(/\s+/).map(Number))
    .filter(row => row.length === 5 && row.every(Number.isFinite));
}

function draw() {
  if (!image.complete || !image.naturalWidth) return;
  const width = image.naturalWidth;
  const height = image.naturalHeight;
  const model = selectedModel();
  const boxes = Object.fromEntries(parseLabels().map(([cls, x, y, w, h], index) => [
    (model.classes[cls] ?? "?").replaceAll("_", " ") + " " + (index + 1),
    [(x - w / 2) * width, (y - h / 2) * height, (x + w / 2) * width, (y + h / 2) * height],
  ]));
  if (drawStart && drawEnd) boxes["New box"] = corners().map((value, i) => value * (i % 2 ? height : width));
  const detections = byId("suggestions").checked ? review.predictions.flatMap(prediction =>
    prediction.detections_xyxy_conf_class.map(([x1, y1, x2, y2, confidence, cls]) => ({
      class: prediction.class_names[cls] ?? "Unknown", confidence, frame_xyxy: [x1, y1, x2, y2],
    }))) : undefined;
  drawPhoto(canvas, image, {zones: boxes, detections});
  byId("box-status").textContent = detections?.length ? detections.length + " suggestions · " +
    review.predictions.map(item => item.weights_sha256.slice(0, 12)).join(", ") :
    "Drag to add a box using the selected class.";
}

function position(event) {
  const bounds = canvas.getBoundingClientRect();
  const scale = Math.min(bounds.width / canvas.width, bounds.height / canvas.height);
  const width = canvas.width * scale;
  const height = canvas.height * scale;
  const x = (event.clientX - bounds.left - (bounds.width - width) / 2) / width;
  const y = (event.clientY - bounds.top - (bounds.height - height) / 2) / height;
  return [Math.max(0, Math.min(1, x)), Math.max(0, Math.min(1, y))];
}

function corners() {
  return [Math.min(drawStart[0], drawEnd[0]), Math.min(drawStart[1], drawEnd[1]),
    Math.max(drawStart[0], drawEnd[0]), Math.max(drawStart[1], drawEnd[1])];
}

canvas.addEventListener("pointerdown", event => {
  if (!review || event.button !== 0) return;
  canvas.setPointerCapture(event.pointerId);
  drawStart = drawEnd = position(event);
});
canvas.addEventListener("pointermove", event => {
  if (!drawStart) return;
  drawEnd = position(event);
  draw();
});
canvas.addEventListener("pointercancel", () => {
  drawStart = drawEnd = null;
  draw();
});
canvas.addEventListener("pointerup", event => {
  if (!drawStart) return;
  drawEnd = position(event);
  const [left, top, right, bottom] = corners();
  const coordinates = [(left + right) / 2, (top + bottom) / 2, right - left, bottom - top];
  if (coordinates[2] >= .002 && coordinates[3] >= .002) {
    labels.value = [labels.value.trim(), [byId("box-class").value,
      ...coordinates.map(value => value.toFixed(8))].join(" ")].filter(Boolean).join("\n") + "\n";
    byId("empty").checked = false;
  }
  drawStart = drawEnd = null;
  draw();
});

function submit(id, callback) {
  byId(id).addEventListener("submit", event => {
    event.preventDefault();
    action(() => callback(event.currentTarget));
  });
}

markPage();
frameMenu.addEventListener("change", () => loadReview().catch(error => notice(error.message, true)));
modelMenu.addEventListener("change", () => {
  byId("export-result").textContent = "";
  loadReview().catch(error => notice(error.message, true));
});
labels.addEventListener("input", () => {
  if (labels.value.trim()) byId("empty").checked = false;
  draw();
});
byId("suggestions").addEventListener("change", draw);
byId("undo-box").addEventListener("click", () => {
  labels.value = labels.value.trim().split("\n").slice(0, -1).join("\n");
  draw();
});
byId("label-file").addEventListener("change", event => action(async () => {
  const file = event.target.files[0];
  if (!file) return;
  labels.value = await file.text();
  byId("empty").checked = false;
  event.target.value = "";
  draw();
}));
byId("select-image").addEventListener("click", () => action(async () => {
  const result = await post("/api/dataset/select", modelFrame());
  await refresh();
  notice(result.image_id + " copied into the model workspace.");
}));
byId("suitability").addEventListener("change", event => action(async () => {
  await post("/api/dataset/suitability", {...modelFrame(), decision: event.target.value});
  await refresh();
}));
submit("source-form", async form => {
  await post("/api/dataset/source", Object.fromEntries(new FormData(form)));
  form.reset();
  await refresh();
  notice("Source registered.");
});
submit("attach-form", async () => {
  const result = await post("/api/dataset/recording", {recording: handoff.get("recording"),
    source: byId("attach-source").value});
  await refresh(undefined, result.media);
  notice("Recording registered. Copy the selected frame to continue.");
});
submit("copy-form", async () => {
  const crop = byId("crop").value.trim();
  const result = await post("/api/dataset/frame", {media: Number(byId("media").value),
    index: Number(byId("decoded-index").value), crop: crop ? crop.split(/[,\s]+/).map(Number) : null});
  await refresh(result.frame);
  notice(result.image_id + " copied into the model workspace.");
});
submit("review-form", async () => {
  const result = await post("/api/dataset/labels", {...reviewInfo(), text: labels.value});
  await loadReview();
  notice("Saved reviewed revision " + result.revision + ".");
});
for (const command of ["import-external", "import-revision"]) {
  byId(command).addEventListener("click", () => action(async () => {
    if (!byId("review-form").reportValidity()) return;
    const data = reviewInfo();
    if (command === "import-revision") data.revision = Number(byId("foreign-revision").value);
    const result = await post("/api/dataset/" + command, data);
    await loadReview();
    notice("Imported reviewed revision " + result.revision + ".");
  }));
}
submit("export-form", async () => {
  const result = await post("/api/dataset/export", {model: modelMenu.value, version: byId("export-version").value});
  byId("export-result").textContent = result.dataset + " · " + result.by_split.train +
    " train · " + result.by_split.val + " validation";
  notice("Export passed trainer preflight.");
});

if (handoff.has("recording")) {
  byId("capture-frame").open = true;
  byId("attach-form").hidden = false;
  byId("decoded-index").value = handoff.get("index") ?? 0;
}
refresh().catch(error => notice(error.message, true));
