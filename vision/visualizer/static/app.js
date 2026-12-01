import {drawMap, drawPhoto} from "./canvas.js";

const byId = id => document.getElementById(id);
const fileInput = byId("file");
const playersInput = byId("players");
const gameForm = byId("game-form");
const newGame = byId("new-game");
const gameSteps = byId("game-steps");
const setupPreview = byId("setup-preview");
const setupPhoto = byId("setup-photo");
const showTileValues = byId("show-tile-values");
const pieceSettings = byId("piece-settings");
const weightsInput = byId("weights");
const original = byId("original");
const inputCrop = byId("input-crop");
const inputViewControls = byId("input-view-controls");
const inputViewButtons = inputViewControls.querySelectorAll("button");
const resultCanvas = byId("result-canvas");
const stageTabs = byId("stage-tabs");
const stageContent = byId("stage-content");
const viewControls = byId("view-controls");
let settings;
let game;
let frame;
let result;
let selectedStage = "layout";
let inputView = "full";
let boardView = "map";
let busy = false;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function notice(message = "", error = false) {
  const element = byId("notice");
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

function syncControls() {
  fileInput.disabled = !settings || busy;
  playersInput.disabled = !settings || busy;
  newGame.disabled = playersInput.disabled || !playersInput.value;
  const canRunDetector = frame && (!game || (frame.gameId === game.id && frame.gameStage === "gameplay"));
  pieceSettings.hidden = selectedStage !== "pieces" || !canRunDetector || !settings?.weights.length;
  pieceSettings.disabled = busy;
}

function renderGame() {
  const stage = game?.stage;
  const instructions = {
    setup: "Upload an overhead photo with all tiles and number tokens in place. Keep the robber and player pieces off the board.",
    opening: "Upload a separate overhead photo once every player has placed two settlements and two roads.",
    gameplay: `Colors locked (${game?.colors.join(", ")}). Upload a gameplay photo whenever you want to inspect the board.`,
  };
  const uploadLabels = {setup: "Upload setup photo", opening: "Upload opening photo", gameplay: "Upload gameplay photo"};
  byId("game-title").textContent = game ? `Game setup · ${game.players} players` : "Game setup";
  byId("game-instructions").textContent = instructions[stage] ?? "Choose the player count to set up piece colors for a game.";
  byId("file-label").textContent = uploadLabels[stage] ?? "Inspect a photo";
  newGame.textContent = game ? "Start new game" : "Start game";
  gameSteps.hidden = !game;
  for (const item of gameSteps.children) {
    if (item.dataset.gameStage === stage) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  }
  setupPreview.hidden = !game?.setup_url;
  if (game?.setup_url && setupPhoto.getAttribute("src") !== game.setup_url) setupPhoto.src = game.setup_url;
  if (setupPreview.hidden) {
    setupPreview.open = false;
    setupPhoto.removeAttribute("src");
  }
}

function renderInspection() {
  renderInput();
  renderResult();
  renderStage();
}

async function loadFrame(file) {
  if (file.size === 0 || file.size > settings.max_bytes) {
    throw new Error("Choose a PNG or JPEG image no larger than 20 MiB.");
  }
  const url = URL.createObjectURL(file);
  const image = new Image();
  image.src = url;
  try {
    await image.decode();
  } catch {
    URL.revokeObjectURL(url);
    throw new Error("The browser could not open this image. Choose a readable PNG or JPEG.");
  }
  if (image.naturalWidth * image.naturalHeight > 16_000_000) {
    URL.revokeObjectURL(url);
    throw new Error("Choose an image with at most 16 megapixels.");
  }
  if (frame) URL.revokeObjectURL(frame.url);
  frame = {file, url, image, gameId: game?.id, gameStage: game?.stage};
  original.src = url;
  byId("input-placeholder").hidden = true;
  byId("image-caption").textContent = file.name;
}

function clearInspection() {
  if (frame) URL.revokeObjectURL(frame.url);
  frame = result = undefined;
  original.removeAttribute("src");
  byId("input-placeholder").hidden = false;
  byId("image-caption").textContent = "PNG or JPEG";
  byId("dimensions").textContent = "";
}

function receiveGame(updatedGame) {
  if (game?.id !== updatedGame?.id) clearInspection();
  game = updatedGame;
  renderGame();
}

async function createGame(event) {
  event.preventDefault();
  if (!settings || busy || !playersInput.value) return;
  busy = true;
  syncControls();
  try {
    const options = new URLSearchParams({players: playersInput.value, previous: game?.id ?? ""});
    const response = await fetch(`/api/game?${options}`, {method: "POST"});
    const data = await response.json();
    if (Object.hasOwn(data, "game")) receiveGame(data.game);
    if (!response.ok) throw new Error(data.error ?? "Could not start a game.");
    playersInput.value = "";
    notice();
    selectStage("layout");
  } catch (error) {
    renderInspection();
    notice(error.message, true);
  } finally {
    busy = false;
    syncControls();
  }
}

async function inspectSelection(file) {
  if (!settings || busy || (!frame && !file)) return;
  busy = true;
  notice("Inspecting the selected frame…");
  syncControls();
  try {
    if (file) {
      await loadFrame(file);
      if (game) selectStage(game.stage === "setup" ? "layout" : "pieces");
    }
    result = undefined;
    renderInspection();
    const options = new URLSearchParams(game ? {game: frame.gameId, stage: frame.gameStage} : {preset: "read", region: "auto"});
    if (weightsInput.value && (!game || frame.gameStage === "gameplay")) options.set("weights", weightsInput.value);
    const endpoint = game ? "/api/game/frame" : "/api/run";
    const response = await fetch(`${endpoint}?${options}`, {
      method: "POST",
      headers: {"Content-Type": "application/octet-stream"},
      body: frame.file,
    });
    const data = await response.json();
    if (Object.hasOwn(data, "game")) receiveGame(data.game);
    if (!response.ok) throw new Error(data.error ?? "The pipeline failed.");
    result = game ? data.result : data;
    notice(data.issue, Boolean(data.issue));
    renderInspection();
  } catch (error) {
    renderInspection();
    notice(error.message, true);
  } finally {
    busy = false;
    syncControls();
  }
}

function renderInput() {
  const locating = selectedStage === "regions";
  const bounds = locating ? undefined : result?.zones.board;
  const showCrop = Boolean(bounds) && inputView === "crop";
  byId("original-title").textContent = locating ? "Original image" : "Input image";
  inputViewControls.hidden = locating || !frame;
  for (const button of inputViewButtons) {
    const cropButton = button.dataset.inputView === "crop";
    button.setAttribute("aria-pressed", String(cropButton === showCrop));
    if (cropButton) button.disabled = !bounds;
  }
  original.hidden = !frame || showCrop;
  inputCrop.hidden = !showCrop;
  if (!frame) return;
  let size = [frame.image.naturalWidth, frame.image.naturalHeight];
  if (showCrop) {
    const [left, top, right, bottom] = bounds;
    size = [right - left, bottom - top];
    drawPhoto(inputCrop, frame.image, {bounds});
  }
  byId("dimensions").textContent = size.join(" × ");
}

function renderResult() {
  const zones = result?.zones ?? {};
  const regions = selectedStage === "regions";
  const pieces = selectedStage === "pieces";
  const terrain = result?.hex_layout;
  const state = pieces ? result?.board : terrain;
  const aligned = Boolean(state?.tiles?.length) && !regions;
  const mapVisible = aligned && boardView === "map";
  const boxes = result?.detector?.zones.board.detections;
  const canDraw = regions ? Boolean(zones.board) : aligned || (pieces && Boolean(boxes));
  const placeholder = byId("result-placeholder");
  const caption = byId("result-caption");
  byId("result-title").textContent = {regions: "Board region", layout: "Hex layout", pieces: "Piece candidates"}[selectedStage];
  viewControls.hidden = !aligned;
  byId("map-value-control").hidden = !mapVisible;
  byId("map-legend").hidden = !mapVisible;
  for (const button of viewControls.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", button.dataset.view === boardView);
  }
  resultCanvas.hidden = !canDraw;
  placeholder.hidden = canDraw;
  placeholder.textContent = result ? (regions ? "Board not found." : "No result to display.") : "Choose an image to see the result.";
  caption.textContent = "";
  if (!canDraw) return;

  if (regions) {
    drawPhoto(resultCanvas, frame.image, {zones});
    caption.textContent = "Detected board outline";
    return;
  }
  if (mapVisible) drawMap(resultCanvas, state, result.map, {pieces, values: showTileValues.checked});
  else drawPhoto(resultCanvas, frame.image, {bounds: zones.board, state: aligned ? state : undefined,
    grid: aligned && !pieces ? {edges: terrain.edges, vertices: terrain.intersections} : undefined,
    detections: aligned ? undefined : boxes});

  if (!aligned) caption.textContent = `${boxes.length} local board detections`;
  else if (pieces) caption.textContent = `${state.roads.length} road candidates · ${state.buildings.length} building candidates`;
  else caption.textContent = `${countTerrain(terrain)} of ${terrain.tiles.length} terrain tiles recognized`;
}

function countTerrain(layout) {
  return layout.tiles.filter(tile => tile.terrain !== null).length;
}

function describe(text) {
  stageContent.append(node("p", text, "stage-description"));
}

function readout(entries) {
  const list = node("dl", undefined, "readout");
  for (const [key, value] of entries) {
    const entry = node("div");
    entry.append(node("dt", key), node("dd", value));
    list.append(entry);
  }
  stageContent.append(list);
}

function figures(previews, container = stageContent) {
  const grid = node("div", undefined, "stage-figures");
  for (const [caption, preview] of previews) {
    const figure = node("figure");
    let visual;
    if (typeof preview === "string") {
      visual = node("img");
      visual.alt = caption;
      visual.src = preview;
    } else {
      visual = node("canvas");
      visual.setAttribute("role", "img");
      visual.setAttribute("aria-label", caption);
      drawPhoto(visual, frame.image, preview);
    }
    figure.append(visual, node("figcaption", caption));
    grid.append(figure);
  }
  container.append(grid);
}

function table(headers, rows, container = stageContent) {
  const wrap = node("div", undefined, "table-wrap");
  const table = node("table");
  const head = table.createTHead().insertRow();
  for (const header of headers) {
    const cell = node("th", header);
    cell.scope = "col";
    head.append(cell);
  }
  const body = table.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) row.append(node("td", value));
  }
  wrap.append(table);
  container.append(wrap);
}

function regionStage() {
  const {board} = result.zones;
  if (!board) describe("Use a clear overhead image showing the entire board and the edges of the land hexes.");
  readout([["Board bounds (px)", board?.join(", ") ?? "Board not found"]]);
  const previews = [];
  if (board) previews.push(["Board crop", {bounds: board}]);
  if (result.locator_mask) previews.push(["Board locator mask", result.locator_mask]);
  if (previews.length) figures(previews);
}

function layoutStage() {
  const layout = result.hex_layout;
  if (layout?.status !== "aligned") {
    describe("The grid could not be aligned. Use a clear overhead image that shows all 19 hexes.");
    if (layout?.outline_agreement != null) readout([["Outline agreement", `${Math.round(layout.outline_agreement * 100)}%`]]);
    return;
  }
  const method = layout.source === "setup_photo" ? "Aligned to setup photo" : "Board outline and tile color";
  const readings = [["Method", method], ["Terrain recognized", `${countTerrain(layout)} of ${layout.tiles.length}`]];
  if (layout.outline_agreement != null) readings.push(["Outline agreement", `${Math.round(layout.outline_agreement * 100)}%`]);
  readout(readings);
  describe("Tile match counts how many of six sampled areas agree on the terrain. Four are needed to show a terrain label.");
  const needsTemplates = layout.tiles.some(tile => tile.number_status === "templates_required");
  if (needsTemplates) describe("Number matching requires local token templates.");
  else if (layout.tiles.some(tile => tile.number_match)) describe("Number match shows the template score and its lead over the next candidate.");
  table(["Tile ID", "Terrain", "Tile match", "Value", "Number match"], layout.tiles.map(tile =>
    [tile.id, tile.terrain ?? "Unknown", tile.supporting_sectors == null ? "—" : `${tile.supporting_sectors}/6`,
      tile.terrain === "desert" ? "—" : tile.number ?? "Unknown", numberMatch(tile)]));
}

function numberMatch(tile) {
  const match = tile.number_match;
  if (match) {
    const score = `${match.score} · lead ${match.margin}`;
    return tile.number_status === "ambiguous" ? `Tentative ${match.candidate} · ${score}` : score;
  }
  if (tile.number_status === "unreadable") return "Unreadable";
  return "—";
}

function piecesStage() {
  const {board} = result;
  if (!board?.tiles?.length) {
    if (!result.zones.board) describe("The board must be visible to read pieces.");
    else describe("The hex grid could not be aligned. Use a clear overhead image showing the whole board.");
    if (result.detector) detectorDetails();
    return;
  }
  const blocked = board.tiles.find(tile => tile.id === board.robber.tile_id);
  const unknownTypes = board.buildings.filter(piece => !piece.type).length;
  const colorStatus = board.player_color_status === "locked"
    ? `Locked · ${Object.keys(board.player_palette.colors).join(", ")}`
    : ({single_photo: "Single photo · blue, red, orange", legacy: "Development color masks"}[board.player_color_status]
      ?? "Awaiting opening placements");
  if (board.player_color_status === "single_photo") describe("Use game setup to learn white and other player colors.");
  describe("Unlisted locations are unknown. Building candidates can have an unknown type.");
  readout([["Player colors", colorStatus], ["Road candidates", board.roads.length], ["Building candidates", board.buildings.length],
    ["Unknown building types", unknownTypes], ["Robber candidate", blocked
      ? [blocked.id, blocked.terrain, blocked.number].filter(value => value != null).join(" · ") : "Unknown"]]);
  if (result.review_comparison) {
    const {roads, buildings, robber_tile: robberTile} = result.review_comparison;
    stageContent.append(node("h3", "Reviewed midgame comparison", "detail-heading"));
    const status = blocked?.id === robberTile ? `Match on ${robberTile}` : `Expected ${robberTile}`;
    readout([["Roads matched", `${roads.matches} of ${roads.reviewed} · ${roads.extra} extra`],
      ["Building locations matched", `${buildings.matches} of ${buildings.reviewed} · ${buildings.extra} extra`],
      ["Robber tile", status]]);
  }
  const rows = [
    ...board.roads.map(piece => [piece.edge_id, `${piece.color} road`, piece.evidence?.replaceAll("_", " ") ?? "Color stripe"]),
    ...board.buildings.map(piece => [piece.vertex_id, `${piece.color} ${piece.type ?? "building"}`,
      piece.type_evidence?.join(", ").replaceAll("_", " ") ?? "Type unknown"]),
  ];
  if (rows.length) table(["Location", "Candidate", "Evidence"], rows);
  if (Object.keys(result.masks ?? {}).length) {
    const details = node("details", undefined, "stage-details");
    details.append(node("summary", "Player-color masks"));
    figures(Object.entries(result.masks).map(([color, source]) => [`${color[0].toUpperCase()}${color.slice(1)} mask`, source]), details);
    stageContent.append(details);
  }
  if (result.detector) detectorDetails();
}

function detectorDetails() {
  const {detector} = result;
  const {detections} = detector.zones.board;
  const details = node("details", undefined, "stage-details");
  const checkpoint = detector.weights.split(/[\\/]/).at(-1);
  details.append(node("summary", `Local board detector · ${checkpoint}`));
  if (detections.length) {
    figures([["Board detector boxes", {bounds: result.zones.board, detections}]], details);
    table(["Object", "Confidence", "Box in original pixels"], detections.map(detection =>
      [detection.class.replaceAll("_", " "), `${Math.round(detection.confidence * 100)}%`,
        detection.frame_xyxy.map(Math.round).join(", ")]), details);
  } else details.append(node("p", "No objects passed the detector confidence threshold.", "stage-description"));
  stageContent.append(details);
}

const stages = {
  regions: ["Region diagnostics", regionStage],
  layout: ["Tile readings", layoutStage],
  pieces: ["Placement diagnostics", piecesStage],
};

function renderStage() {
  const [title, render] = stages[selectedStage];
  byId("stages-title").textContent = title;
  stageContent.replaceChildren();
  if (result) render();
  else stageContent.append(node("p", "Diagnostics appear after an inspection.", "empty"));
}

async function start() {
  try {
    const [response, session] = await Promise.all([fetch("/api/options"), fetch("/api/game")]);
    if (!response.ok || !session.ok) throw new Error("Could not load the local pipeline settings.");
    settings = await response.json();
    const current = await session.json();
    receiveGame(current.game);
    if (game && game.stage !== "setup") selectStage("pieces");
    for (const option of settings.weights) weightsInput.add(new Option(option.name, option.id));
    if (settings.weights.length && settings.detector_missing.length) {
      weightsInput.disabled = true;
      byId("detector-hint").textContent = "Local vision runtime unavailable.";
    }
    syncControls();
  } catch (error) {
    notice(error.message, true);
  }
}

gameForm.addEventListener("submit", createGame);
showTileValues.addEventListener("change", renderResult);
playersInput.addEventListener("change", syncControls);
fileInput.addEventListener("change", () => {
  const file = fileInput.files[0];
  fileInput.value = "";
  if (file) inspectSelection(file);
});
weightsInput.addEventListener("change", () => inspectSelection());
const stageButtons = stageTabs.querySelectorAll("[data-stage]");
function selectStage(stage) {
  selectedStage = stage;
  for (const tab of stageButtons) tab.setAttribute("aria-pressed", String(tab.dataset.stage === stage));
  renderInspection();
  syncControls();
}
for (const button of stageButtons) {
  button.addEventListener("click", () => selectStage(button.dataset.stage));
}
for (const button of inputViewButtons) {
  button.addEventListener("click", () => {
    inputView = button.dataset.inputView;
    renderInput();
  });
}
for (const button of viewControls.querySelectorAll("button")) {
  button.addEventListener("click", () => {
    boardView = button.dataset.view;
    renderResult();
  });
}

start();
