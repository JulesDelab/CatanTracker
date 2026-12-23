import {drawMap, drawPhoto, drawTopDown, resourceName} from "./canvas.js";
import {byId, node} from "./client.js";

byId("viewer").innerHTML = `      <div class="stage-tabs" id="stage-tabs" role="group" aria-label="Vision pipeline stages">
        <button type="button" data-stage="regions" aria-pressed="false">Find board</button>
        <button type="button" data-stage="layout" aria-pressed="true">Read hex layout</button>
        <button type="button" data-stage="pieces" aria-pressed="false">Read pieces</button>
      </div>
      <div id="frame-comparison" class="comparison">
        <section class="panel image-panel" aria-labelledby="original-title">
          <div class="panel-heading">
            <h2 id="original-title">Input image</h2>
            <div class="toggle" id="input-view-controls" role="group" aria-label="Input preview" hidden>
              <button type="button" data-input-view="full" aria-pressed="true">Full image</button>
              <button type="button" data-input-view="crop" aria-pressed="false">Board crop</button>
            </div>
          </div>
          <div class="image-well original-well">
            <p class="empty" id="input-placeholder">Choose an image to inspect.</p>
            <img id="original" alt="Original image before vision processing" hidden>
            <canvas id="input-crop" role="img" aria-label="Board crop" hidden></canvas>
          </div>
          <div class="image-caption input-caption">
            <span id="image-caption">PNG or JPEG</span>
            <span class="image-meta" id="dimensions"></span>
          </div>
        </section>
        <section class="panel image-panel" id="inspection-result" aria-labelledby="result-title">
          <div class="panel-heading">
            <h2 id="result-title">Hex layout</h2>
            <div class="toggle" id="view-controls" hidden>
              <button type="button" data-view="map" aria-pressed="true">Map</button>
              <button type="button" data-view="overlay" aria-pressed="false">Overlay</button>
              <button type="button" data-view="rectified" hidden aria-pressed="false">Top-down</button>
            </div>
          </div>
          <div class="image-well result-well">
            <p class="empty" id="result-placeholder">Choose an image to see the result.</p>
            <canvas id="result-canvas" aria-label="Vision pipeline result" role="img" hidden></canvas>
          </div>
          <div>
            <div class="result-summary">
              <div class="image-caption" id="result-caption"></div>
              <label class="map-values" id="map-value-control" hidden>
                <input type="checkbox" id="show-tile-values" checked> Tile values
              </label>
            </div>
            <p id="map-legend" class="map-legend" hidden>
              🌾 Wheat · 🌲 Wood · 🐑 Sheep · 🧱 Brick · ⛏️ Ore
            </p>
          </div>
        </section>
      </div>

      <section class="panel stages" id="inspection-diagnostics" aria-labelledby="stages-title">
        <div class="panel-heading stages-heading">
          <h2 id="stages-title">Tile readings</h2>
        </div>
        <div class="stage-content" id="stage-content">
          <p class="empty">Diagnostics appear after an inspection.</p>
        </div>
      </section>
`;
const showTileValues = byId("show-tile-values");
let original = byId("original");
const inputCrop = byId("input-crop");
const inputViewControls = byId("input-view-controls");
const inputViewButtons = inputViewControls.querySelectorAll("button");
const resultCanvas = byId("result-canvas");
const stageTabs = byId("stage-tabs");
const stageContent = byId("stage-content");
const viewControls = byId("view-controls");

let frame, result, replaying;
let selectedStage = "layout";
let inputView = "full";
let boardView = "map";
let revision = 0;

export function clearFrame() {
  ++revision;
  byId("viewer").hidden = true;
  frame = result = replaying = undefined;
  original.removeAttribute("src");
  inputCrop.width = resultCanvas.width = 0;
  byId("input-placeholder").hidden = false;
  byId("image-caption").textContent = "";
  byId("dimensions").textContent = "";
  inputView = "full";
  boardView = "map";
  selectStage("layout");
}

export async function showFrame(url, name, display, setupPreview = false, liveReplay = false) {
  const request = ++revision;
  const sameStage = liveReplay && replaying && Boolean(display?.board) === Boolean(result?.board)
    && result?.board?.status === display?.board?.status;
  const image = new Image();
  image.src = url;
  const rectified = display?.top_down ? new Image() : null;
  if (rectified) rectified.src = display.top_down;
  try {
    await Promise.all([image.decode(), rectified?.decode().catch(() => {})]);
  } catch (error) {
    if (request === revision) throw error;
    return;
  }
  if (request !== revision) return;
  frame = {image, rectified: rectified?.naturalWidth ? rectified : null};
  result = display;
  replaying = liveReplay;
  byId("viewer").hidden = false;
  for (const id of ["stage-tabs", "inspection-result", "inspection-diagnostics"]) byId(id).hidden = !display;
  stageTabs.querySelector('[data-stage="pieces"]').hidden = setupPreview;
  byId("frame-comparison").classList.toggle("preview-only", !display);
  image.id = original.id;
  image.alt = original.alt;
  original.replaceWith(image);
  original = image;
  byId("input-placeholder").hidden = true;
  byId("image-caption").textContent = name;
  if (!sameStage) boardView = frame.rectified ? "rectified" : setupPreview ? "overlay" : "map";
  selectStage(sameStage ? selectedStage : frame.rectified ? "layout" : display?.board ? "pieces" : display?.hex_layout ? "layout" : "regions");
}

function renderInspection() {
  renderInput();
  renderResult();
  renderStage();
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
  const canRectify = selectedStage === "layout" && frame?.rectified && terrain?.grid_to_top_down;
  viewControls.querySelector('[data-view="rectified"]').hidden = !canRectify;
  if (!canRectify && boardView === "rectified") boardView = "overlay";
  const unavailable = result?.board?.status === "alignment_unavailable";
  const last = unavailable && pieces ? result.last_accepted_board : null;
  const tracked = replaying && pieces && boardView === "map" ? result?.last_accepted_board : null;
  const state = pieces ? last || tracked || result?.board : terrain;
  const aligned = Boolean(state?.tiles?.length) && !regions;
  const mapVisible = aligned && (last || boardView === "map");
  const boxes = result?.detector?.zones?.board?.detections;
  const canDraw = regions ? Boolean(zones.board || zones.tray) : aligned || (pieces && Boolean(boxes));
  const placeholder = byId("result-placeholder");
  const caption = byId("result-caption");
  byId("result-title").textContent = {regions: "Board region", layout: "Hex layout", pieces: "Piece candidates"}[selectedStage];
  viewControls.hidden = !aligned || Boolean(last);
  byId("map-value-control").hidden = !mapVisible;
  byId("map-legend").hidden = !mapVisible;
  for (const button of viewControls.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", button.dataset.view === boardView);
  }
  resultCanvas.hidden = !canDraw;
  placeholder.hidden = canDraw;
  placeholder.textContent = unavailable ? "Alignment unavailable" : result ? (regions ? "Board not found." : "No result to display.") : "Choose an image to see the result.";
  caption.textContent = "";
  if (!canDraw) return;

  if (regions) {
    drawPhoto(resultCanvas, frame.image, {zones});
    caption.textContent = "Detected board outline";
    return;
  }
  if (mapVisible) drawMap(resultCanvas, state, result.map, {pieces, values: showTileValues.checked});
  else if (boardView === "rectified") drawTopDown(resultCanvas, frame.rectified, terrain, result.map);
  else drawPhoto(resultCanvas, frame.image, {bounds: zones.board, state: aligned ? state : undefined,
    grid: aligned && terrain?.edges ? {edges: terrain.edges, vertices: terrain.intersections} : undefined,
    locationIds: !pieces && Boolean(result.reference_revision),
    detections: pieces ? boxes : undefined});

  if (!aligned) caption.textContent = `${boxes.length} local board detections`;
  else if (last) caption.textContent = "Alignment unavailable · Last accepted board";
  else if (tracked) caption.textContent = `Tracked · ${state.roads.length} roads · ${state.buildings.length} buildings`;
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
  const {board, tray} = result.zones;
  if (!board) describe("Use a clear overhead image showing the entire board and the edges of the land hexes.");
  readout([["Board bounds (px)", board?.join(", ") ?? "Board not found"]]);
  const previews = [];
  if (board) previews.push(["Board crop", {bounds: board}]);
  if (tray) previews.push(["Tray crop", {bounds: tray}]);
  if (result.tray_locator_mask) previews.push(["Tray locator mask", result.tray_locator_mask]);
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
  const groups = layout.color_groups;
  const method = groups ? "Board-relative colors" : {setup_photo: "Aligned to Board Setup", file_calibration: "Aligned to file calibration"}[layout.source]
    ?? "Board outline and tile color";
  const readings = [["Method", method], ["Terrain recognized", `${countTerrain(layout)} of ${layout.tiles.length}`]];
  if (layout.refined_corners) readings.push(["Refined perimeter corners", String(layout.refined_corners)]);
  if (layout.supported_seams) readings.push(["Printed seams detected", `${layout.supported_seams} of ${Object.keys(layout.edges).length}`]);
  if (layout.outline_agreement != null) readings.push(["Outline agreement", `${Math.round(layout.outline_agreement * 100)}%`]);
  readout(readings);
  if (groups?.length) {
    const swatches = node("div", undefined, "color-groups");
    for (const group of groups) {
      const swatch = node("span");
      swatch.style.backgroundColor = `rgb(${group.rgb.join(",")})`;
      swatch.title = "Median RGB " + group.rgb.join(", ");
      const item = node("div");
      item.append(swatch, `${group.id} · ${group.terrain ?? "unknown"} (${group.count})`);
      swatches.append(item);
    }
    stageContent.append(swatches);
    describe("Swatches show the median color and tile count for each group on this board. Ambiguous readings stay unknown.");
  } else if (groups) describe("Too few readable tiles to compare colors across the board.");
  describe("Tile match counts how many of six sampled areas agree on the terrain. Four are needed to show a terrain label.");
  const needsTemplates = layout.tiles.some(tile => tile.number_status === "templates_required");
  if (needsTemplates) describe("Number matching requires local token templates.");
  else if (layout.tiles.some(tile => tile.number_match)) describe("Number match shows the template score and its lead over the next candidate.");
  table(["Tile ID", ...(groups ? ["Group"] : []), "Resource", "Tile match", "Value", "Number match"], layout.tiles.map(tile =>
    [tile.id, ...(groups ? [tile.color_group ?? "—"] : []), resourceName(tile.terrain) || "Desert",
      tile.supporting_sectors == null ? "—" : `${tile.supporting_sectors}/6`,
      tile.terrain === "desert" ? "—" : tile.number ?? "Unknown", numberMatch(tile)]));
  const inferred = Object.entries(layout.inventory?.inferred_numbers ?? {});
  if (inferred.length) readout([["Inventory inference", inferred.map(([id, value]) => id + " " + value).join(", ")]]);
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

function observationTime(observation) {
  if (!observation) return "Unknown";
  if (observation.source_seconds != null) return `Frame ${observation.index} · ${observation.source_seconds.toFixed(3)} s estimated`;
  return `Inspection ${observation.sequence + 1} · Capture time unknown`;
}

function piecesStage() {
  const {board} = result;
  if (board?.status === "alignment_unavailable") {
    describe("Alignment unavailable");
    readout([["Reason", board.registration.reason.replaceAll("_", " ")],
      ["Last accepted board", observationTime(result.last_accepted_board?.observed_at)]]);
    return;
  }
  if (!board?.tiles?.length) {
    if (!result.zones.board) describe("The board must be visible to read pieces.");
    else describe(board?.status?.replaceAll("_", " ") ?? "No piece readings for this frame.");
    if (result.detector) detectorDetails();
    return;
  }
  const blocked = board.tiles.find(tile => tile.id === board.robber?.tile_id);
  const unknownTypes = board.buildings.filter(piece => !piece.type).length;
  const colorStatus = board.player_color_status === "locked"
    ? `Locked · ${Object.keys(board.player_palette.colors).join(", ")}`
    : ({single_photo: "Single photo · blue, red, orange", legacy: "Development color masks"}[board.player_color_status]
      ?? "Awaiting opening placements");
  if (board.player_color_status === "single_photo") describe("Use Opening Complete in the game photo workflow to learn the player colors.");
  describe("Unlisted locations are unknown. Building candidates can have an unknown type.");
  readout([["Player colors", colorStatus], ["Road candidates", board.roads.length], ["Building candidates", board.buildings.length],
    ["Unknown building types", unknownTypes], ["Robber candidate", blocked
      ? [blocked.id, resourceName(blocked.terrain, ""), blocked.number].filter(value => value != null && value !== "").join(" · ") : "Unknown"]]);
  if (board.visibility) {
    const occluded = Object.entries(board.visibility).filter(([, value]) => value === "occluded").map(([key]) => key);
    readout([["Observation", observationTime(result.observation)], ["Occluded", String(occluded.length)],
      ["Alignment inliers", String(board.registration.inliers)]]);
    if (occluded.length) table(["Occluded location", "Last seen"], occluded.map(key => [
      key, observationTime(result.last_accepted_board?.last_seen?.[key]),
    ]));
    if (result.robber_change) {
      const change = result.robber_change;
      readout([["Robber change", change.from_tile + " → " + change.to_tile],
        ["Last old sighting", observationTime(change.last_supported_old)],
        ["First new sighting", observationTime(change.first_supported_new)]]);
    }
  }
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
  const checkpoint = detector.weights?.split(/[\\/]/).at(-1) ?? "Local checkpoint";
  for (const [zone, box] of Object.entries(detector.zones)) {
    const detections = box.detections ?? [];
    const details = node("details", undefined, "stage-details");
    details.append(node("summary", `${zone === "board" ? "Board" : "Tray"} detector · ${checkpoint}`));
    if (detections.length) {
      figures([["Detector boxes", {bounds: result.zones[zone], detections}]], details);
      table(["Object", "Confidence", "Box in original pixels"], detections.map(detection =>
        [detection.class.replaceAll("_", " "), `${Math.round(detection.confidence * 100)}%`,
          detection.frame_xyxy.map(Math.round).join(", ")]), details);
    } else details.append(node("p", "No objects passed the detector confidence threshold.", "stage-description"));
    stageContent.append(details);
  }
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


showTileValues.addEventListener("change", renderResult);
const stageButtons = stageTabs.querySelectorAll("[data-stage]");
function selectStage(stage) {
  selectedStage = stage;
  for (const tab of stageButtons) tab.setAttribute("aria-pressed", String(tab.dataset.stage === stage));
  renderInspection();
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
