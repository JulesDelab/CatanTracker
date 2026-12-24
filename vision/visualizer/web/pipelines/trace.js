import {node} from "./client.js";
import {drawMap, drawPhoto} from "./canvas.js";

// Map the work the readers actually perform, including saved copies of the same reader.
const steps = {
  inputs: ["Inputs", "Source images used for this inspection."],
  regions: ["Locate regions", "Find the board and any requested tray in the source frame."],
  rectification: ["Rectification", "Project the board grid into a top-down view."],
  groups: ["Terrain groups", "Group color samples from the rectified tiles by terrain."],
  layout: ["Hex layout", "Map the terrain and printed numbers to the grid."],
  matches: ["SIFT matches", "Match features in the Setup photo and the current frame."],
  alignment: ["Homography", "Check the projection from the matched points against the board perimeter."],
  foreground: ["Foreground + occlusion", "Compare the aligned board with Setup and mark covered areas."],
  palette: ["Opening palette", "Measure player colors from visible settlement and road pairs."],
  masks: ["Piece masks", "Isolate pixels for each player color."],
  detector: ["Detector", "Locate objects in the selected regions using the configured checkpoint."],
  detections: ["Detections", "Assign pieces to locations on the projected grid."],
  tracking: ["Tracked board", "Combine current readings with previous observations at the same locations."],
};

function stageKeys(item) {
  const phase = item?.summary.phase ?? "gameplay";
  const pipeline = item?.summary.pipeline;
  const options = item?.provenance?.options ?? {};
  const display = item?.display;
  const detector = options.weights || display?.detector ? ["detector"] : [];
  if (["start", "before-start", "gameplay"].includes(phase)) {
    const opening = phase !== "gameplay";
    return ["inputs", "matches", "alignment", "foreground", ...(opening ? ["palette"] : []),
      "masks", ...detector, "detections", ...(opening ? [] : ["tracking"])];
  }
  const keys = ["inputs"];
  const snapshot = pipeline?.reader === "snapshot.read_snapshot";
  if (!snapshot || options.locate_board || options.locate_tray || display?.locator_mask) keys.push("regions");
  if (options.relative_colors || pipeline?.stages?.includes("group_tile_colors") || display?.top_down) {
    keys.push("rectification", "groups");
  }
  const pieces = snapshot ? options.read_pieces : options.preset === "read";
  if (phase === "setup" || pieces || options.read_hexes || options.preset === "layout" || display?.hex_layout) {
    keys.push("layout");
  }
  keys.push(...detector);
  if (display?.masks && Object.keys(display.masks).length) keys.push("masks");
  if (pieces || display?.board) keys.push("detections");
  return keys;
}
const matchColors = {inlier: "#64e3a4", outlier: "#ff8479", selected: "#ffdc87", regional_limit: "#a7b3c6"};
const matchLabels = {inlier: "Inliers", outlier: "Outliers", selected: "Selected before fit", regional_limit: "Over regional limit"};

function image(url, description) {
  const img = node("img");
  img.src = url;
  img.alt = description;
  return img;
}

function figure(content, description) {
  const result = node("figure", undefined, "trace-figure");
  result.append(content, node("figcaption", description));
  return result;
}

function matchRenderer(canvas, display, url, enabled) {
  const setup = image(display.registration_setup, "Board Setup reference");
  const current = image(url, "Current frame");
  const draw = () => {
    if (!setup.naturalWidth || !current.naturalWidth) return;
    const leftScale = Math.min(520 / setup.naturalWidth, 400 / setup.naturalHeight);
    const rightScale = Math.min(520 / current.naturalWidth, 400 / current.naturalHeight);
    const split = Math.round(setup.naturalWidth * leftScale) + 12;
    canvas.width = split + Math.round(current.naturalWidth * rightScale);
    canvas.height = Math.ceil(Math.max(setup.naturalHeight * leftScale, current.naturalHeight * rightScale));
    const ctx = canvas.getContext("2d");
    ctx.drawImage(setup, 0, 0, split - 12, setup.naturalHeight * leftScale);
    ctx.drawImage(current, split, 0, current.naturalWidth * rightScale, current.naturalHeight * rightScale);
    ctx.globalAlpha = .65;
    for (const [status, color] of Object.entries(matchColors)) {
      if (!enabled.has(status)) continue;
      ctx.strokeStyle = color;
      ctx.beginPath();
      for (const [[x, y], [u, v], match] of display.registration_trace.matches) {
        if (status !== match) continue;
        ctx.moveTo(x * leftScale, y * leftScale);
        ctx.lineTo(split + u * rightScale, v * rightScale);
      }
      ctx.stroke();
    }
  };
  return {draw, ready: Promise.all([setup.decode(), current.decode()])};
}

function drawMatches(container, display, url) {
  const trace = display.registration_trace;
  const canvas = node("canvas");
  canvas.setAttribute("aria-label", "Board Setup and current frame connected by SIFT match lines");
  const filters = node("div", undefined, "trace-legend");
  const enabled = new Set(["inlier", "outlier", "selected"]);
  const {draw, ready} = matchRenderer(canvas, display, url, enabled);
  for (const [status, name] of Object.entries(matchLabels)) {
    const label = node("label", undefined, "inline-check");
    const check = node("input");
    check.type = "checkbox";
    check.checked = enabled.has(status);
    check.style.accentColor = matchColors[status];
    const count = trace.matches.filter(match => match[2] === status).length;
    check.disabled = count === 0;
    check.addEventListener("change", () => {
      if (check.checked) enabled.add(status);
      else enabled.delete(status);
      draw();
    });
    label.append(check, document.createTextNode(`${name} (${count})`));
    filters.append(label);
  }
  container.append(node("p", `${trace.setup_features} reference features · ${trace.frame_features ?? "—"} frame features · ${trace.matches.length} reciprocal matches`),
    filters, figure(canvas, "Board Setup on the left, current frame on the right"));
  ready.then(draw).catch(() => {
    canvas.replaceWith(node("p", "The matching images could not be loaded."));
  });
}

function photoCanvas(url, options) {
  const canvas = node("canvas");
  const current = image(url, "Current frame");
  current.decode().then(() => drawPhoto(canvas, current, options))
    .catch(() => canvas.replaceWith(node("p", "The board image could not be loaded.")));
  return canvas;
}

function boardCanvas(display, url, pieces, annotation = null) {
  return photoCanvas(url, {
    bounds: annotation?.crop ?? display.zones.board, grid: annotation ? null : display.alignment,
    state: pieces ? display.board : undefined, locationIds: pieces,
    annotations: annotation?.boxes.map(box => ({label: `${box.class ?? "Box"} · ${box.id}`,
      bounds: box.xyxy.map((value, i) => value + annotation.crop[i % 2])})),
  });
}

function mapCanvas(display, pieces) {
  const canvas = node("canvas");
  drawMap(canvas, pieces ? display.last_accepted_board : display.hex_layout, display.map, {pieces});
  return canvas;
}

function layoutCanvas(display, url) {
  const state = display.hex_layout;
  return photoCanvas(url, {bounds: display.zones.board, state,
    grid: state.edges ? {edges: state.edges, vertices: state.intersections} : undefined});
}

function colorsFor(display, key) {
  if (key === "groups") return (display.hex_layout?.color_groups ?? []).map(group => {
    const members = display.hex_layout.tiles.filter(tile => tile.color_group === group.id);
    return {rgb: group.rgb, label: `${group.id} · ${group.terrain ?? "unknown"} (${group.count}) · ${members.map(tile => tile.id).join(", ")}`};
  });
  return Object.entries(display.board?.player_palette?.colors ?? {})
    .filter(([, color]) => Array.isArray(color?.rgb))
    .map(([name, {rgb, radius}]) => ({rgb, label: [name, "RGB " + rgb.join(", "),
      radius != null && "radius " + radius].filter(Boolean).join(" · ")}));
}

function swatches(colors) {
  const list = node("div", undefined, "color-groups");
  for (const {rgb, label} of colors) {
    const entry = node("div");
    const swatch = node("span");
    swatch.style.backgroundColor = `rgb(${rgb.join(",")})`;
    swatch.title = "Median RGB " + rgb.join(", ");
    entry.append(swatch, label);
    list.append(entry);
  }
  return list;
}

function detectorBoxes(display) {
  return Object.values(display.detector.zones).flatMap(zone => zone.detections ?? []);
}

export function traceStage(panel, item, stage) {
  const {display, image_url: url} = item;
  const trace = display.registration_trace;
  const registration = display.board?.registration;
  const layout = display.hex_layout;
  const tracked = display.last_accepted_board;
  panel.replaceChildren();
  panel.append(node("p", steps[stage][1], "trace-description"));
  if (stage === "inputs") {
    const images = node("div", undefined, "trace-images");
    if (display.registration_setup) images.append(figure(image(display.registration_setup, "Board Setup reference"), "Board Setup"));
    images.append(figure(image(url, "Run input"), "Current frame"));
    panel.append(images);
  } else if (stage === "regions") {
    const images = node("div", undefined, "trace-images");
    const {board, tray} = display.zones;
    const names = [board && "Board", tray && "Dice tray"].filter(Boolean);
    images.append(figure(photoCanvas(url, {zones: display.zones}), names.join(" · ") || "No regions located"));
    if (display.locator_mask) images.append(figure(image(display.locator_mask, "Board mask"), "Board locator mask"));
    if (display.tray_locator_mask) images.append(figure(image(display.tray_locator_mask, "Tray mask"), "Tray locator mask"));
    panel.append(images);
  } else if (stage === "layout" && layout?.tiles?.length) {
    const images = node("div", undefined, "trace-images");
    const count = layout.tiles.filter(tile => tile.terrain != null).length;
    images.append(figure(layoutCanvas(display, url), "Grid projected onto the input image"));
    if (display.map) images.append(figure(mapCanvas(display, false), `${count} of ${layout.tiles.length} terrain tiles recognized`));
    panel.append(images);
    if (layout.tiles.some(tile => tile.number_status === "templates_required")) {
      panel.append(node("p", "Number matching requires local token templates.", "muted"));
    }
  } else if (stage === "groups" && layout?.color_groups) {
    const colors = colorsFor(display, stage);
    panel.append(node("p", colors.length ? "Median tile colors and group members from the top-down image" :
      "Too few readable tiles to compare colors across the board."), swatches(colors));
  } else if (stage === "palette" && (display.board?.opening_evidence || display.board?.player_palette)) {
    const evidence = display.board.opening_evidence;
    const colors = colorsFor(display, stage);
    if (evidence) panel.append(node("p", `${evidence.buildings} settlement candidates · ${evidence.roads} road candidates`));
    if (colors.length) panel.append(swatches(colors));
    else panel.append(node("p", item.issue || "Waiting for distinct player colors from matching settlement and road pairs.", "muted"));
  } else if (stage === "tracking" && tracked?.tiles && display.map) {
    const observation = tracked.observed_at;
    const when = observation?.source_seconds != null ? `Frame ${observation.index} · ${observation.source_seconds.toFixed(3)} s estimated`
      : observation?.sequence != null ? `Inspection ${observation.sequence + 1} · Capture time unknown` : "Capture time unknown";
    const images = node("div", undefined, "trace-images");
    images.append(figure(mapCanvas(display, true), `Last accepted board · ${when}`));
    panel.append(node("p", registration?.reason ? "Alignment rejected. Showing the previous board." :
      "The map retains the last supported reading for each piece."), images);
  } else if (stage === "detector" && display.detector?.zones) {
    const detections = detectorBoxes(display);
    panel.append(figure(photoCanvas(url, {detections}), `${detections.length} detector boxes in the current frame`));
  } else if (stage === "matches" && trace) {
    drawMatches(panel, display, url);
    if (registration?.reason) panel.append(node("p", registration.reason.replaceAll("_", " "), "muted"));
  } else if ((stage === "rectification" || stage === "alignment") && display.top_down) {
    const images = node("div", undefined, "trace-images");
    images.append(figure(image(display.top_down, "Rectified board"), "Top-down image used to sample tile colors"));
    panel.append(images);
  } else if (stage === "alignment" && registration) {
    const stats = [
      registration.residual_px != null && `${registration.residual_px.toFixed(2)} px reprojection error`,
      registration.perimeter_comparable != null && `${registration.perimeter_agreeing}/${registration.perimeter_comparable} perimeter samples`,
      registration.perimeter_corners != null && `${registration.agreeing_corners}/${registration.perimeter_corners} corners`,
    ].filter(Boolean);
    const status = registration.reason?.replaceAll("_", " ") ?? "Accepted";
    panel.append(node("p", [status, ...stats].join(" · ")));
    if (display.registration_warp) {
      const layers = node("div", undefined, "trace-layers");
      const warped = image(display.registration_warp, "Board Setup warped into the current frame");
      layers.append(image(display.registration_current, "Current board crop"), warped);
      const slider = node("input");
      slider.type = "range";
      slider.min = "0";
      slider.max = "100";
      slider.value = "50";
      warped.style.opacity = ".5";
      slider.addEventListener("input", () => warped.style.opacity = Number(slider.value) / 100);
      const label = node("label", "Board Setup opacity");
      label.append(slider);
      const images = node("div", undefined, "trace-images");
      images.append(figure(layers, "Aligned Board Setup over the current frame"),
        figure(boardCanvas(display, url, false), "Projected grid"));
      panel.append(label, images);
    }
  } else if (stage === "foreground" && display.foreground) {
    const images = node("div", undefined, "trace-images");
    images.append(figure(image(display.foreground, "Foreground mask"), "Foreground"),
      figure(image(display.occlusion, "Occlusion mask"), "Occlusion"));
    panel.append(images);
  } else if (stage === "masks" && Object.keys(display.masks ?? {}).length) {
    const images = node("div", undefined, "trace-images");
    for (const [color, src] of Object.entries(display.masks)) images.append(figure(image(src, `${color} mask`), color));
    panel.append(images);
  } else if (stage === "detections" && display.board?.tiles?.length && !registration?.reason) {
    const {roads = [], buildings = []} = display.board;
    const images = node("div", undefined, "trace-images");
    images.append(figure(boardCanvas(display, url, true), `${roads.length} roads · ${buildings.length} buildings`));
    if (display.annotation_target) {
      images.append(figure(boardCanvas(display, url, false, display.annotation_target),
        `${display.annotation_target.boxes.length} original proposals in dataset image coordinates`));
    }
    panel.append(images);
  } else {
    const reason = registration?.reason ? "Skipped after alignment was rejected. " + registration.reason.replaceAll("_", " ") :
      stage === "masks" && display.board?.opening_evidence ? "Skipped because the opening colors could not be confirmed." :
      layout?.status === "alignment_failed" ? "The board grid could not be aligned." :
      layout?.status === "board_not_found" ? "Board not found." :
      item.issue || "No evidence for this stage in the saved result.";
    panel.append(node("p", reason, "muted"));
  }
}

function thumbnail(item, key) {
  const {display, image_url: url} = item;
  const registration = display.board?.registration;
  if (key === "regions") return photoCanvas(url, {zones: display.zones});
  if (key === "layout" && display.hex_layout?.tiles?.length) return layoutCanvas(display, url);
  if (key === "tracking" && display.last_accepted_board?.tiles && display.map) return mapCanvas(display, true);
  if (key === "detector" && display.detector?.zones) return photoCanvas(url, {detections: detectorBoxes(display)});
  if (key === "groups" || key === "palette") {
    const colors = colorsFor(display, key);
    if (colors.length) {
      const canvas = node("canvas");
      const ctx = canvas.getContext("2d");
      const width = canvas.width / colors.length;
      colors.forEach(({rgb}, i) => {
        ctx.fillStyle = `rgb(${rgb.join(",")})`;
        ctx.fillRect(i * width, 0, width, canvas.height);
      });
      return canvas;
    }
  }
  if (key === "matches" && display.registration_trace) {
    const canvas = node("canvas");
    const {draw, ready} = matchRenderer(canvas, display, url, new Set(["inlier", "outlier", "selected"]));
    ready.then(draw).catch(() => {});
    return canvas;
  }
  const sources = {inputs: url, rectification: display.top_down, alignment: display.top_down ?? display.registration_warp, foreground: display.foreground,
    masks: Object.values(display.masks ?? {})[0]};
  if (sources[key]) return image(sources[key], "");
  if (key === "detections" && display.board?.tiles?.length && !registration?.reason) {
    return boardCanvas(display, url, true);
  }
  const unavailable = registration?.reason;
  return node("span", unavailable ? (key === "alignment" ? "Rejected" : "Skipped") : "No preview", "muted");
}

export function traceControls(render, initial = "inputs", item = null) {
  const row = node("div", undefined, "trace-blocks");
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", "Recognition pipeline steps");
  for (const key of stageKeys(item)) {
    const [title] = steps[key];
    const button = node("button", title);
    button.type = "button";
    if (item) {
      const preview = node("span", undefined, "trace-thumbnail");
      preview.setAttribute("aria-hidden", "true");
      preview.append(thumbnail(item, key));
      button.prepend(preview);
      button.setAttribute("aria-label", title);
    }
    button.dataset.step = key;
    button.setAttribute("aria-pressed", String(key === initial));
    button.addEventListener("click", () => {
      for (const control of row.children) control.setAttribute("aria-pressed", String(control === button));
      render(key);
    });
    row.append(button);
  }
  return row;
}

export function renderTrace(container, item) {
  const panel = node("div", undefined, "trace-panel");
  const render = stage => traceStage(panel, item, stage);
  container.replaceChildren(traceControls(render, "inputs", item), panel);
  container.hidden = false;
  render("inputs");
}
