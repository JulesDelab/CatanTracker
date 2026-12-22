import {node} from "./client.js";
import {drawPhoto} from "./canvas.js";

const stages = [
  ["inputs", "Inputs"], ["matches", "SIFT matches"], ["alignment", "Homography"],
  ["foreground", "Foreground + occlusion"], ["masks", "Piece masks"], ["detections", "Detections"],
];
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

function boardCanvas(display, url, pieces, annotation = null) {
  const canvas = node("canvas");
  const current = image(url, "Current frame");
  current.decode().then(() => drawPhoto(canvas, current, {
    bounds: annotation?.crop ?? display.zones.board, grid: annotation ? null : display.alignment,
    state: pieces ? display.board : undefined, locationIds: pieces,
    annotations: annotation?.boxes.map(box => ({label: `${box.class} · ${box.id}`,
      bounds: box.xyxy.map((value, i) => value + annotation.crop[i % 2])})),
  })).catch(() => canvas.replaceWith(node("p", "The board image could not be loaded.")));
  return canvas;
}

export function traceStage(panel, item, stage) {
  const {display, image_url: url} = item;
  const trace = display.registration_trace;
  const registration = display.board?.registration;
  panel.replaceChildren();
  if (stage === "inputs") {
    const images = node("div", undefined, "trace-images");
    if (display.registration_setup) images.append(figure(image(display.registration_setup, "Board Setup reference"), "Board Setup"));
    images.append(figure(image(url, "Run input"), "Current frame"));
    panel.append(images);
  } else if (stage === "matches" && trace) {
    drawMatches(panel, display, url);
    if (registration?.reason) panel.append(node("p", registration.reason.replaceAll("_", " "), "muted"));
  } else if (stage === "alignment" && display.top_down) {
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
  } else if (stage === "detections" && display.board && !registration?.reason) {
    const {roads = [], buildings = []} = display.board;
    const images = node("div", undefined, "trace-images");
    images.append(figure(boardCanvas(display, url, true), `${roads.length} roads · ${buildings.length} buildings`));
    if (display.annotation_target) {
      images.append(figure(boardCanvas(display, url, false, display.annotation_target),
        `${display.annotation_target.boxes.length} original proposals in catalog image coordinates`));
    }
    panel.append(images);
  } else {
    panel.append(node("p", registration?.reason ? "Skipped after alignment was rejected." : "No evidence for this stage in the saved result.", "muted"));
  }
}

function thumbnail(item, key) {
  const {display, image_url: url} = item;
  const registration = display.board?.registration;
  if (key === "matches" && display.registration_trace) {
    const canvas = node("canvas");
    const {draw, ready} = matchRenderer(canvas, display, url, new Set(["inlier", "outlier", "selected"]));
    ready.then(draw).catch(() => {});
    return canvas;
  }
  const sources = {inputs: url, alignment: display.top_down ?? display.registration_warp, foreground: display.foreground,
    masks: Object.values(display.masks ?? {})[0]};
  if (sources[key]) return image(sources[key], "");
  if (key === "detections" && display.board?.tiles && !registration?.reason) {
    return boardCanvas(display, url, true);
  }
  const unavailable = registration?.reason;
  return node("span", unavailable ? (key === "alignment" ? "Rejected" : "Skipped") : "No preview", "muted");
}

export function traceControls(render, initial = "inputs", item = null) {
  const row = node("div", undefined, "trace-blocks");
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", "Recognition pipeline steps");
  for (const [key, title] of stages) {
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
