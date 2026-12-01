const colors = {blue: "#7eafff", red: "#ff7f76", orange: "#ffb355", purple: "#c8a4ff", white: "#f4ead5"};
const terrain = {
  fields: "#b79942", forest: "#3d704b", pasture: "#7b9758",
  hills: "#a35c42", mountains: "#6c7783", desert: "#bba27e",
};
const terrainEmoji = {fields: "🌾", forest: "🌲", pasture: "🐑", hills: "🧱", mountains: "🏔️", desert: "🏜️"};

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

function road(ctx, endpoints, color, width) {
  const [first, last] = endpoints;
  const shift = (start, end, amount) => start.map((value, i) => value + (end[i] - value) * amount);
  const a = shift(first, last, .22);
  const b = shift(last, first, .22);
  line(ctx, a, b, "#1a1a1b", width + 4);
  line(ctx, a, b, colors[color] ?? "#fff", width);
}

function building(ctx, [x, y], type, color, size) {
  const width = type === "city" ? size * 1.35 : size;
  ctx.fillStyle = colors[color] ?? "#fff";
  ctx.strokeStyle = "#171b20";
  ctx.lineWidth = Math.max(1, size * .18);
  if (!type) {
    circle(ctx, [x, y], size * .45, ctx.fillStyle, ctx.strokeStyle);
    return;
  }
  ctx.beginPath();
  ctx.moveTo(x - width / 2, y + size * .4);
  ctx.lineTo(x - width / 2, y - size * .04);
  ctx.lineTo(x, y - size * .62);
  ctx.lineTo(x + width / 2, y - size * .04);
  ctx.lineTo(x + width / 2, y + size * .4);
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

export function drawPhoto(canvas, image, {bounds, zones, grid, state, detections} = {}) {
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
    for (const {frame_endpoints: [first, last]} of Object.values(grid.edges)) {
      line(ctx, first, last, "#a9edffb8", Math.max(1, size * .12));
    }
    for (const point of Object.values(grid.vertices)) circle(ctx, point, size * .19, "#e4faff");
  }
  if (state?.tiles) {
    for (const tile of state.tiles) {
      const [x, y] = tile.frame_xy;
      if (tile.terrain_status) {
        ctx.textAlign = "center";
        label(ctx, [tile.id, tile.number].filter(value => value != null).join(" "), [x, y - size * .5], size);
        label(ctx, tile.terrain ?? "?", [x, y + size * .6], size);
        ctx.textAlign = "start";
      } else {
        const token = tile.number ?? (tile.number_status === "unknown" ? "?" : "");
        label(ctx, [tile.id, token].filter(Boolean).join(" "), [x - size, y - size * .6], size);
      }
    }
    if (!grid) {
      for (const piece of state.roads) road(ctx, piece.frame_endpoints, piece.color, size * .38);
      for (const piece of state.buildings) building(ctx, piece.frame_xy, piece.type, piece.color, size);
      if (state.robber.frame_xy) robber(ctx, state.robber.frame_xy, size * .80);
    }
  }
  for (const {class: name, confidence, frame_xyxy} of detections ?? []) {
    box(ctx, frame_xyxy, `${name} ${Math.round(confidence * 100)}%`, "#ffc372", size);
  }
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
    } else {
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
  for (const piece of state.roads) road(ctx, map.edges[piece.edge_id].map(project), piece.color, 7);
  for (const piece of state.buildings) building(ctx, project(map.vertices[piece.vertex_id]), piece.type, piece.color, 16);
  if (state.robber.tile_id) {
    const [x, y] = project(map.centers[state.robber.tile_id]);
    robber(ctx, [x + 25, y + 14], 11);
  }
}
