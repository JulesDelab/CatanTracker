import {byId, node, notice, request, get as requestGet, post as requestPost, fill, markPage, phaseNames} from "./client.js";
import {drawPhoto} from "./canvas.js";
import {clearGrid, gridChanged, gridSubmission, openGrid} from "./grid.js";
import {validValues, attributeNames, initPicker, closePicker} from "./picker.js";

const frameMenu = byId("frame");
const boardSource = byId("board-source");
const boardGame = byId("board-game");
const boardFiles = byId("board-files");
const boardStatus = byId("board-status");
const image = byId("image");
const canvas = byId("boxes");
const proposalMenu = byId("proposal-select");
const markerImage = byId("marker-image");
const handoff = new URLSearchParams(location.search);
const inspectedPhoto = handoff.get("image");
let dataset, datasetId, review, imageUrl;
let draftText = "";
let handoffAttached = false;
const get = (path, query) => requestGet(path, {...query, catalog: datasetId});
const post = (path, data) => requestPost(path, {...data, catalog: datasetId});
let selection = 0;
let gesture, activeBox, marker, proposal, proposalResult;
let links = [], rejected = new Set();
let boxAttributes = [];
let boxEdits = false;
let busy = false;
let loadedFrame = "";

const selectedFrame = () => dataset?.frames.find(item => item.id === Number(frameMenu.value));
const selectedModel = () => dataset?.models[0];
const numberTask = () => dataset?.dataset?.task === "number";
const modelFrame = () => ({model: selectedModel().id, frame: Number(frameMenu.value)});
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

async function refresh(frame = frameMenu.value, media = byId("media").value) {
  const generation = selection;
  dataset = await get("/api/dataset");
  if (generation !== selection) frame = frameMenu.value;
  await populate(frame, media);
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

boardSource.onchange = showGameField;

async function populate(frame, media) {
  fill(frameMenu, dataset.frames.map(item => [String(item.id), item.board_file +
    " · " + item.source_id]),
    "Choose an image", frame === undefined ? undefined : String(frame));
  fill(byId("media"), dataset.media.map(item => [String(item.id),
    item.path.split(/[\\/]/).at(-1) + " · " + item.source_id]), "Choose a recording",
    media === undefined ? undefined : String(media));
  fill(byId("attach-source"), dataset.sources.map(item => [item.id, item.title]), "Choose a source");
  fill(boardSource, dataset.sources.map(item => [item.id, item.id]), numberTask() ? "New board setup" : "New game");
  byId("board-source-label").textContent = numberTask() ? "Board setup" : "Physical game";
  byId("board-group-label").textContent = numberTask() ? "Board setup name" : "Game name";
  boardGame.placeholder = numberTask() ? "Board setup 1" : "Friday game 1";
  byId("board-files-help").textContent = numberTask()
    ? "Choose photos of the same board setup. Use a new setup for a different layout. The notebook splits by accepted setup."
    : "Choose photos from one game. Keep its Setup and later photos together. The notebook splits games during training.";
  byId("board-handoff-info").textContent = numberTask()
    ? "Copy this photo and its available accepted Board Setup reference into the selected setup."
    : "Copy this photo and its available Setup and opening references into the selected game.";
  byId("source-registration-title").textContent = numberTask() ? "Register a local setup source" : "Register a local game source";
  byId("source-group-label").textContent = numberTask() ? "Board setup group" : "Physical game group";
  showGameField();
  byId("board-storage").textContent = "Images · " + dataset.board_folder;
  byId("refresh-csv").disabled = !dataset.frames.length;
  renderCaptureControls();
  await loadReview();
}

function renderCaptureControls() {
  const attach = handoff.has("recording") && !handoffAttached;
  byId("attach-form").hidden = !attach || !dataset.sources.length;
  byId("copy-form").hidden = attach || !dataset.media.length;
  byId("capture-help").textContent = attach
    ? (dataset.sources.length ? `Choose the ${numberTask() ? "setup" : "game"} source for the recording from Video Processing.`
      : `Register a ${numberTask() ? "setup" : "game"} source below to attach the recording from Video Processing.`)
    : dataset.media.length ? "Choose a recording and a decoded frame index before copying."
      : "To add a recording, open it in Video Processing and choose Copy frame to Dataset.";
}

function renderImageInfo(frame) {
  byId("image-info").hidden = !frame;
  byId("image-info").textContent = frame ? [frame.board_file, frame.group_id,
    frame.source_seconds == null ? null : "Source time " + frame.source_seconds.toFixed(3) + " s",
    frame.crop_xyxy ? "Crop " + frame.crop_xyxy : null].filter(Boolean).join(" · ") : "";
}

async function loadReview() {
  const generation = ++selection;
  loadedFrame = frameMenu.value;
  clearGrid();
  const frame = selectedFrame();
  const model = selectedModel();
  byId("comparison").hidden = byId("review-panel").hidden = byId("annotation-tools").hidden = true;
  image.removeAttribute("src");
  if (imageUrl) URL.revokeObjectURL(imageUrl);
  imageUrl = undefined;
  canvas.width = 0;
  draftText = "";
  review = gesture = activeBox = marker = proposal = proposalResult = null;
  links = [];
  boxAttributes = [];
  boxEdits = false;
  rejected = new Set();
  byId("dataset-calibration").hidden = byId("marker-preview").hidden = true;
  byId("history").replaceChildren();
  byId("image-dimensions").textContent = "";
  byId("export-panel").hidden = !model;
  byId("export-model").textContent = model?.heads
    ? "Export " + model.title + " crops from approved frames. The notebook splits " +
      (numberTask() ? "board setups" : "games") + " for training and validation."
    : model
    ? "Export reviewed bounding boxes using images from independent training and validation games." : "";
  const help = byId("selection-help");
  help.textContent = !dataset ? "" : !dataset.frames.length ? "Add board images above or copy a recording frame below."
    : !frame ? "Choose a frame to review." : "Loading frame and labels…";
  help.hidden = !help.textContent;
  byId("frame-actions").hidden = !frame;
  renderImageInfo(frame);
  byId("suitability").disabled = !frame;
  if (frame) byId("suitability").value = frame.review;
  renderCalibration();
  if (!frame || !model) return;
  if (!model.heads) {
    const classes = model.classes.map((name, index) => [String(index), name.replaceAll("_", " ")]);
    fill(byId("box-class"), classes, "Choose a class");
    fill(byId("selected-class"), classes, "Choose a class");
    byId("generate-proposals").hidden = !model.dataset.suggest.includes("location");
  }
  byId("review-status").textContent = "Loading annotations…";
  byId("history").replaceChildren();
  const url = "/api/dataset/image?" + new URLSearchParams({frame: frame.id, catalog: datasetId});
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
  draftText = current?.yolo_text ?? "";
  boxAttributes = parseLabels().map((_, index) => ({...current?.attributes?.[index]}));
  proposal = byId("generate-proposals").hidden ? null : data.proposal;
  proposalResult = proposal?.id;
  links = current?.proposal_review?.run === proposal?.id && current?.proposal_review?.links?.length === parseLabels().length
    ? current.proposal_review.links : parseLabels().map(() => null);
  rejected = new Set(current?.proposal_review?.run === proposal?.id
    ? Object.keys(current?.proposal_review?.proposals ?? {}).filter(key => current.proposal_review.proposals[key] === "rejected")
    : []);
  byId("review-notes").value = current?.notes ?? "";
  byId("empty").checked = !!current?.reviewed_empty;
  byId("review-status").textContent = current ? "Current reviewed revision " + current.id : "No reviewed labels yet.";
  byId("image-dimensions").textContent = image.naturalWidth + " × " + image.naturalHeight + " px";
  byId("history").replaceChildren(...data.history.map(item => {
    const details = node("details");
    const summary = "Revision " + item.id + " · " + item.reviewer + " · " + item.created_at +
      (item.source_revision_id ? " · From revision " + item.source_revision_id : "");
    details.append(node("summary", summary), node("pre", item.reviewed_empty ? "Reviewed empty" : item.yolo_text));
    if (!item.reviewed_empty) {
      for (const [index, row] of parseLabels(item.yolo_text).entries()) {
        details.append(node("p", describeBox(model, index, row, item.attributes?.[index]), "muted"));
      }
    }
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
  renderCalibration();
  draw();
}

function parseLabels(text = draftText) {
  return text.trim().split("\n").map(line => line.trim().split(/\s+/).map(Number))
    .filter(row => row.length === 5 && row.every(Number.isFinite));
}


function describeBox(model, index, row, attributes) {
  const label = model.classes[row[0]]?.replaceAll("_", " ") ?? "Choose a class";
  return [`Box ${index + 1}`, label, ...Object.values(attributes ?? {})].join(" · ");
}

function renderDraftBoxes(model, rows) {
  const fields = byId("box-attributes");
  fields.replaceChildren();
  fields.hidden = true;
  byId("draft-boxes").hidden = !rows.length;
  const index = activeBox?.index;
  const options = rows.map((row, i) => [String(i), describeBox(model, i, row, boxAttributes[i])]);
  fill(byId("draft-box"), options, "Select a box", index == null ? "" : String(index));
  const target = model.classes[rows[index]?.[0]];
  if (!target) return;
  const values = boxAttributes[index];
  for (const [key, choices] of Object.entries(validValues(model.dataset, target))) {
    const label = node("label", attributeNames[key] ?? key);
    const select = node("select");
    fill(select, choices.map(value => [value, value]), "Unknown", values[key] ?? "");
    select.addEventListener("change", () => {
      if (select.value) values[key] = select.value;
      else delete values[key];
      boxEdits = true;
      byId("draft-box").options[index + 1].text = describeBox(model, index, rows[index], values);
    });
    label.append(select);
    fields.append(label);
  }
  fields.hidden = !fields.childElementCount;
}

byId("draft-box").addEventListener("change", event => {
  activeBox = event.target.value ? {index: Number(event.target.value)} : null;
  draw();
});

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
    boxes.push({label: [box.class, box.id].filter(Boolean).join(" · "), bounds: toPixels(
      gesture?.id === box.id && gesture.bounds ? gesture.bounds : cornersFor(box.yolo)),
      pending: true, selected: activeBox?.id === box.id});
  }
  if (gesture?.mode === "new" && gesture.bounds) boxes.push({label: "New box", bounds: toPixels(gesture.bounds)});
  drawPhoto(canvas, image, {annotations: boxes});
  byId("proposal-queue").hidden = !pending.length;
  const selected = rows[activeBox?.index] ?? pending.find(box => box.id === activeBox?.id)?.yolo;
  byId("box-selection").hidden = !selected;
  if (selected) byId("selected-class").value = model.classes[selected[0]] ? selected[0] : "";
  if (!gesture?.bounds) renderDraftBoxes(model, rows);
  byId("box-remove").textContent = activeBox?.id ? "Reject proposal" : "Remove box";
  const selectedProposal = activeBox?.id ?? proposalMenu.value;
  if (proposalMenu.options.length !== pending.length ||
      pending.some((box, i) => proposalMenu.options[i]?.value !== box.id)) {
    fill(proposalMenu, pending.map(box => {
      const color = box.attributes?.color;
      return [box.id, [box.id, color, box.class ?? "Choose a class"].filter(Boolean).join(" · ")];
    }), null, selectedProposal);
  }
  if (pending.some(box => box.id === selectedProposal)) proposalMenu.value = selectedProposal;
  byId("proposal-inspect").hidden = !proposalResult;
  if (proposalResult) byId("proposal-inspect").href = resultUrl(proposalResult);
  byId("box-status").textContent = (proposal ? `${pending.length} pending · ` : "") + `${rows.length} draft boxes` +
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
  // -1 holds a location-only proposal in the draft until its reviewer picks a class.
  draftText = rows.map(([cls, ...values]) => [cls ?? -1, ...values.map(value => value.toFixed(8))].join(" ") + "\n").join("");
  if (rows.length) byId("empty").checked = false;
  draw();
}

function useProposals(ids) {
  const boxes = pendingProposals().filter(box => ids.includes(box.id));
  if (!boxes.length) return;
  const rows = parseLabels();
  activeBox = {index: rows.length};
  boxAttributes.push(...boxes.map(box => ({...box.attributes})));
  writeBoxes([...rows, ...boxes.map(box => box.yolo)], [...links, ...boxes.map(box => box.id)]);
}

function rejectProposal(id) {
  if (!id) return;
  rejected.add(id);
  boxEdits = true;
  activeBox = null;
  draw();
}

function removeBox(index) {
  const rows = parseLabels();
  if (index < 0 || index >= rows.length) return;
  if (links[index]) rejected.add(links[index]);
  links.splice(index, 1);
  boxAttributes.splice(index, 1);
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
  const manual = byId("box-class").value;
  const cls = drag.row ? drag.row[0] : manual === "" ? null : Number(manual);
  rows[index] = [cls, (l + r) / 2, (t + b) / 2, r - l, b - t];
  if (drag.index == null) {
    const source = drag.id ? pendingProposals().find(box => box.id === drag.id) : null;
    boxAttributes[index] = {...source?.attributes};
  }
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
  const model = selectedModel();
  const manual = model && !model.heads && !model.dataset.suggest.includes("location");
  byId("dataset-calibration").hidden = !frame || !!manual;
  if (!frame || manual) return;
  const calibration = dataset.calibrations[frame.source_id] ?? {};
  byId("calibration-status").textContent = selectedModel()?.heads && calibration.setup_run
    ? "Board Setup accepted. Review the projected locations below."
    : calibration.start_run ? "Ready to propose boxes for this source."
    : calibration.setup_run ? "Board Setup accepted. Choose the image after the last opening placement."
    : "Choose a clear image to establish the board for this source.";
  const markers = numberTask() ? [["setup_run", phaseNames.setup]]
    : [["setup_run", phaseNames.setup], ["start_run", phaseNames.start]];
  byId("accepted-markers").replaceChildren(...markers.filter(([key]) => calibration[key])
    .map(([key, title]) => resultLink(calibration[key], "Inspect accepted " + title)));
  const hints = !numberTask() && model?.heads && model.dataset.suggest.some(key => key === "type" || key === "color");
  byId("suggest-grid").hidden = !hints;
  byId("suggest-grid").disabled = !calibration.start_run;
  const projectionOnly = numberTask() || (!!model?.heads && !hints);
  byId("dataset-start").hidden = projectionOnly;
  byId("calibration-title").textContent = projectionOnly ? "Board Setup" : "Board Setup and Opening Complete";
  byId("calibration-help").textContent = projectionOnly
    ? "Use a clear board before placements to project locations. Read each crop manually."
    : "Use a clear board before placements for Setup. Opening Complete is only needed for piece suggestions.";
  byId("dataset-start").disabled = !calibration.setup_run;
  byId("calibration-players-field").hidden = numberTask();
  byId("reuse-image").textContent = numberTask() ? "Reuse Image Setup" : "Reuse Image markers";
  byId("generate-proposals").disabled = !calibration.start_run;
  byId("reuse-video").hidden = numberTask() || !handoff.has("recording");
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
  dataset.calibrations[frame.source_id] = calibration;
  return loadReview();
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

byId("suggest-grid").addEventListener("click", () => action(async () => {
  if (gridChanged()) throw new Error("Save grid changes before requesting suggestions.");
  const data = await post("/api/dataset/propose", {...modelFrame(), pipeline: byId("proposal-pipeline").value});
  if (data.issue) throw new Error(data.issue);
  await loadReview();
  notice(Object.keys(review.suggestions ?? {}).length + " locations have suggestions to review.");
}));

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
  const cls = event.target.value === "" ? -1 : Number(event.target.value);
  if (activeBox?.id) useProposals([activeBox.id]);
  const rows = parseLabels();
  const index = activeBox.index;
  rows[index][0] = cls;
  const model = selectedModel();
  if (cls >= 0) {
    const choices = validValues(model.dataset, model.classes[cls]);
    for (const [key, value] of Object.entries(boxAttributes[index])) {
      if (!choices[key]?.includes(value)) delete boxAttributes[index][key];
    }
  }
  writeBoxes(rows, links);
});

markPage();
initPicker(action, showDataset);

async function showDataset(result) {
  datasetId = result.id;
  dataset = result.contents;
  const {items} = await requestGet("/api/studio/pipelines");
  fill(byId("proposal-pipeline"), items.filter(item => item.reader === "game.Game.inspect")
    .map(item => [`${item.id}@${item.version}`, `${item.name} · v${item.version}`]), null, "photo-game@2");
  await populate(dataset.frames[0]?.id);
  byId("dataset-picker").hidden = byId("dataset-handoff").hidden = true;
  byId("dataset-name").textContent = result.name;
  byId("dataset-name").title = result.path;
  const {labels, attributes, suggest} = dataset.dataset;
  byId("dataset-summary").textContent = [
    selectedModel().title,
    ...Object.entries(labels).sort((a, b) => a[1] - b[1]).map(([name, id]) => id + " → " + name.replaceAll("_", " ")),
    ...Object.entries(attributes).map(([key, values]) => attributeNames[key] + " (" + values.length + ")"),
    suggest.length ? "Assistance · " + suggest.join(", ") : "Manual review",
  ].join(" · ");
  byId("dataset-content").hidden = byId("dataset-opened").hidden = false;
  if (handoff.has("recording")) byId("capture-frame").open = true;
  if (handoff.has("recording") && !dataset.sources.length) byId("source-registration").open = true;
  if (inspectedPhoto) boardSource.focus();
  else if (dataset.frames.length && !handoff.has("recording")) frameMenu.focus();
}

async function closeDataset() {
  dataset = datasetId = undefined;
  handoffAttached = false;
  frameMenu.replaceChildren();
  byId("dataset-content").hidden = byId("dataset-opened").hidden = true;
  byId("review-form").reset();
  byId("grid-form").reset();
  byId("dataset-handoff").hidden = !handoff.has("recording") && !inspectedPhoto;
  for (const id of ["capture-frame", "source-registration", "export-options"]) byId(id).open = false;
  byId("export-result").hidden = true;
  byId("export-result").textContent = "";
  byId("copy-form").reset();
  byId("board-form").reset();
  showBoardInput();
  boardSource.replaceChildren();
  boardStatus.hidden = true;
  byId("decoded-index").value = handoff.get("index") ?? 0;
  await loadReview();
  await closePicker(byId("dataset-name").textContent);
}
function hasEdits() {
  if (selectedModel()?.heads) return gridChanged();
  return review && (boxEdits || draftText !== (review.history[0]?.yolo_text ?? ""));
}

function allowChange() {
  return !hasEdits() || window.confirm("Discard unsaved annotations?");
}

window.addEventListener("beforeunload", event => {
  if (hasEdits()) event.preventDefault();
});
byId("close-dataset").addEventListener("click", () => {
  if (!busy && allowChange()) action(closeDataset);
});
frameMenu.addEventListener("change", () => {
  if (busy || !allowChange()) {
    frameMenu.value = loadedFrame;
    return;
  }
  byId("export-result").hidden = true;
  byId("export-result").textContent = "";
  notice();
  loadReview().catch(error => notice(error.message, true));
});
byId("undo-box").addEventListener("click", () => {
  removeBox(parseLabels().length - 1);
});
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
  const group = boardGame.value.trim();
  if (!source && !group) throw new Error(numberTask() ? "Enter a board setup name." : "Enter a game name.");
  const groupInput = source ? {source} : numberTask() ? {setup: group} : {game: group};
  form.inert = true;
  boardStatus.hidden = false;
  let failure;
  try {
    if (copy) {
      boardStatus.textContent = "Copying inspected photo…";
      const item = await post("/api/dataset/from-image", {id: inspectedPhoto, ...groupInput});
      submitted.push(item);
      source = item.source;
    }
    for (const file of files) {
      boardStatus.textContent = "Adding " + (submitted.length + 1) + " of " + files.length + " · " + file.name;
      if (file.size > 20 * 1024 * 1024) throw new Error("Choose an image no larger than 20 MiB.");
      const params = new URLSearchParams({catalog: datasetId, ...(source ? {source} : groupInput)});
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
  await refresh(submitted[0].frame);
  boardSource.value = source;
  showGameField();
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
  frameMenu.focus();
  notice(result.image_id + " saved in images.");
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
    renderImageInfo(selectedFrame());
    openGrid(image, selectedModel(), review);
    notice("Saved " + selectedModel().title + " revision " + saved.revision + ".");
  } finally {
    panel.inert = false;
  }
});
submit("review-form", async () => {
  const model = selectedModel();
  const rows = parseLabels();
  const missing = rows.findIndex(row => !model.classes[row[0]]);
  if (missing >= 0) {
    activeBox = {index: missing};
    draw();
    byId("selected-class").focus();
    throw new Error(`Choose a class for box ${missing + 1} before saving.`);
  }
  if (pendingProposals().length) throw new Error("Use or reject each pending proposal before saving.");
  if (rows.length && byId("empty").checked) throw new Error("Remove all boxes before marking an image empty.");
  const linked = proposal ? {id: proposal.id, links, rejected: [...rejected]} : undefined;
  const result = await post("/api/dataset/labels", {...reviewInfo(), text: draftText, proposal_review: linked,
    attributes: boxAttributes});
  await loadReview();
  notice("Saved reviewed revision " + result.revision + ".");
});
submit("export-form", async () => {
  if (hasEdits()) throw new Error("Save the current review before exporting.");
  const model = selectedModel();
  const result = await post("/api/dataset/export", {model: model.id, version: byId("export-version").value});
  if (model !== selectedModel()) return;
  byId("export-result").textContent = result.archive + " · " + result.examples +
    (model.heads ? " crops" : " images") + " · " + result.groups + " " + result.group_type +
    (result.readiness?.length ? "\n" + result.readiness.join("\n") : "");
  byId("export-result").hidden = false;
  notice("Dataset ZIP ready on this computer.");
});

if (inspectedPhoto) {
  byId("dataset-handoff").textContent = "Open or create a dataset, then choose a board setup for numbers or a game for pieces.";
  byId("dataset-handoff").hidden = false;
  byId("board-input-field").hidden = false;
  byId("board-input").onchange = showBoardInput;
  byId("board-preview").src = "/api/studio/image?" + new URLSearchParams({id: inspectedPhoto});
  showBoardInput();
} else if (handoff.has("recording")) {
  const index = handoff.get("index") ?? 0;
  byId("dataset-handoff").textContent = "Frame " + index + " from Video Processing. Open a dataset to copy it.";
  byId("dataset-handoff").hidden = false;
  byId("decoded-index").value = index;
}
