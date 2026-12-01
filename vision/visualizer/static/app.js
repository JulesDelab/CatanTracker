import {byId, node, notice, request, get, post, fill, markPage} from "./client.js";
import {showFrame} from "./viewer.js";

const page = document.body.dataset.page;
const pipeline = byId("pipeline");
const runList = byId("run-list");
const phaseNames = {standalone: "Standalone", setup: "Setup", start: "Start", gameplay: "Gameplay",
  "pre-setup": "Before Setup", "before-start": "Before Start"};
let state, options, currentRun, recording;
let index = 0;
let markers = {};
let seekRevision = 0;
let selectionRevision = 0;
let busy = false;

function pipelineKey(definition) {
  return definition.id + "@" + definition.version;
}

function selectedPipeline() {
  return state.pipelines.find(item => pipelineKey(item) === pipeline.value);
}

function updatePipelineOptions() {
  const definition = selectedPipeline();
  if (page === "algorithms") return renderPipelineEditor(definition);
  byId("calibration-field").hidden = !definition?.required_inputs.includes("calibration")
    && definition?.reader !== "photo.inspect";
  const binding = definition?.model_binding;
  const phaseAllowed = !binding?.phase || page === "video" || byId("phase").value === binding.phase;
  byId("weights-field").hidden = !binding || !phaseAllowed || (!binding.checkpoint && !options.weights.length);
  if (!byId("weights-field").hidden) {
    const menu = byId("weights");
    const choices = options.detector_missing.length ? [] : options.weights.map(item => [item.id, item.name]);
    fill(menu, [...(binding.checkpoint ? [["saved", "Saved binding"]] : []), ...choices], "Off",
      binding.checkpoint ? "saved" : "");
  }
}

function populatePipelines(preferred) {
  const entries = state.pipelines.filter(item => page !== "image" ||
    (item.reader === "game.Game.inspect") === (byId("phase").value !== "standalone"));
  fill(pipeline, entries.map(item => [pipelineKey(item), item.name + " · v" + item.version]), null, preferred);
  updatePipelineOptions();
}

function filteredAttempts() {
  return state.attempts.filter(item => page === "algorithms" || item.workflow === page);
}

function attemptLabel(item) {
  const phase = phaseNames[item.phase];
  const accepted = item.id === state.setup || item.id === state.opening;
  const status = item.issue ? " · Review needed" : item.stale ? " · Replay needed" : accepted ? " · Accepted" : "";
  return [phase, item.name].filter(Boolean).join(" · ") + status;
}

async function refresh(preferred) {
  state = await get("/api/studio");
  fill(runList, filteredAttempts().map(item => [item.id, attemptLabel(item)]).reverse(),
    "Choose a result", preferred);
  if (page === "image") renderBatch();
}

function renderBatch() {
  const label = id => state.attempts.find(item => item.id === id)?.name ?? "Waiting for acceptance";
  byId("batch-summary").replaceChildren(...[["Setup reference", label(state.setup)],
    ["Start palette", label(state.opening)], ["Players", String(state.players)]].map(([name, detail]) => {
      const item = node("div");
      item.append(node("strong", name), node("span", detail));
      return item;
    }));
  byId("players").value = state.players;
  updateAttemptControls();
}

function updateAttemptControls() {
  const attempt = state.attempts.find(item => item.id === runList.value);
  const canAccept = attempt?.batch === state.batch && ["setup", "start"].includes(attempt.phase) &&
    !attempt.issue && !attempt.stale && ![state.setup, state.opening].includes(attempt.id);
  byId("accept").disabled = busy || !canAccept;
  byId("replay").disabled = busy || !attempt;
  byId("attempt-detail").textContent = attempt?.issue ?? (attempt?.stale
    ? "The accepted reference or opening changed. Replay this attempt against the current game." : "");
}

async function showResult(id) {
  const generation = ++selectionRevision;
  if (!id) return;
  const item = await get("/api/studio/result", {id});
  if (generation !== selectionRevision) return;
  currentRun = item;
  if (page === "image") updateAttemptControls();
  const link = byId("algorithm-link");
  if (link) {
    link.href = "/algorithms?" + new URLSearchParams({result: id});
    link.hidden = false;
  }
  if (page === "algorithms") {
    const provenance = item.provenance;
    byId("result-info").textContent = provenance.pipeline.name + " · v" + provenance.pipeline.version +
      " · implementation " + provenance.implementation + " · " + item.summary.name;
    byId("result-json").textContent = JSON.stringify({issue: item.issue, source_frame: item.summary.frame,
      provenance, request: item.request, crops: item.display.zones, alignment: item.display.alignment,
      masks: item.display.masks, recognition: item.result}, null, 2);
    byId("result-details").hidden = false;
  }
  if (page === "video" && recording && item.summary.frame?.recording_sha256 === recording.sha256 &&
      item.summary.frame.source_offset === recording.offset) {
    setPosition(item.summary.frame.index);
  }
  await showFrame(item.image_url, item.summary.name, item.display);
}

function runOptions() {
  const values = {pipeline: pipeline.value};
  if (!byId("calibration-field").hidden) values.calibration = byId("calibration").value;
  if (!byId("weights-field").hidden && byId("weights").value !== "saved") values.weights = byId("weights").value;
  return values;
}

async function action(callback) {
  if (busy) return;
  busy = true;
  const controls = page === "image" ? ["files", "run-fixture", "new-batch"]
    : page === "video" ? ["run-frame", "recording-form", "range-form"] : ["pipeline-form"];
  const buttons = controls.flatMap(id => {
    const control = byId(id);
    return control instanceof HTMLFormElement ? [...control.querySelectorAll('button[type="submit"]')] : [control];
  });
  for (const button of buttons) button.disabled = true;
  notice();
  if (page === "image") updateAttemptControls();
  try {
    return await callback();
  } catch (error) {
    notice(error.message, true);
  } finally {
    busy = false;
    for (const button of buttons) button.disabled = false;
    if (page === "image") updateAttemptControls();
  }
}

async function inspectFiles(files, initial = {}) {
  const params = {...runOptions(), phase: byId("phase").value, ...initial};
  await action(async () => {
    let last, failures = [];
    for (const file of files) {
      const name = file.name;
      notice("Inspecting " + name + "…");
      try {
        const response = await request("/api/studio/image?" + new URLSearchParams({...params, name}),
          {method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file});
        last = await response.json();
      } catch (error) {
        failures.push(name + " · " + error.message);
      }
    }
    await refresh(last?.summary.id);
    if (last) await showResult(last.summary.id);
    notice(failures.join(" | ") || (last?.issue ?? (last ? "Attempt saved." : "")), !!failures.length || !!last?.issue);
  });
}

function initImage() {
  const fileInput = byId("files");
  fill(byId("fixture"), state.fixtures.map(item => [item.id, item.name]), null);
  byId("phase").addEventListener("change", () => populatePipelines(
    byId("phase").value === "standalone" ? "standalone-photo@1" : "photo-game@1"));
  fileInput.addEventListener("change", () => {
    const files = [...fileInput.files];
    fileInput.value = "";
    if (files.length) inspectFiles(files);
  });
  byId("run-fixture").addEventListener("click", async () => {
    if (busy) return;
    const id = byId("fixture").value;
    const phase = {"00h30m29s": "setup", "00h48m02s": "start", "01h21m28s": "gameplay",
      "02h06m42s": "gameplay", "championship-midgame": "standalone"}[id];
    try {
      byId("phase").value = phase;
      populatePipelines(phase === "standalone" ? "standalone-photo@1" : "photo-game@1");
      const response = await request("/api/studio/fixture?" + new URLSearchParams({id}));
      const fixture = state.fixtures.find(item => item.id === id);
      await inspectFiles([new File([await response.blob()], fixture.name)]);
    } catch (error) {
      notice(error.message, true);
    }
  });
  byId("new-batch").addEventListener("click", () => action(async () => {
    await post("/api/studio/batch", {action: "reset", players: Number(byId("players").value)});
    byId("phase").value = "setup";
    populatePipelines("photo-game@1");
    await refresh();
    notice("New game batch started.");
  }));
  byId("accept").addEventListener("click", () => action(async () => {
    const id = runList.value;
    const attempt = state.attempts.find(item => item.id === id);
    await post("/api/studio/batch", {action: "accept", id});
    await refresh(id);
    byId("phase").value = attempt.phase === "setup" ? "start" : "gameplay";
    populatePipelines(pipelineKey(attempt.pipeline));
    notice(phaseNames[attempt.phase] + " accepted.");
  }));
  byId("replay").addEventListener("click", () => action(async () => {
    notice("Replaying attempt…");
    const result = await post("/api/studio/batch", {action: "replay", id: runList.value});
    await refresh(result.summary.id);
    await showResult(result.summary.id);
    notice(result.issue ?? "Replay saved.", !!result.issue);
  }));
}

function setPosition(position) {
  index = position;
  byId("frame-index").value = position;
  byId("seek").value = position;
  const seconds = position / recording.fps;
  byId("frame-time").textContent = "Frame " + position + " of " + (recording.count - 1) +
    " · recording " + seconds.toFixed(3) + " s · source " + (seconds + recording.offset).toFixed(3) +
    " s · estimated from frame index and FPS";
  byId("dataset-link").href = "/dataset?" + new URLSearchParams({recording: recording.id, index: position});
}

async function seek(position) {
  if (!recording) return;
  const job = ++seekRevision;
  ++selectionRevision;
  position = Math.min(recording.count - 1, Math.max(0, Math.round(position)));
  setPosition(position);
  runList.value = "";
  byId("algorithm-link").hidden = true;
  const query = new URLSearchParams({recording: recording.id, index: position});
  try {
    await showFrame("/api/studio/video/frame?" + query, recording.name + " · frame " + position);
  } catch (error) {
    if (job === seekRevision) notice(error.message, true);
  }
}

async function runVideo(start, end, step) {
  await action(async () => {
    notice("Processing recording frames…");
    const {results} = await post("/api/studio/video/run", {...runOptions(), ...markers,
      recording: recording.id, start, end, step});
    const last = results.at(-1);
    await refresh(last.id);
    await showResult(last.id);
    notice(results.length + (results.length === 1 ? " frame saved." : " frames saved."));
  });
}

function initVideo() {
  byId("recording-form").addEventListener("submit", event => {
    event.preventDefault();
    action(async () => {
      notice("Opening recording…");
      recording = await post("/api/studio/video/open", {path: byId("recording-path").value,
        offset: Number(byId("offset").value)});
      markers = {};
      byId("markers").textContent = "No phase markers";
      byId("video-controls").hidden = false;
      for (const id of ["frame-index", "seek", "range-start", "range-end"]) byId(id).max = recording.count - 1;
      byId("range-start").value = 0;
      byId("range-end").value = recording.count - 1;
      notice();
      await seek(0);
    });
  });
  byId("frame-index").addEventListener("change", event => seek(Number(event.target.value)));
  byId("seek").addEventListener("input", event => seek(Number(event.target.value)));
  byId("previous").addEventListener("click", () => seek(index - 1));
  byId("next").addEventListener("click", () => seek(index + 1));
  for (const marker of ["setup", "start"]) {
    byId("mark-" + marker).addEventListener("click", () => {
      markers[marker === "start" ? "opening" : marker] = index;
      byId("markers").textContent = ["Setup " + (markers.setup ?? "—"), "Start " + (markers.opening ?? "—")].join(" · ");
    });
  }
  byId("run-frame").addEventListener("click", () => runVideo(index, index, 1));
  byId("range-form").addEventListener("submit", event => {
    event.preventDefault();
    runVideo(...["start", "end", "step"].map(key => Number(byId("range-" + key).value)));
  });
}

const editorOptions = {
  "photo.inspect": [
    ["preset", "Preset", ["find", "layout", "read"], "read"],
    ["region", "Board region", ["auto", "full"], "auto"],
    ["legacy_piece_colors", "Use legacy piece masks", null, false],
    ["find_tray", "Find tray", null, false],
  ],
  "game.Game.inspect": [["players", "Players", [3, 4], 4]],
  "snapshot.read_snapshot": [
    ["locate_board", "Locate board", null, false], ["locate_tray", "Locate tray", null, false],
    ["read_pieces", "Read pieces", null, false], ["read_hexes", "Read hexes", null, false],
    ["legacy_piece_colors", "Use legacy piece masks", null, false],
  ],
};

function renderPipelineEditor(definition) {
  if (!definition) return;
  byId("pipeline-name").value = definition.name;
  byId("pipeline-id").value = definition.id;
  byId("pipeline-info").textContent = definition.stages.map(stage => stage.replaceAll("_", " ")).join(" → ");
  const binding = definition.model_binding;
  const weights = options.detector_missing.length ? [] : options.weights;
  const checkpoint = weights.find(item => item.path === binding?.checkpoint);
  byId("binding-field").hidden = !binding || (!weights.length && !binding.checkpoint);
  const unavailable = binding?.checkpoint && !checkpoint;
  const choices = weights.map(item => [item.id, item.name]);
  if (unavailable) choices.unshift(["keep", "Keep saved binding"]);
  fill(byId("binding"), choices, "Off", checkpoint?.id ?? (unavailable ? "keep" : ""));
  const editor = byId("pipeline-editor");
  editor.replaceChildren();
  for (const [key, title, choices, fallback] of editorOptions[definition.reader]) {
    const label = node("label");
    const input = node(choices ? "select" : "input");
    input.name = key;
    if (choices) {
      fill(input, choices.map(choice => [choice, choice]), null, String(definition.options[key] ?? fallback));
      label.append(title, input);
    } else {
      label.className = "inline-check";
      input.type = "checkbox";
      input.checked = definition.options[key] ?? fallback;
      label.append(input, title);
    }
    editor.append(label);
  }
}

function initAlgorithms() {
  byId("pipeline-form").addEventListener("submit", event => {
    event.preventDefault();
    action(async () => {
      const definition = selectedPipeline();
      const values = {};
      for (const [key, , choices] of editorOptions[definition.reader]) {
        const input = byId("pipeline-form").elements[key];
        values[key] = choices ? (key === "players" ? Number(input.value) : input.value) : input.checked;
      }
      const request = {source: pipelineKey(definition), id: byId("pipeline-id").value,
        name: byId("pipeline-name").value, options: values};
      if (byId("binding").value !== "keep") request.weights = byId("binding").value;
      const saved = await post("/api/studio/pipeline", request);
      await refresh();
      populatePipelines(pipelineKey(saved));
      notice("Saved " + saved.name + " · v" + saved.version + ".");
    });
  });
  import("./filters.js").catch(error => notice(error.message, true));
}

async function init() {
  markPage();
  const requested = new URLSearchParams(location.search).get("result");
  await Promise.all([refresh(requested), get("/api/options").then(data => { options = data; })]);
  if (page !== "algorithms") {
    fill(byId("calibration"), options.calibrations.map(item => [item.id, item.name]),
      "Choose calibration", options.opening_calibration ?? "");
    fill(byId("weights"), options.weights.map(item => [item.id, item.name]), "Off");
  }
  populatePipelines("standalone-photo@1");
  pipeline.addEventListener("change", updatePipelineOptions);
  runList.addEventListener("change", () => {
    if (page === "image") updateAttemptControls();
    showResult(runList.value).catch(error => notice(error.message, true));
  });
  ({image: initImage, video: initVideo, algorithms: initAlgorithms})[page]();
  if (requested && runList.value) {
    await showResult(runList.value);
    const version = currentRun?.provenance.pipeline;
    if (page === "algorithms" && version) populatePipelines(pipelineKey(version));
  }
}

init().catch(error => notice(error.message, true));
