import {byId, node, notice, request, get, post, fill, markPage, phaseNames} from "./client.js";
import {clearFrame, showFrame} from "./viewer.js";
import {renderTrace} from "./trace.js";

const page = document.body.dataset.page;
const pipeline = byId("pipeline");
const runList = byId("run-list");
const resultPanel = byId("result-panel");
let state = {attempts: [], pipelines: []}, options = {weights: [], detector_missing: []}, recording;
let metadata, currentRun;
let index = 0;
let markers = {};
let seekRevision = 0;
let selectionRevision = 0;
let busy = false;
let photoMode = "standalone";
let photoWorkflowRevision = 0;
let loadingPhotoGame = false;
let videoReplay = {status: "idle"};
let replayFrame;
let replayTimer;

function pipelineKey(definition) {
  return definition.id + "@" + definition.version;
}

function selectedPipeline() {
  return state.pipelines.find(item => pipelineKey(item) === pipeline.value);
}

function updatePipelineOptions() {
  const definition = selectedPipeline();
  if (page === "algorithms") return renderPipelineEditor(definition);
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
  fill(pipeline, entries.map(item => [pipelineKey(item), item.name + " · v" + item.version]), page === "algorithms" ? "Choose a pipeline" : null, preferred);
  updatePipelineOptions();
}

function filteredAttempts() {
  return state.attempts.filter(item => page === "algorithms" || item.workflow === page);
}

function attemptLabel(item) {
  const phase = phaseNames[item.phase];
  const accepted = item.id === state.setup || item.id === state.opening;
  const status = item.historical ? " · Historical" : item.issue ? " · Review needed" : item.stale ? " · Replay needed" : accepted ? " · Accepted" : "";
  return [phase, item.name, item.pipeline?.stages?.includes("group_tile_colors") && "Relative colors"].filter(Boolean).join(" · ") + status;
}

async function loadMetadata() {
  metadata ??= Promise.all([get("/api/studio/pipelines"), get("/api/options")])
    .then(([pipelines, config]) => {
      state.pipelines = pipelines.items;
      options = config;
    }).catch(error => {
      metadata = undefined;
      throw error;
    });
  await metadata;
}

function applyState(data, preferred) {
  state = {...state, ...data};
  const results = filteredAttempts();
  fill(runList, results.map(item => [item.id, attemptLabel(item)]).reverse(),
    results.length ? "Choose a result" : "No saved results yet", preferred);
  if (page === "image") renderPhotoWorkflow();
}

async function refresh(preferred) {
  const generation = selectionRevision;
  const data = await get("/api/studio");
  applyState(data, generation === selectionRevision ? preferred : runList.value);
}

const photoPrompts = {
  standalone: "Choose a photo to inspect the board and visible pieces.",
  setup: "Choose a clear photo of the board with its number tokens in place. Review the grid before accepting it.",
  start: "Choose a photo after every player has placed both starting settlements and roads.",
  gameplay: "Choose photos from play to compare against the accepted Board Setup.",
};

function renderPhotoWorkflow() {
  const phase = byId("phase").value;
  const game = photoMode === "game";
  const missing = phase === "start" && !state.setup ? phaseNames.setup
    : phase === "gameplay" && !state.opening ? (state.setup ? phaseNames.start : phaseNames.setup) : "";
  for (const button of document.querySelectorAll("[data-photo-mode]")) {
    button.setAttribute("aria-pressed", String(button.dataset.photoMode === photoMode));
    button.disabled = busy;
  }
  byId("game-photo-controls").hidden = !game;
  const waiting = game && loadingPhotoGame;
  byId("phase").disabled = busy || waiting;
  byId("players").disabled = busy || waiting || phase !== "setup";
  byId("new-batch").disabled = busy || waiting;
  byId("files").disabled = busy || waiting || Boolean(missing);
  byId("photo-next-step").textContent = waiting ? "Checking the current game…" : missing
    ? "Accept " + missing + " before choosing " + phaseNames[phase] + " photos." : photoPrompts[phase];
  byId("file-label").textContent = game ? "Choose " + phaseNames[phase] + " photos" : "Choose photos";
  if (game) {
    const summary = [
      [phaseNames.setup, state.setup ? "Reference accepted" : "Needs a clear board photo"],
      [phaseNames.start, state.opening ? "Player colors accepted" : "Needs a completed opening"],
      [phaseNames.gameplay, state.opening ? "Ready for later photos" : "Waiting for Opening Complete"],
    ];
    byId("batch-summary").replaceChildren(...summary.map(([name, detail]) => {
      const item = node("div");
      if (phaseNames[phase] === name) item.setAttribute("aria-current", "step");
      item.append(node("strong", name), node("span", detail));
      return item;
    }));
  }
  updateAttemptControls();
}

function updateAttemptControls() {
  const attempt = state.attempts.find(item => item.id === runList.value) ?? currentRun?.summary;
  const canAccept = attempt && currentRun?.summary.id === attempt.id && !byId("viewer").hidden &&
    attempt.batch === state.batch && ["setup", "start"].includes(attempt.phase) &&
    !attempt.historical && !attempt.issue && !attempt.stale && ![state.setup, state.opening].includes(attempt.id);
  const replayable = attempt?.replayable ?? currentRun?.availability?.replayable;
  const accept = byId("accept");
  accept.hidden = !canAccept;
  accept.disabled = busy || !canAccept;
  if (canAccept) accept.textContent = "Accept " + phaseNames[attempt.phase];
  byId("replay").hidden = !replayable;
  byId("replay").disabled = busy || !replayable;
  const detail = byId("attempt-detail");
  detail.textContent = attempt?.historical || currentRun?.availability?.historical
    ? "Historical result. Choose the source again to process it with a current pipeline."
    : attempt?.issue ?? (attempt?.stale ? "The accepted reference changed. Replay this attempt against the current game."
      : canAccept ? "Check the overlay before accepting " + phaseNames[attempt.phase] + "." : "");
  detail.hidden = !detail.textContent;
}

function clearResultPanel() {
  clearSelection();
  runList.value = "";
  resultPanel.hidden = true;
  if (page === "image") updateAttemptControls();
}

function clearSelection() {
  ++selectionRevision;
  ++seekRevision;
  currentRun = undefined;
  clearFrame();
  if (byId("alternate-setup")) byId("alternate-setup").hidden = true;
  if (page === "video") byId("accept").hidden = true;
  const link = byId("algorithm-link");
  if (link) link.hidden = true;
  if (page === "algorithms") {
    byId("recognition-trace").hidden = true;
    byId("result-info").hidden = true;
    byId("result-info").textContent = "";
    byId("result-json").textContent = "";
    byId("result-details").hidden = true;
  }
}

async function showResult(id) {
  clearSelection();
  const generation = selectionRevision;
  if (!id) return;
  let item;
  try {
    item = await get("/api/studio/result", {id});
  } catch (error) {
    if (generation === selectionRevision) throw error;
    return;
  }
  if (generation !== selectionRevision) return;
  currentRun = item;
  resultPanel.hidden = false;
  if (!Array.from(runList.options).some(option => option.value === id)) {
    runList.add(new Option(attemptLabel({...item.summary, ...item.availability}), id));
    runList.value = id;
  }
  if (page === "image") updateAttemptControls();
  const link = byId("algorithm-link");
  if (link) {
    link.href = "/algorithms?" + new URLSearchParams({result: id});
    link.hidden = false;
  }
  if (page === "algorithms") {
    byId("result-info").hidden = false;
    const provenance = item.provenance;
    byId("result-info").textContent = provenance.pipeline.name + " · v" + provenance.pipeline.version +
      " · implementation " + provenance.implementation + " · " + item.summary.name +
      (item.availability?.historical ? " · Historical" : "") +
      (item.summary.processing_ms == null ? "" : " · " + item.summary.processing_ms + " ms");
    byId("result-json").textContent = JSON.stringify({issue: item.issue, source_frame: item.summary.frame,
      provenance, request: item.request, crops: item.display.zones, alignment: item.display.alignment,
      masks: item.display.masks, recognition: item.result}, null, 2);
    byId("result-details").hidden = false;
    renderTrace(byId("recognition-trace"), item);
  }
  if (page === "video" && recording && item.summary.frame?.recording_sha256 === recording.sha256 &&
      item.summary.frame.source_offset === recording.offset) {
    setPosition(item.summary.frame.index);
  }
  await showFrame(item.image_url, item.summary.name, item.display, item.summary.phase === "setup");
  if (generation !== selectionRevision) return;
  if (page === "image") updateAttemptControls();
  const marker = page === "video" && recording && item.request?.recording === recording.id
    && Number.isInteger(item.request?.index) && !item.issue;
  if (page === "video") {
    byId("accept").hidden = !marker;
    byId("accept").textContent = "Accept " + phaseNames[item.summary.phase];
  }
  if (byId("alternate-setup")) {
    byId("alternate-setup").hidden = !(item.summary.phase === "setup" &&
      item.display.hex_layout?.alternate_orientation_available && (page === "image" ? item.summary.batch === state.batch && item.summary.id !== state.setup : marker));
    byId("alternate-setup").textContent = item.display.hex_layout?.orientation
      ? "Preview recommended orientation" : "Preview alternate orientation";
  }
  if (page === "video") updateVideoControls();
}

function runOptions() {
  const values = {pipeline: pipeline.value};
  if (!byId("weights-field").hidden && byId("weights").value !== "saved") values.weights = byId("weights").value;
  return values;
}

async function action(callback) {
  if (busy) return;
  busy = true;
  const controls = page === "image" ? ["files", "new-batch"]
    : page === "video" ? ["run-frame", "recording-form", "replay-form", "range-form", "close-recording",
      "mark-setup", "mark-start", "accept", "alternate-setup", "stop-replay"] : ["pipeline-form"];
  const buttons = controls.flatMap(id => {
    const control = byId(id);
    return control instanceof HTMLFormElement ? [...control.querySelectorAll('button[type="submit"]')] : [control];
  });
  for (const button of buttons) button.disabled = true;
  notice();
  if (page === "image") renderPhotoWorkflow();
  try {
    return await callback();
  } catch (error) {
    notice(error.message, true);
  } finally {
    busy = false;
    for (const button of buttons) button.disabled = false;
    if (page === "image") renderPhotoWorkflow();
    if (page === "video") updateVideoControls();
    if (page === "algorithms") byId("pipeline-form").querySelector('button[type="submit"]').disabled = !selectedPipeline();
  }
}

async function inspectFiles(files, initial = {}) {
  const selection = selectionRevision;
  await action(async () => {
    await loadMetadata();
    if (!pipeline.value) populatePipelines(defaultPipeline());
    const phase = byId("phase").value;
    const params = {...runOptions(), phase, ...initial};
    if (phase === "setup") params.players = byId("players").value;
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
    await refresh(selection === selectionRevision ? last?.summary.id : runList.value);
    if (last && selection === selectionRevision) await showResult(last.summary.id);
    notice(failures.join(" | ") || (last?.issue ?? (last ? "Attempt saved." : "")), !!failures.length || !!last?.issue);
  });
}

function initImage() {
  const fileInput = byId("files");
  const phase = byId("phase");

  async function updatePhotoMode(mode) {
    if (mode === photoMode || busy) return;
    const generation = ++photoWorkflowRevision;
    photoMode = mode;
    loadingPhotoGame = mode === "game";
    phase.value = mode === "game" ? "setup" : "standalone";
    clearResultPanel();
    notice();
    renderPhotoWorkflow();
    try {
      if (mode === "game") {
        const batch = await get("/api/studio/batch");
        if (generation !== photoWorkflowRevision) return;
        state = {...state, ...batch};
        phase.value = state.opening ? "gameplay" : state.setup ? "start" : "setup";
        byId("players").value = state.players;
      }
      if (metadata) {
        await metadata;
        if (generation === photoWorkflowRevision) populatePipelines(defaultPipeline());
      }
    } catch (error) {
      if (generation === photoWorkflowRevision) notice(error.message, true);
    } finally {
      if (generation === photoWorkflowRevision) {
        loadingPhotoGame = false;
        renderPhotoWorkflow();
      }
    }
  }

  for (const button of document.querySelectorAll("[data-photo-mode]")) {
    button.addEventListener("click", () => updatePhotoMode(button.dataset.photoMode));
  }
  phase.addEventListener("change", () => {
    ++photoWorkflowRevision;
    clearResultPanel();
    notice();
    if (metadata) populatePipelines(defaultPipeline());
    renderPhotoWorkflow();
  });
  const processing = byId("processing-options");
  processing.addEventListener("toggle", async () => {
    if (!processing.open) return;
    try {
      await loadMetadata();
      populatePipelines(pipeline.value || defaultPipeline());
    } catch (error) {
      notice(error.message, true);
    }
  });
  fileInput.addEventListener("change", () => {
    const files = [...fileInput.files];
    fileInput.value = "";
    clearResultPanel();
    if (files.length) inspectFiles(files);
  });
  byId("new-batch").addEventListener("click", () => action(async () => {
    ++photoWorkflowRevision;
    clearResultPanel();
    const batch = await post("/api/studio/batch", {action: "reset", players: Number(byId("players").value)});
    phase.value = "setup";
    if (metadata) populatePipelines(defaultPipeline());
    applyState(batch, "");
    notice("New game started. Choose its Board Setup photos.");
  }));
  byId("accept").addEventListener("click", async () => {
    const accepted = await action(async () => {
      const id = runList.value;
      const generation = selectionRevision;
      const attempt = currentRun.summary;
      const batch = await post("/api/studio/batch", {action: "accept", id});
      await loadMetadata();
      photoMode = "game";
      phase.value = attempt.phase === "setup" ? "start" : "gameplay";
      byId("players").value = batch.players;
      const stillSelected = generation === selectionRevision;
      applyState(batch, stillSelected ? id : runList.value);
      if (stillSelected) byId("alternate-setup").hidden = true;
      populatePipelines(pipelineKey(attempt.pipeline));
      notice(phaseNames[attempt.phase] + " accepted. " + photoPrompts[phase.value]);
      return stillSelected;
    });
    if (accepted) byId("files").focus();
  });
  byId("alternate-setup").addEventListener("click", () => action(async () => {
    const generation = selectionRevision;
    const result = await post("/api/studio/batch", {action: "orient", id: runList.value});
    if (generation !== selectionRevision) return;
    await refresh(result.summary.id);
    if (generation === selectionRevision) await showResult(result.summary.id);
  }));
  byId("replay").addEventListener("click", () => action(async () => {
    notice("Replaying attempt…");
    const generation = selectionRevision;
    const result = await post("/api/studio/batch", {action: "replay", id: runList.value});
    if (generation !== selectionRevision) return;
    await refresh(result.summary.id);
    if (generation === selectionRevision) await showResult(result.summary.id);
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
  updateVideoControls();
}

async function seek(position) {
  if (!recording || videoReplay.status === "running") return;
  clearResultPanel();
  const job = seekRevision;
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
    const selection = selectionRevision;
    const {results} = await post("/api/studio/video/run", {...runOptions(),
      recording: recording.id, start, end, step});
    const last = results.at(-1);
    await refresh(selection === selectionRevision ? last.id : runList.value);
    if (selection === selectionRevision) await showResult(last.id);
    const aligned = results.filter(item => item.registration?.status === "aligned");
    const skipped = results.filter(item => item.registration?.status === "unavailable").length;
    const details = aligned.length || skipped ? [
      aligned.length + " aligned", skipped + (skipped === 1 ? " alignment gap" : " alignment gaps"),
    ] : [];
    if (aligned.length) {
      const visible = aligned.reduce((total, item) => total + item.registration.visible_locations, 0);
      const locations = aligned.reduce((total, item) => total + item.registration.total_locations, 0);
      details.push(Math.round(100 * visible / locations) + "% visible location coverage");
    }
    const headline = results.length + (results.length === 1 ? " frame processed" : " frames processed");
    notice([headline, ...details].join(" · "));
  });
}

function replayStatus(value) {
  videoReplay = value;
  const status = byId("replay-status");
  status.hidden = value.status === "idle";
  const phase = {setup: "Reading board setup", opening: "Learning player colors", gameplay: "Tracking board"}[value.phase];
  const colors = value.colors?.length ? " (" + value.colors.join(", ") + ")" : "";
  const details = [
    {complete: "End of recording", stopped: "Replay stopped", failed: "Replay failed"}[value.status],
    phase,
    value.phase === "opening" ? value.colors.length + " of " + value.players + " colors confirmed" + colors : null,
    value.phase === "gameplay" ? "Player colors" + colors : null,
    value.tile_numbers?.needed ? value.tile_numbers.recognized + " of " + value.tile_numbers.needed + " tile numbers read" : null,
    value.processed ? value.processed + " frames checked" : null,
    value.processing_ms == null ? null : Math.round(value.processing_ms) + " ms processing",
    value.lag_seconds == null ? null : value.lag_seconds.toFixed(1) + " s replay lag",
    value.issue,
  ];
  status.textContent = details.filter(Boolean).join(" · ");
  updateVideoControls();
}

async function pollReplay(recordingId) {
  if (recording?.id !== recordingId) return;
  const query = new URLSearchParams({recording: recordingId});
  if (replayFrame != null) query.set("after", replayFrame);
  try {
    const value = await get("/api/studio/video/replay?" + query);
    if (recording?.id !== recordingId) return;
    replayStatus(value);
    if (value.display && value.frame) {
      const position = value.frame.index;
      setPosition(position);
      const frameQuery = new URLSearchParams({recording: recordingId, index: position});
      await showFrame("/api/studio/video/frame?" + frameQuery, recording.name + " · frame " + position,
        value.display, false, true);
      replayFrame = position;
    }
    if (recording?.id === recordingId && value.status !== "running" && value.status !== "idle") {
      markers = value.markers ?? {};
      updateVideoControls();
    }
  } catch (error) {
    if (recording?.id === recordingId) notice(error.message, true);
  } finally {
    if (recording?.id === recordingId && videoReplay.status === "running") {
      replayTimer = setTimeout(() => pollReplay(recordingId), 700);
    }
  }
}

function showRecording(value) {
  recording = value;
  markers = {};
  replayFrame = undefined;
  byId("recording-name").textContent = recording.name;
  byId("recording-choices").hidden = true;
  byId("video-controls").hidden = byId("recording-opened").hidden = false;
  for (const id of ["frame-index", "seek", "range-start", "range-end"]) byId(id).max = recording.count - 1;
  byId("range-start").value = 0;
  byId("range-end").value = recording.count - 1;
  setPosition(0);
}

function initVideo() {
  byId("recording-form").addEventListener("submit", event => {
    event.preventDefault();
    action(async () => {
      clearSelection();
      await loadMetadata();
      if (!pipeline.value) populatePipelines(defaultPipeline());
      notice("Opening recording…");
      showRecording(await post("/api/studio/video/open", {path: byId("recording-path").value,
        offset: Number(byId("offset").value)}));
      sessionStorage.setItem("vision-recording", JSON.stringify(recording));
      notice();
      await seek(0);
      byId("frame-index").focus();
    });
  });
  byId("close-recording").addEventListener("click", () => {
    if (busy || videoReplay.status === "running") return;
    clearTimeout(replayTimer);
    clearResultPanel();
    recording = undefined;
    markers = {};
    replayStatus({status: "idle"});
    sessionStorage.removeItem("vision-recording");
    byId("recording-form").reset();
    byId("recording-choices").hidden = false;
    byId("recording-opened").hidden = byId("video-controls").hidden = true;
    byId("range-options").open = false;
    notice();
    byId("recording-path").focus();
  });
  byId("frame-index").addEventListener("change", event => seek(Number(event.target.value)));
  byId("seek").addEventListener("input", event => seek(Number(event.target.value)));
  byId("previous").addEventListener("click", () => seek(index - 1));
  byId("next").addEventListener("click", () => seek(index + 1));
  byId("replay-form").addEventListener("submit", event => {
    event.preventDefault();
    action(async () => {
      const value = await post("/api/studio/video/replay", {...runOptions(), recording: recording.id,
        start: index, players: Number(byId("players").value), interval: Number(byId("replay-interval").value),
        confirmation_frames: Number(byId("replay-confirmation").value),
        paced: byId("replay-speed").value === "real-time"});
      clearResultPanel();
      replayFrame = undefined;
      markers = {};
      byId("manual-video").open = false;
      replayStatus(value);
      pollReplay(recording.id);
    });
  });
  byId("stop-replay").addEventListener("click", () => action(async () => {
    await post("/api/studio/video/stop", {recording: recording.id});
  }));
  for (const phase of ["setup", "start"]) {
    byId("mark-" + phase).addEventListener("click", () => previewMarker(phase, index));
  }
  byId("alternate-setup").addEventListener("click", () => {
    if (currentRun) previewMarker("setup", currentRun.summary.frame.index,
      1 - currentRun.display.hex_layout.orientation);
  });
  byId("accept").addEventListener("click", () => action(async () => {
    const id = runList.value;
    const phase = currentRun.summary.phase;
    markers = await post("/api/studio/video/accept", {id, recording: recording.id});
    byId("accept").hidden = byId("alternate-setup").hidden = true;
    notice(phaseNames[phase] + " accepted.");
  }));
  byId("run-frame").addEventListener("click", () => runVideo(index, index, 1));
  byId("range-form").addEventListener("submit", event => {
    event.preventDefault();
    runVideo(...["start", "end", "step"].map(key => Number(byId("range-" + key).value)));
  });
  if (sessionStorage.getItem("vision-recording")) {
    action(async () => {
      await loadMetadata();
      populatePipelines(defaultPipeline());
      const previous = JSON.parse(sessionStorage.getItem("vision-recording"));
      try {
        await get("/api/studio/video/frame?" + new URLSearchParams({recording: previous.id, index: 0, format: "info"}));
      } catch {
        sessionStorage.removeItem("vision-recording");
        return;
      }
      showRecording(previous);
      await pollReplay(previous.id);
      if (videoReplay.status === "idle") await seek(0);
    });
  }
}

function updateVideoControls() {
  const game = selectedPipeline()?.reader === "game.Game.inspect";
  const enabled = Boolean(recording && game);
  const playing = videoReplay.status === "running";
  byId("manual-video").hidden = playing;
  byId("start-replay").disabled = busy || playing || !enabled;
  byId("stop-replay").hidden = !playing;
  for (const id of ["frame-index", "seek", "previous", "next", "players", "pipeline", "weights",
    "replay-interval", "replay-confirmation", "replay-speed", "open-results", "close-recording"]) {
    byId(id).disabled = busy || playing;
  }
  byId("video-game-controls").hidden = !game;
  const status = byId("markers");
  status.hidden = !enabled || markers.setup == null;
  status.textContent = [phaseNames.setup + " " + (markers.setup ?? "—"),
    phaseNames.start + " " + (markers.opening ?? "—")].join(" · ");
  const pending = currentRun?.request?.recording === recording?.id && Number.isInteger(currentRun?.request?.index)
    && !currentRun?.issue && !byId("accept").hidden ? phaseNames[currentRun.summary.phase] : "";
  byId("video-next-step").textContent = pending ? "Check frame " + index + " in the preview, then accept " + pending + "."
    : markers.setup == null ? "Seek to a clear view of the board before opening placements, then mark Board Setup."
    : markers.opening == null ? "Seek to the completed opening, then mark Opening Complete."
    : "Seek to a frame from play or process a range.";
  byId("mark-setup").disabled = busy || playing || !enabled;
  byId("mark-start").disabled = busy || playing || !enabled || markers.setup == null || index <= markers.setup;
  const canRun = Boolean(!busy && !playing && recording && (!game || markers.setup != null));
  byId("run-frame").disabled = byId("range-form").querySelector("button").disabled = !canRun;
}

function previewMarker(phase, position, orientation = 0) {
  return action(async () => {
    const generation = selectionRevision;
    const result = await post("/api/studio/video/mark", {...runOptions(), phase, index: position,
      recording: recording.id, orientation, players: Number(byId("players").value)});
    if (generation !== selectionRevision) return;
    await refresh(result.summary.id);
    if (generation === selectionRevision) await showResult(result.summary.id);
    notice(result.issue ?? "Review the labeled overlay before accepting " + phaseNames[phase] + ".", !!result.issue);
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
  byId("pipeline-settings").hidden = !definition;
  byId("pipeline-form").querySelector('button[type="submit"]').disabled = !definition;
  if (!definition) {
    byId("pipeline-name").value = byId("pipeline-id").value = "";
    byId("pipeline-info").textContent = "";
    byId("binding-field").hidden = true;
    byId("pipeline-editor").replaceChildren();
    return;
  }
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
  const panels = {results: "algorithm-results", compare: "algorithm-compare",
    pipelines: "algorithm-pipelines", filters: "experimental-filters"};
  const switches = [...document.querySelectorAll("[data-algorithm-tool]")];
  for (const button of switches) button.addEventListener("click", () => {
    const selected = button.dataset.algorithmTool;
    for (const entry of switches) {
      const tool = entry.dataset.algorithmTool;
      byId(panels[tool]).hidden = tool !== selected;
      entry.setAttribute("aria-pressed", String(tool === selected));
    }
    notice();
  });
  byId("open-pipelines").addEventListener("click", () => action(async () => {
    await loadMetadata();
    populatePipelines(pipeline.value);
    byId("pipeline-form").hidden = false;
    pipeline.focus();
  }));
  byId("pipeline-form").addEventListener("submit", event => {
    event.preventDefault();
    action(async () => {
      const definition = selectedPipeline();
      if (!definition) return;
      const values = {};
      for (const [key, , choices] of editorOptions[definition.reader]) {
        const input = byId("pipeline-form").elements[key];
        values[key] = choices ? (key === "players" ? Number(input.value) : input.value) : input.checked;
      }
      const request = {source: pipelineKey(definition), id: byId("pipeline-id").value,
        name: byId("pipeline-name").value, options: values};
      if (byId("binding").value !== "keep") request.weights = byId("binding").value;
      const saved = await post("/api/studio/pipeline", request);
      metadata = undefined;
      await loadMetadata();
      populatePipelines(pipelineKey(saved));
      notice("Saved " + saved.name + " · v" + saved.version + ".");
    });
  });
  import("./filters.js").catch(error => notice(error.message, true));
  import("./compare.js").catch(error => notice(error.message, true));
}

function defaultPipeline() {
  if (page === "video" || (page === "image" && byId("phase").value !== "standalone")) return "photo-game@2";
  return "standalone-photo@2";
}

async function init() {
  markPage();
  pipeline.addEventListener("change", () => {
    updatePipelineOptions();
    if (page === "algorithms") return;
    if (page === "video" && recording) seek(index);
    else clearResultPanel();
  });
  byId("open-results").addEventListener("click", () => action(async () => {
    const generation = selectionRevision;
    await refresh(runList.value);
    if (generation !== selectionRevision) return;
    resultPanel.hidden = false;
    runList.focus();
  }));
  byId("close-result").addEventListener("click", () => {
    clearResultPanel();
    notice();
    if (page === "video" && recording) {
      seek(index);
      byId("frame-index").focus();
    } else {
      byId("open-results").focus();
    }
  });
  runList.addEventListener("change", () => {
    showResult(runList.value).catch(error => notice(error.message, true));
    if (page === "image") updateAttemptControls();
    if (page === "video") updateVideoControls();
  });
  ({image: initImage, video: initVideo, algorithms: initAlgorithms})[page]();
  const requested = new URLSearchParams(location.search).get("result");
  if (requested && page === "image") {
    await Promise.all([loadMetadata(), refresh(requested)]);
    const attempt = state.attempts.find(item => item.id === requested && item.workflow === "image");
    if (attempt && !attempt.historical) {
      photoMode = attempt.phase === "standalone" ? "standalone" : "game";
      byId("phase").value = attempt.phase;
      byId("players").value = state.players;
      populatePipelines(pipelineKey(attempt.pipeline));
      renderPhotoWorkflow();
    }
  }
  if (requested) await showResult(requested);
}

init().catch(error => notice(error.message, true));
