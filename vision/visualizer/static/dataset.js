import {byId, node, notice, request, get as requestGet, post as requestPost, fill, markPage, phaseNames} from "./client.js";
import {drawPhoto} from "./canvas.js";
import {clearGrid, gridChanged, gridSubmission, openGrid} from "./grid.js";

const frameMenu = byId("frame");
const modelMenu = byId("model");
const boardSource = byId("board-source");
const boardGame = byId("board-game");
const boardFiles = byId("board-files");
const boardStatus = byId("board-status");
const image = byId("image");
const canvas = byId("boxes");
const labels = byId("labels");
const proposalMenu = byId("proposal-select");
const markerImage = byId("marker-image");
const handoff = new URLSearchParams(location.search);
const inspectedPhoto = handoff.get("image");
let catalog, catalogId, review, imageUrl;
let handoffAttached = false;
const get = (path, query) => requestGet(path, {...query, catalog: catalogId});
const post = (path, data) => requestPost(path, {...data, catalog: catalogId});
let selection = 0;
let gesture, activeBox, marker, proposal, proposalResult;
let links = [], rejected = new Set();
let busy = false;
let loadedFrame = "", loadedModel = "";

const selectedFrame = () => catalog?.frames.find(item => item.id === Number(frameMenu.value));
const selectedModel = (id = modelMenu.value) => catalog?.models.find(item => item.id === id);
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
    if (!byId("grid-form").hidden && !byId("grid-panel").hidden) byId("grid-status").textContent = error.message;
  } finally {
    busy = false;
  }
}

async function refresh(frame = frameMenu.value, media = byId("media").value, model = modelMenu.value) {
  const generation = selection;
  catalog = await get("/api/dataset");
  if (generation !== selection) {
    frame = frameMenu.value;
    model = modelMenu.value;
  }
  await populate(frame, media, model);
}

function frameSplit(item) {
  return item.split === "test" ? "held-out test" : item.board_file ? "training pool" : item.split;
}

function showGameField() {
  byId("game-field").hidden = boardGame.disabled = !!boardSource.value;
}

function showBoardInput() {
  const copy = !!inspectedPhoto && byId("board-input").value === "image";
  byId("board-handoff").hidden = !copy;
  byId("board-files-field").hidden = byId("board-files-help").hidden = boardFiles.disabled = copy;
  byId("board-add").textContent = copy ? "Add this photo" : "Add images";
}

function showSplit() {
  const fixed = byId("split-mode").value === "catalog";
  const percent = byId("train-percent");
  byId("percent-field").hidden = percent.disabled = fixed;
  byId("seed-field").hidden = byId("split-seed").disabled = fixed;
  const summary = fixed ? "Use catalog defaults. New photo games default to train."
    : percent.validity.valid ? percent.value + "% training · " + (100 - percent.valueAsNumber) +
      "% validation, rounded to whole games with at least one game on each side."
    : "Enter a whole training percentage from 1 to 99.";
  byId("split-summary").textContent = summary + " Test games stay separate.";
  byId("export-result").hidden = true;
}

boardSource.onchange = showGameField;
for (const id of ["split-mode", "train-percent", "split-seed"]) byId(id).oninput = showSplit;

async function populate(frame, media, model) {
  fill(frameMenu, catalog.frames.map(item => [String(item.id), (item.board_file ?? item.image_id) +
    " · " + item.source_id + " · " + frameSplit(item)]),
    "Choose a catalog image", frame === undefined ? undefined : String(frame));
  fill(modelMenu, catalog.models.map(item => [item.id, item.title ?? item.id + " · Bounding boxes"]), "Choose a workflow", model);
  fill(byId("media"), catalog.media.map(item => [String(item.id),
    item.path.split(/[\\/]/).at(-1) + " · " + item.source_id]), "Choose a recording",
    media === undefined ? undefined : String(media));
  fill(byId("attach-source"), catalog.sources.map(item => [item.id, item.title + " · " + item.split]), "Choose a source");
  fill(boardSource, catalog.sources.map(item => [item.id, item.id + (item.split === "test" ? " · held-out test" : "")]), "New game");
  showGameField();
  byId("board-storage").textContent = "Numbered photos and labels.csv · " + catalog.board_folder;
  byId("refresh-csv").disabled = !catalog.frames.some(item => item.board_file);
  renderCaptureControls();
  await loadReview();
}

function renderCaptureControls() {
  const attach = handoff.has("recording") && !handoffAttached;
  byId("attach-form").hidden = !attach || !catalog.sources.length;
  byId("copy-form").hidden = attach || !catalog.media.length;
  byId("capture-help").textContent = attach
    ? (catalog.sources.length ? "Choose the game source for the recording from Video Processing."
      : "Register a game source below to attach the recording from Video Processing.")
    : catalog.media.length ? "Choose a recording and a decoded frame index before copying."
      : "To add a recording, open it in Video Processing and choose Copy frame to Dataset.";
}

function renderImageInfo(frame) {
  byId("image-info").hidden = !frame;
  byId("select-image").disabled = !frame || frame.selected;
  byId("image-info").textContent = frame ? [frame.board_file ?? frame.path.split(/[\\/]/).at(-1), frame.group_id, frameSplit(frame),
    frame.selected ? "Model copy ready" : "Original image",
    frame.source_seconds == null ? null : "Source time " + frame.source_seconds.toFixed(3) + " s",
    frame.crop_xyxy ? "Crop " + frame.crop_xyxy : null].filter(Boolean).join(" · ") : "";
}

async function loadReview() {
  const generation = ++selection;
  loadedFrame = frameMenu.value;
  loadedModel = modelMenu.value;
  clearGrid();
  const frame = selectedFrame();
  const model = selectedModel();
  byId("comparison").hidden = byId("review-panel").hidden = byId("annotation-tools").hidden = true;
  image.removeAttribute("src");
  if (imageUrl) URL.revokeObjectURL(imageUrl);
  imageUrl = undefined;
  canvas.width = 0;
  labels.value = "";
  review = gesture = activeBox = marker = proposal = proposalResult = null;
  links = [];
  rejected = new Set();
  byId("dataset-calibration").hidden = byId("marker-preview").hidden = true;
  byId("history").replaceChildren();
  byId("image-dimensions").textContent = "";
  byId("export-panel").hidden = !model;
  byId("export-model").textContent = model?.heads
    ? "Export " + model.title + " crops from approved frames. Use separate training and validation games."
    : model
    ? "Export " + model.id + " using reviewed training and validation images from independent games." : "";
  const help = byId("selection-help");
  help.textContent = !catalog ? "" : !catalog.frames.length ? "Add board images above or copy a recording frame below."
    : !frame ? "Choose a frame to review." : !model ? "Choose a workflow to load labels for this frame." : "Loading frame and labels…";
  help.hidden = !help.textContent;
  byId("frame-actions").hidden = !frame;
  renderImageInfo(frame);
  byId("suitability").disabled = !frame;
  if (frame) byId("suitability").value = frame.review;
  renderCalibration();
  if (!frame || !model) return;
  if (!model.heads) {
    fill(byId("box-class"), model.classes.map((name, index) => [String(index), name.replaceAll("_", " ")]), null);
    fill(byId("selected-class"), model.classes.map((name, index) => [String(index), name.replaceAll("_", " ")]), null);
  }
  byId("suggestions").checked = false;
  byId("suggestions").disabled = true;
  byId("review-status").textContent = "Loading annotations…";
  byId("history").replaceChildren();
  const url = "/api/dataset/image?" + new URLSearchParams({frame: frame.id, catalog: catalogId});
  let data, pixels;
  try {
    [data, pixels] = await Promise.all([get("/api/dataset/review", {frame: frame.id, model: model.id}),
      request(url).then(response => response.blob())]);
    if (generation !== selection) return;
    imageUrl = URL.createObjectURL(pixels);
    image.src = imageUrl;
    await image.decode();
  } catch (error) {
    if (generation === selection) {
      help.textContent = "Could not load the frame and labels.";
      throw error;
    }
    return;
  }
  if (generation !== selection) return;
  help.hidden = true;
  review = data;
  if (model.heads) {
    openGrid(image, model, data);
    return;
  }
  byId("comparison").hidden = byId("review-panel").hidden = byId("annotation-tools").hidden = false;
  const current = data.history[0];
  labels.value = data.label_present ? current?.yolo_text ?? "" : "";
  proposal = data.proposal;
  proposalResult = proposal?.id;
  links = current?.proposal_review?.run === proposal?.id && current?.proposal_review?.links?.length === parseLabels().length
    ? current.proposal_review.links : parseLabels().map(() => null);
  rejected = new Set(current?.proposal_review?.run === proposal?.id
    ? Object.keys(current?.proposal_review?.proposals ?? {}).filter(key => current.proposal_review.proposals[key] === "rejected")
    : []);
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
    if (item.proposal_review) {
      const values = Object.values(item.proposal_review.proposals);
      details.append(node("p", ["accepted", "corrected", "rejected"].map(key =>
        values.filter(value => value === key).length + " " + key).join(" · ") +
        " · " + item.proposal_review.manual_boxes + " manual boxes"));
      details.append(resultLink(item.proposal_review.run, "Original proposal run"));
    }
    return details;
  }));
  if (!data.history.length) byId("history").append(node("p", "No reviewed revisions yet.", "muted"));
  fill(byId("foreign-revision"), data.foreign.map(item => [String(item.id),
    item.annotation_set_id + " · revision " + item.id + " · " + item.reviewer]), "Choose a source revision");
  byId("import-revision").disabled = !data.foreign.length;
  renderCalibration();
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
  const toPixels = bounds => bounds.map((value, i) => value * (i % 2 ? height : width));
  const rows = parseLabels();
  const pending = pendingProposals();
  const boxes = rows.map((row, index) => ({
    label: (model.classes[row[0]] ?? "?").replaceAll("_", " "),
    bounds: toPixels(gesture?.index === index && gesture.bounds ? gesture.bounds : cornersFor(row)),
    selected: activeBox?.index === index,
  }));
  for (const box of pending) {
    boxes.push({label: `${box.class} · ${box.id}`, bounds: toPixels(
      gesture?.id === box.id && gesture.bounds ? gesture.bounds : cornersFor(box.yolo)),
      pending: true, selected: activeBox?.id === box.id});
  }
  if (gesture?.mode === "new" && gesture.bounds) boxes.push({label: "New box", bounds: toPixels(gesture.bounds)});
  const detections = byId("suggestions").checked ? review.predictions.flatMap(prediction =>
    prediction.detections_xyxy_conf_class.map(([x1, y1, x2, y2, confidence, cls]) => ({
      class: prediction.class_names[cls] ?? "Unknown", confidence, frame_xyxy: [x1, y1, x2, y2],
    }))) : undefined;
  drawPhoto(canvas, image, {annotations: boxes, detections});
  byId("proposal-queue").hidden = !pending.length;
  const selected = rows[activeBox?.index] ?? pending.find(box => box.id === activeBox?.id)?.yolo;
  byId("box-selection").hidden = !selected;
  if (selected) byId("selected-class").value = selected[0];
  byId("box-remove").textContent = activeBox?.id ? "Reject proposal" : "Remove box";
  const selectedProposal = activeBox?.id ?? proposalMenu.value;
  if (proposalMenu.options.length !== pending.length ||
      pending.some((box, i) => proposalMenu.options[i]?.value !== box.id)) {
    fill(proposalMenu, pending.map(box => [box.id, `${box.id} · ${box.color} ${box.class}`]), null, selectedProposal);
  }
  if (pending.some(box => box.id === selectedProposal)) proposalMenu.value = selectedProposal;
  byId("proposal-inspect").hidden = !proposalResult;
  if (proposalResult) byId("proposal-inspect").href = resultUrl(proposalResult);
  byId("box-status").textContent = (proposal ? `${pending.length} pending · ` : "") + `${rows.length} draft boxes` +
    (detections?.length ? ` · ${detections.length} checkpoint suggestions` : "") +
    ". Drag to draw or move. Use a corner handle to resize.";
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

function cornersFor([, x, y, w, h]) {
  return [x - w / 2, y - h / 2, x + w / 2, y + h / 2];
}

function pendingProposals() {
  return (proposal?.boxes ?? []).filter(box => !links.includes(box.id) && !rejected.has(box.id));
}

function writeBoxes(rows, ids) {
  links = ids;
  labels.value = rows.map(([cls, ...values]) => [cls, ...values.map(value => value.toFixed(8))].join(" ") + "\n").join("");
  if (rows.length) byId("empty").checked = false;
  draw();
}

function useProposals(ids) {
  const boxes = pendingProposals().filter(box => ids.includes(box.id));
  if (!boxes.length) return;
  const rows = parseLabels();
  activeBox = {index: rows.length};
  writeBoxes([...rows, ...boxes.map(box => box.yolo)], [...links, ...boxes.map(box => box.id)]);
}

function rejectProposal(id) {
  if (!id) return;
  rejected.add(id);
  activeBox = null;
  draw();
}

function removeBox(index) {
  const rows = parseLabels();
  if (index < 0 || index >= rows.length) return;
  if (links[index]) rejected.add(links[index]);
  links.splice(index, 1);
  rows.splice(index, 1);
  activeBox = null;
  writeBoxes(rows, links);
}

function hitBox(point) {
  const rows = parseLabels();
  const candidates = [...rows.map((row, index) => ({row, index})),
    ...pendingProposals().map(box => ({row: box.yolo, id: box.id}))].reverse();
  const isActive = candidate => !!activeBox && (candidate.id ? candidate.id === activeBox.id : candidate.index === activeBox.index);
  candidates.sort((first, second) => Number(isActive(second)) - Number(isActive(first)));
  const [x, y] = point;
  const [sx, sy] = [Math.min(.035, 14 / canvas.width), Math.min(.035, 14 / canvas.height)];
  for (const candidate of candidates) {
    const [l, t, r, b] = candidate.bounds = cornersFor(candidate.row);
    if (isActive(candidate)) {
      for (const [ix, iy] of [[0, 1], [2, 1], [0, 3], [2, 3]]) {
        if (Math.abs(x - candidate.bounds[ix]) <= sx && Math.abs(y - candidate.bounds[iy]) <= sy) {
          return {...candidate, mode: "resize", ix, iy};
        }
      }
    }
    if (l <= x && x <= r && t <= y && y <= b) return {...candidate, mode: "move"};
  }
  return {mode: "new"};
}

function dragBounds(input, [x, y]) {
  const [u, v] = input.start;
  const clamp = (n, low, high) => Math.max(low, Math.min(high, n));
  if (input.mode === "new") return [Math.min(x, u), Math.min(y, v), Math.max(x, u), Math.max(y, v)];
  const [l, t, r, b] = input.original;
  if (input.mode === "move") {
    const dx = clamp(x - u, -l, 1 - r);
    const dy = clamp(y - v, -t, 1 - b);
    return [l + dx, t + dy, r + dx, b + dy];
  }
  const bounds = [...input.original];
  const minWidth = Math.min(r - l, 1 / image.naturalWidth);
  const minHeight = Math.min(b - t, 1 / image.naturalHeight);
  bounds[input.ix] = clamp(bounds[input.ix] + x - u, input.ix ? l + minWidth : 0, input.ix ? 1 : r - minWidth);
  bounds[input.iy] = clamp(bounds[input.iy] + y - v, input.iy === 3 ? t + minHeight : 0, input.iy === 3 ? 1 : b - minHeight);
  return bounds;
}

canvas.addEventListener("pointerdown", event => {
  if (!review || event.button !== 0) return;
  const start = position(event);
  const hit = hitBox(start);
  gesture = {...hit, original: hit.bounds, bounds: null, start, pointer: event.pointerId};
  activeBox = hit.mode === "new" ? null : hit;
  canvas.setPointerCapture(event.pointerId);
  draw();
});
canvas.addEventListener("pointermove", event => {
  if (gesture?.pointer !== event.pointerId) return;
  gesture.bounds = dragBounds(gesture, position(event));
  draw();
});
canvas.addEventListener("pointercancel", () => {
  gesture = null;
  draw();
});
canvas.addEventListener("pointerup", event => {
  if (gesture?.pointer !== event.pointerId) return;
  const drag = gesture;
  gesture = null;
  const point = position(event);
  if (Math.hypot((point[0] - drag.start[0]) * canvas.width, (point[1] - drag.start[1]) * canvas.height) < 2) {
    draw();
    return;
  }
  const [l, t, r, b] = dragBounds(drag, point);
  if ((r - l) * image.naturalWidth < .99 || (b - t) * image.naturalHeight < .99) {
    draw();
    return;
  }
  const rows = parseLabels();
  const index = drag.index ?? rows.length;
  rows[index] = [drag.row?.[0] ?? Number(byId("box-class").value), (l + r) / 2, (t + b) / 2, r - l, b - t];
  links[index] = drag.id ?? links[index] ?? null;
  activeBox = {index};
  writeBoxes(rows, links);
});

function submit(id, callback) {
  byId(id).addEventListener("submit", event => {
    event.preventDefault();
    action(() => callback(event.currentTarget));
  });
}

const resultUrl = id => "/algorithms?" + new URLSearchParams({result: id});

function resultLink(id, title) {
  const link = node("a", title);
  link.href = resultUrl(id);
  return link;
}

function renderCalibration() {
  const frame = selectedFrame();
  byId("dataset-calibration").hidden = !frame;
  if (!frame) return;
  const calibration = catalog.calibrations[frame.source_id] ?? {};
  byId("calibration-status").textContent = selectedModel()?.heads && calibration.setup_run
    ? "Board Setup accepted. Review the projected locations below."
    : calibration.start_run ? "Ready to propose boxes for this source."
    : calibration.setup_run ? "Board Setup accepted. Choose the image after the last opening placement."
    : "Choose a clear image to establish the board for this source.";
  const markers = [["setup_run", phaseNames.setup], ["start_run", phaseNames.start]];
  byId("accepted-markers").replaceChildren(...markers.filter(([key]) => calibration[key])
    .map(([key, title]) => resultLink(calibration[key], "Inspect accepted " + title)));
  byId("dataset-start").disabled = !calibration.setup_run;
  byId("generate-proposals").disabled = !calibration.start_run;
  byId("reuse-video").hidden = !handoff.has("recording");
}

async function previewMarker(phase, orientation = 0) {
  const generation = selection;
  const {preview} = await post("/api/dataset/marker", {...modelFrame(), phase, orientation,
    players: Number(byId("calibration-players").value), pipeline: byId("proposal-pipeline").value});
  if (generation !== selection) return;
  const subject = new Image();
  subject.src = preview.image_url;
  await subject.decode();
  if (generation !== selection) return;
  marker = preview;
  const {display} = preview;
  const layout = display.hex_layout;
  const grid = layout?.status === "aligned" ? {vertices: layout.intersections, edges: layout.edges} : null;
  drawPhoto(markerImage, subject, {bounds: display.zones.board, grid,
    state: display.board?.tiles ? display.board : grid && {tiles: layout.tiles}});
  const name = phaseNames[phase];
  byId("marker-status").textContent = preview.issue ?? `${name} is ready to inspect and accept.`;
  byId("marker-accept").textContent = "Accept " + name;
  byId("marker-accept").disabled = !!preview.issue;
  byId("marker-orient").hidden = phase !== "setup" || !layout?.alternate_orientation_available;
  byId("marker-inspect").href = resultUrl(preview.summary.id);
  byId("marker-preview").hidden = false;
}

function updateCalibration(frame, calibration) {
  catalog.calibrations[frame.source_id] = calibration;
  byId("marker-preview").hidden = true;
  renderCalibration();
  if (selectedModel()?.heads) return loadReview();
}

byId("dataset-setup").addEventListener("click", () => action(() => previewMarker("setup")));
byId("dataset-start").addEventListener("click", () => action(() => previewMarker("start")));
byId("marker-orient").addEventListener("click", () => action(() =>
  previewMarker("setup", 1 - marker.display.hex_layout.orientation)));
byId("marker-accept").addEventListener("click", () => action(async () => {
  if (!allowChange()) return;
  const frame = selectedFrame();
  const generation = selection;
  const {calibration} = await post("/api/dataset/accept-marker", {...modelFrame(), id: marker.summary.id});
  if (generation === selection) await updateCalibration(frame, calibration);
}));

for (const option of ["image", "video"]) {
  byId("reuse-" + option).addEventListener("click", () => action(async () => {
    if (!allowChange()) return;
    const frame = selectedFrame();
    const generation = selection;
    const {calibration} = await post("/api/dataset/reuse-markers", {...modelFrame(),
      recording: option === "video" ? handoff.get("recording") : null});
    if (generation === selection) await updateCalibration(frame, calibration);
  }));
}

byId("generate-proposals").addEventListener("click", () => action(async () => {
  const generation = selection;
  const data = await post("/api/dataset/propose", {...modelFrame(), pipeline: byId("proposal-pipeline").value});
  if (generation !== selection) return;
  if (data.issue) {
    proposalResult = data.result;
    notice(data.issue, true);
  } else {
    proposal = data.proposal;
    proposalResult = proposal.id;
    links = parseLabels().map(() => null);
    rejected = new Set();
    activeBox = null;
    notice(proposal.boxes.length
      ? `${proposal.boxes.length} proposals ready. Select a box to review it.`
      : "The current frame produced no supported piece boxes.");
  }
  draw();
}));

proposalMenu.addEventListener("change", () => {
  activeBox = {id: proposalMenu.value};
  draw();
});
byId("proposal-use").addEventListener("click", () => useProposals([proposalMenu.value]));
byId("proposal-use-all").addEventListener("click", () => useProposals(pendingProposals().map(box => box.id)));
byId("proposal-reject").addEventListener("click", () => rejectProposal(proposalMenu.value));
byId("box-remove").addEventListener("click", () => {
  if (!activeBox) return;
  if (activeBox.id) rejectProposal(activeBox.id);
  else removeBox(activeBox.index);
});
byId("selected-class").addEventListener("change", event => {
  const cls = Number(event.target.value);
  if (activeBox?.id) useProposals([activeBox.id]);
  const rows = parseLabels();
  rows[activeBox.index][0] = cls;
  writeBoxes(rows, links);
});

markPage();
byId("catalog-form").addEventListener("submit", event => {
  event.preventDefault();
  action(async () => {
    const path = byId("catalog-path").value.trim();
    const result = await requestPost("/api/dataset/open", {path, create: event.submitter.value === "create"});
    catalogId = result.id;
    catalog = result.contents;
    const {items} = await requestGet("/api/studio/pipelines");
    fill(byId("proposal-pipeline"), items.filter(item => item.reader === "game.Game.inspect")
      .map(item => [`${item.id}@${item.version}`, `${item.name} · v${item.version}`]), null, "photo-game@2");
    byId("split-mode").value = catalog.frames.some(item => item.split === "val") &&
      !catalog.frames.some(item => item.board_file) ? "catalog" : "percent";
    showSplit();
    await populate();
    byId("catalog-form").hidden = byId("catalog-handoff").hidden = true;
    byId("catalog-name").textContent = path || "Default catalog";
    byId("catalog-content").hidden = byId("catalog-opened").hidden = false;
    if (handoff.has("recording")) byId("capture-frame").open = true;
    if (handoff.has("recording") && !catalog.sources.length) byId("source-registration").open = true;
    if (inspectedPhoto) boardSource.focus();
    else if (catalog.frames.length && !handoff.has("recording")) frameMenu.focus();
  });
});

function closeCatalog() {
  catalog = catalogId = undefined;
  handoffAttached = false;
  frameMenu.replaceChildren();
  modelMenu.replaceChildren();
  byId("catalog-content").hidden = byId("catalog-opened").hidden = true;
  byId("catalog-form").hidden = false;
  byId("catalog-handoff").hidden = !handoff.has("recording") && !inspectedPhoto;
  for (const id of ["capture-frame", "source-registration", "export-options"]) byId(id).open = false;
  byId("export-result").hidden = true;
  byId("export-result").textContent = "";
  byId("copy-form").reset();
  byId("board-form").reset();
  showBoardInput();
  boardSource.replaceChildren();
  boardStatus.hidden = true;
  byId("decoded-index").value = handoff.get("index") ?? 0;
  loadReview();
  notice();
  byId("catalog-path").focus();
}
function hasEdits() {
  if (selectedModel(loadedModel)?.heads) return gridChanged();
  return review && labels.value !== (review.label_present ? review.history[0]?.yolo_text ?? "" : "");
}

function allowChange() {
  return !hasEdits() || window.confirm("Discard unsaved annotations?");
}

window.addEventListener("beforeunload", event => {
  if (hasEdits()) event.preventDefault();
});
byId("close-catalog").addEventListener("click", () => {
  if (!busy && allowChange()) closeCatalog();
});
for (const menu of [frameMenu, modelMenu]) menu.addEventListener("change", () => {
  if (busy || !allowChange()) {
    frameMenu.value = loadedFrame;
    modelMenu.value = loadedModel;
    return;
  }
  byId("export-result").hidden = true;
  byId("export-result").textContent = "";
  notice();
  loadReview().catch(error => notice(error.message, true));
});
labels.addEventListener("input", () => {
  if (labels.value.trim()) byId("empty").checked = false;
  links = parseLabels().map(() => null);
  activeBox = null;
  draw();
});
byId("suggestions").addEventListener("change", draw);
byId("undo-box").addEventListener("click", () => {
  removeBox(parseLabels().length - 1);
});
byId("label-file").addEventListener("change", event => action(async () => {
  const file = event.target.files[0];
  if (!file) return;
  labels.value = await file.text();
  links = parseLabels().map(() => null);
  activeBox = null;
  byId("empty").checked = false;
  event.target.value = "";
  draw();
}));
byId("select-image").addEventListener("click", () => action(async () => {
  if (!allowChange()) return;
  const result = await post("/api/dataset/select", modelFrame());
  await refresh();
  notice(result.image_id + " copied into the model workspace.");
}));
byId("suitability").addEventListener("change", event => action(async () => {
  const frame = selectedFrame();
  const {review: decision} = await post("/api/dataset/suitability", {...modelFrame(), decision: event.target.value});
  frame.review = decision;
}));
submit("board-form", async form => {
  if (!allowChange()) return;
  const copy = boardFiles.disabled;
  const files = copy ? [] : Array.from(boardFiles.files);
  const submitted = [];
  let source = boardSource.value;
  const game = boardGame.value.trim();
  if (!source && !game) throw new Error("Enter a game name.");
  form.inert = true;
  boardStatus.hidden = false;
  let failure;
  try {
    if (copy) {
      boardStatus.textContent = "Copying inspected photo…";
      const item = await post("/api/dataset/from-image", {id: inspectedPhoto, ...(source ? {source} : {game})});
      submitted.push(item);
      source = item.source;
    }
    for (const file of files) {
      boardStatus.textContent = "Adding " + (submitted.length + 1) + " of " + files.length + " · " + file.name;
      if (file.size > 20 * 1024 * 1024) throw new Error("Choose an image no larger than 20 MiB.");
      const params = new URLSearchParams({catalog: catalogId, ...(source ? {source} : {game})});
      const response = await request("/api/dataset/upload?" + params, {method: "POST",
        headers: {"Content-Type": "application/octet-stream"}, body: file});
      const item = await response.json();
      submitted.push(item);
      source = item.source;
    }
  } catch (error) {
    failure = (copy ? "Inspected photo" : files[submitted.length].name) + " · " + error.message;
  } finally {
    form.inert = false;
  }
  const repeated = submitted.filter(item => item.duplicate).length;
  boardStatus.textContent = (submitted.length - repeated) + " added · " + repeated + " already saved" +
    (failure ? "\nStopped at " + failure : " · " + submitted[0].filename + " selected");
  if (!submitted.length) return;
  if (!failure && !copy) boardFiles.value = "";
  boardGame.value = "";
  await refresh(submitted[0].frame, undefined, modelMenu.value || "grid-cnn");
  boardSource.value = source;
  showGameField();
  byId("split-mode").value = "percent";
  showSplit();
});
byId("refresh-csv").onclick = () => action(async () => {
  const result = await post("/api/dataset/csv", {});
  boardStatus.hidden = false;
  boardStatus.textContent = "Saved reviews written to " + result.file;
});
submit("source-form", async form => {
  if (!allowChange()) return;
  await post("/api/dataset/source", Object.fromEntries(new FormData(form)));
  form.reset();
  await refresh();
  notice("Source registered.");
});
submit("attach-form", async () => {
  if (!allowChange()) return;
  const result = await post("/api/dataset/recording", {recording: handoff.get("recording"),
    source: byId("attach-source").value});
  handoffAttached = true;
  await refresh(undefined, result.media);
  byId("decoded-index").focus();
  notice("Recording registered. Copy the selected frame to continue.");
});
submit("copy-form", async () => {
  if (!allowChange()) return;
  const crop = byId("crop").value.trim();
  const result = await post("/api/dataset/frame", {media: Number(byId("media").value),
    index: Number(byId("decoded-index").value), crop: crop ? crop.split(/[,\s]+/).map(Number) : null});
  await refresh(result.frame);
  byId("capture-frame").open = false;
  modelMenu.focus();
  notice(result.image_id + " copied into the model workspace.");
});
submit("grid-form", async () => {
  if (selectedFrame().review !== "approved") {
    byId("suitability").focus();
    throw new Error("Approve image suitability before saving grid labels.");
  }
  const panel = byId("grid-panel");
  panel.inert = true;
  try {
    const saved = await post("/api/dataset/labels", {...modelFrame(), ...gridSubmission()});
    review = await get("/api/dataset/review", modelFrame());
    selectedFrame().selected = true;
    renderImageInfo(selectedFrame());
    openGrid(image, selectedModel(), review);
    notice("Saved " + selectedModel().title + " revision " + saved.revision + ".");
  } finally {
    panel.inert = false;
  }
});
submit("review-form", async () => {
  const linked = proposal ? {id: proposal.id, links, rejected: [...rejected]} : undefined;
  const result = await post("/api/dataset/labels", {...reviewInfo(), text: labels.value, proposal_review: linked});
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
  if (hasEdits()) throw new Error("Save the current review before exporting.");
  const model = selectedModel();
  const split = byId("split-mode").value === "percent" ? {
    train_percent: byId("train-percent").valueAsNumber, split_seed: byId("split-seed").valueAsNumber} : {};
  const result = await post("/api/dataset/export", {model: model.id, version: byId("export-version").value,
    colab: byId("export-colab").checked, ...split});
  if (model !== selectedModel()) return;
  byId("export-result").textContent = result.dataset + " · " + result.by_split.train +
    " train · " + result.by_split.val + " validation · " + result.by_split.test + " test" +
    (model.heads ? " crops" : " images") +
    (result.notebook ? "\nNotebook: " + result.notebook + "\nUpload: " + result.archive : "") +
    (result.readiness?.length ? "\n" + result.readiness.join("\n") : "");
  byId("export-result").hidden = false;
  notice(result.notebook ? "Colab files ready on this computer." : "Dataset exported.");
});

if (inspectedPhoto) {
  byId("catalog-handoff").textContent = "Open or create a catalog, then choose a physical game to add the inspected photo.";
  byId("catalog-handoff").hidden = false;
  byId("board-input-field").hidden = false;
  byId("board-input").onchange = showBoardInput;
  byId("board-preview").src = "/api/studio/image?" + new URLSearchParams({id: inspectedPhoto});
  showBoardInput();
} else if (handoff.has("recording")) {
  const index = handoff.get("index") ?? 0;
  byId("catalog-handoff").textContent = "Frame " + index + " from Video Processing. Open a catalog to copy it.";
  byId("catalog-handoff").hidden = false;
  byId("decoded-index").value = index;
}
