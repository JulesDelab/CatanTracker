const colors = {blue: "#7eafff", red: "#ff7f76", orange: "#ffb355", purple: "#c8a4ff", white: "#f4ead5"};
const terrain = {
  fields: "#b79942", forest: "#3d704b", pasture: "#7b9758",
  hills: "#a35c42", mountains: "#6c7783", desert: "#bba27e",
};
const terrainEmoji = {fields: "🌾", forest: "🌲", pasture: "🐑", hills: "🧱", mountains: "⛏️"};
const resources = {fields: "wheat", forest: "wood", pasture: "sheep", hills: "brick", mountains: "ore", desert: ""};
export const resourceName = (terrain, unknown = "Unknown") => resources[terrain] ?? unknown;

function line(ctx, first, last, stroke, width) {
  ctx.beginPath();
  ctx.moveTo(...first);
  ctx.lineTo(...last);
  ctx.strokeStyle = stroke;
  ctx.lineWidth = width;
  ctx.stroke();
}

function circle(ctx, [x, y], radius, fill, stroke) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.stroke();
  }
}

function label(ctx, text, [x, y], size, color = "#fff") {
  ctx.font = `650 ${size}px system-ui`;
  ctx.lineWidth = size * .19;
  ctx.strokeStyle = "#141920";
  ctx.fillStyle = color;
  ctx.strokeText(text, x, y);
  ctx.fillText(text, x, y);
}

const pieceStroke = "#171b20";

function pieceBorder(size) {
  return Math.max(1, Math.min(2, size * .14));
}

function road(ctx, endpoints, color, width, pieceSize) {
  const [first, last] = endpoints;
  const shift = (start, end, amount) => start.map((value, i) => value + (end[i] - value) * amount);
  const a = shift(first, last, .26);
  const b = shift(last, first, .26);
  const innerWidth = width * .85;
  line(ctx, a, b, pieceStroke, innerWidth + 2 * pieceBorder(pieceSize));
  line(ctx, a, b, colors[color] ?? "#fff", innerWidth);
}

function cityPath(ctx, x, y, size) {
  const half = size / 2;
  const side = size * .6;
  ctx.moveTo(x - size, y + 2 * side);
  ctx.lineTo(x - size, y);
  ctx.lineTo(x, y);
  ctx.lineTo(x, y - side);
  ctx.lineTo(x + half, y - 2 * side);
  ctx.lineTo(x + size, y - side);
  ctx.lineTo(x + size, y + 2 * side);
}

function settlementPath(ctx, x, y, size) {
  const half = size / 2;
  const side = size * .6;
  ctx.moveTo(x - half, y + side); // Bottom left
  ctx.lineTo(x - half, y);        // Middle left
  ctx.lineTo(x, y - side);       // Top middle
  ctx.lineTo(x + half, y);        // Middle right
  ctx.lineTo(x + half, y + side); // Bottom right
}

function building(ctx, [x, y], type, color, size) {
  ctx.fillStyle = colors[color] ?? "#fff";
  ctx.strokeStyle = pieceStroke;
  ctx.lineWidth = pieceBorder(size);
  if (!type) {
    circle(ctx, [x, y], size * .45, ctx.fillStyle, ctx.strokeStyle);
    return;
  }
  ctx.beginPath();
  if (type === "city") {
    cityPath(ctx, x, y, size * 0.65);
  } else {
    settlementPath(ctx, x, y, size);
  }
  ctx.closePath();
  ctx.fill();
  ctx.stroke();
}

function robber(ctx, [x, y], size) {
  ctx.lineWidth = Math.max(1, size * .17);
  circle(ctx, [x, y], size, "#272d37", "#ffecd2");
  circle(ctx, [x, y - size * .20], size * .24, "#ffecd2");
  ctx.fillStyle = "#ffecd2";
  ctx.fillRect(x - size * .22, y + size * .08, size * .44, size * .37);
}

function box(ctx, bounds, text, color, size) {
  const [left, top, right, bottom] = bounds;
  ctx.strokeStyle = color;
  ctx.lineWidth = Math.max(1, size * .13);
  ctx.strokeRect(left, top, right - left, bottom - top);
  label(ctx, text, [left + 2, Math.max(top + size + 3, 0)], size, color);
}

export function drawPhoto(canvas, image, {bounds, zones, grid, state, detections, annotations, locationIds = false} = {}) {
  const [left, top, right, bottom] = bounds ?? [0, 0, image.naturalWidth, image.naturalHeight];
  const width = right - left;
  const height = bottom - top;
  const scale = Math.min(2, 1100 / Math.max(width, height));
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const ctx = canvas.getContext("2d");
  ctx.setTransform(canvas.width / width, 0, 0, canvas.height / height, -left * canvas.width / width, -top * canvas.height / height);
  ctx.drawImage(image, 0, 0);
  ctx.lineJoin = "round";
  ctx.lineCap = "round";

  const size = Math.max(7, width / 60);
  for (const [name, coords] of Object.entries(zones ?? {})) {
    box(ctx, coords, name === "tray" ? "Dice tray" : "Board region", name === "tray" ? "#f5c77c" : "#8ed8e8", size);
  }
  if (grid) {
    ctx.textAlign = "center";
    for (const [id, {frame_endpoints: [first, last], frame_xy: center}] of Object.entries(grid.edges)) {
      const stroke = state?.visibility?.[id] === "occluded" ? "#ffd88c" : "#a9edffb8";
      line(ctx, first, last, stroke, Math.max(1, size * .12));
      if (locationIds) label(ctx, id, center, size * .65, "#fff1c9");
    }
    for (const [id, point] of Object.entries(grid.vertices)) {
      circle(ctx, point, size * .19, "#e4faff");
      if (locationIds) label(ctx, id, [point[0], point[1] - size * .3], size * .65, "#d8f6ff");
    }
    ctx.textAlign = "start";
  }
  if (state?.tiles) {
    for (const tile of state.tiles) {
      const [x, y] = tile.frame_xy;
      if (tile.terrain_status) {
        ctx.textAlign = "center";
        label(ctx, [tile.id, tile.number].filter(value => value != null).join(" "), [x, y - size * .5], size);
        const resource = resourceName(tile.terrain, "?");
        if (resource) label(ctx, resource, [x, y + size * .6], size);
        ctx.textAlign = "start";
      } else {
        const token = tile.number ?? (tile.number_status === "unknown" ? "?" : "");
        label(ctx, [tile.id, token].filter(Boolean).join(" "), [x - size, y - size * .6], size);
      }
    }
    if (state.roads) {
      for (const piece of state.roads) road(ctx, piece.frame_endpoints, piece.color, size * .38, size);
      for (const piece of state.buildings) building(ctx, piece.frame_xy, piece.type, piece.color, size);
      if (state.robber?.frame_xy) robber(ctx, state.robber.frame_xy, size * .80);
    }
  }
  for (const {class: name, confidence, frame_xyxy} of detections ?? []) {
    box(ctx, frame_xyxy, `${name} ${Math.round(confidence * 100)}%`, "#ffc372", size);
  }
  for (const item of annotations ?? []) {
    const [left, top, right, bottom] = item.bounds;
    const color = item.selected ? "#fff" : item.pending ? "#ffc372" : "#8ed8e8";
    if (item.pending) ctx.setLineDash([size * .4, size * .25]);
    box(ctx, item.bounds, item.label, color, size);
    ctx.setLineDash([]);
    if (item.selected) {
      for (const point of [[left, top], [right, top], [left, bottom], [right, bottom]]) {
        circle(ctx, point, size * .28, color, "#152132");
      }
    }
  }
}

export function drawTopDown(canvas, image, layout, map) {
  const [[sx, , tx], [, sy, ty]] = layout.grid_to_top_down;
  const project = ([x, y]) => [sx * x + tx, sy * y + ty];
  const tiles = layout.tiles.map(tile => ({...tile, frame_xy: project(map.centers[tile.id])}));
  const vertices = Object.fromEntries(Object.entries(map.vertices).map(([id, point]) => [id, project(point)]));
  const edges = Object.fromEntries(Object.entries(map.edges).map(([id, pair]) =>
    [id, {frame_endpoints: pair.map(project)}]));
  drawPhoto(canvas, image, {state: {tiles}, grid: {vertices, edges}});
}

export function drawMap(canvas, state, map, {pieces = true, values = true} = {}) {
  canvas.width = 610;
  canvas.height = 505;
  const ctx = canvas.getContext("2d");
  const project = ([x, y]) => [305 + x * 47, 90 + y * 27];
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  for (const tile of state.tiles) {
    const center = map.centers[tile.id];
    const [x, y] = project(center);
    ctx.beginPath();
    for (const [dx, dy] of map.corners) ctx.lineTo(...project([center[0] + dx, center[1] + dy]));
    ctx.closePath();
    ctx.fillStyle = terrain[tile.terrain] ?? "#636b75";
    ctx.fill();
    ctx.strokeStyle = "#232c37";
    ctx.lineWidth = 4;
    ctx.stroke();

    const showNumber = values && tile.terrain !== "desert" && tile.number_status !== "not_applicable"
      && (tile.terrain || tile.number != null);
    const symbolY = y - (showNumber ? 31 : 4);
    const emoji = terrainEmoji[tile.terrain];
    if (emoji) {
      ctx.font = '22px "Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", system-ui';
      ctx.fillStyle = "#fff";
      ctx.fillText(emoji, x, symbolY);
    } else if (tile.terrain !== "desert") {
      label(ctx, "?", [x, symbolY], 18);
    }
    if (showNumber) {
      circle(ctx, [x, y - 3], 16, tile.number == null ? "#c2baaa" : "#f6e8cc");
      ctx.font = "700 18px system-ui";
      ctx.fillStyle = [6, 8].includes(tile.number) ? "#9c2b27" : "#252622";
      ctx.fillText(tile.number ?? "?", x, y - 3);
    }
    label(ctx, tile.id, [x, y + 24], 11, "#fff6e9");
  }
  if (!pieces) return;
  const pieceSize = 16;
  for (const piece of state.roads) road(ctx, map.edges[piece.edge_id].map(project), piece.color, 7, pieceSize);
  for (const piece of state.buildings) building(ctx, project(map.vertices[piece.vertex_id]), piece.type, piece.color, pieceSize);
  if (state.robber?.tile_id) {
    const [x, y] = project(map.centers[state.robber.tile_id]);
    robber(ctx, [x + 25, y + 14], 11);
  }
}
