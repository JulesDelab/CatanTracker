"""Render a self-contained HTML view of a frame inspection."""

from base64 import b64encode
from html import escape
import json

from .artifacts import atomic_write


def write_overlay(path, image, image_bytes, report):
    mime = "image/png" if image.suffix.lower() == ".png" else "image/jpeg"
    data_url = f"data:{mime};base64,{b64encode(image_bytes).decode('ascii')}"
    overlay = {key: report[key] for key in ("zones", "frame_size", "status")}
    if "tray_location_status" in report:
        overlay["tray_location_status"] = report["tray_location_status"]
    overlay["board_snapshot"] = report.get("board_snapshot")
    overlay["board_layout"] = report.get("board_layout")
    payload = json.dumps(overlay).replace("<", "\\u003c")
    page = f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Catan frame inspection</title>
<style>
  body {{ margin: 24px auto; padding: 0 16px; max-width: 1280px;
          background: #151a21; color: #f5f6fa; font: 16px system-ui; }}
  h1 {{ margin-bottom: 0; font-size: 24px; }}
  canvas {{ display: block; max-width: 100%; height: auto; }}
  button {{ margin-bottom: 12px; padding: 6px 12px; font: inherit; cursor: pointer; }}
  table {{ border-collapse: collapse; width: min(100%, 580px); }}
  th, td {{ padding: 4px 10px; text-align: left; border-bottom: 1px solid #48515f; }}
</style>
<h1>Catan frame inspection</h1>
<p>{escape(image.name)}</p>
<p id="status" role="status">Reading frame…</p>
<button id="board-view" type="button" hidden>Show full frame</button>
<canvas aria-label="Frame with the inspection areas outlined"></canvas>
<section id="snapshot" hidden>
  <h2 id="snapshot-title">Board snapshot</h2>
  <p id="snapshot-summary"></p>
  <p id="placements"></p>
  <table>
    <thead><tr><th scope="col">Tile</th><th scope="col">Resource</th><th scope="col" id="tile-value">Number</th></tr></thead>
    <tbody></tbody>
  </table>
</section>
<script>
const report = {payload};
const frame = new Image();
const canvas = document.querySelector('canvas');
const status = document.querySelector('#status');
const pen = canvas.getContext('2d');
const snapshot = report.board_snapshot;
const layout = report.board_layout;
const resource = terrain => ({{fields: "wheat", forest: "wood", pasture: "sheep", hills: "brick", mountains: "ore", desert: ""}})[terrain];
const playerColors = {{blue: '#9dc2ff', red: '#ff826f', orange: '#ffc176', white: '#f8f2de'}};

function box([x, y, right, bottom], label, color, boundary) {{
  pen.strokeStyle = color;
  pen.lineWidth = boundary ? 3 : 1.5;
  pen.strokeRect(x, y, right - x, bottom - y);
  pen.font = boundary ? 'bold 15px system-ui' : '12px system-ui';
  const labelWidth = pen.measureText(label).width + 8;
  const labelX = Math.min(x, Math.max(0, canvas.width - labelWidth));
  const labelY = Math.max(0, y - 19);
  pen.fillStyle = '#111820';
  pen.fillRect(labelX, labelY, labelWidth, 19);
  pen.fillStyle = color;
  pen.fillText(label, labelX + 4, labelY + 14);
}}

function pointLabel(x, y, label, color) {{
  pen.font = 'bold 10px system-ui';
  pen.lineWidth = 3;
  pen.strokeStyle = '#111820';
  pen.strokeText(label, x, y);
  pen.fillStyle = color;
  pen.fillText(label, x, y);
}}

function drawSnapshot(showTiles) {{
  for (const tile of showTiles ? snapshot.tiles : []) {{
    const [x, y] = tile.frame_xy;
    const token = tile.number ?? (tile.number_status === 'unknown' ? '?' : '');
    pointLabel(x - 12, y - 9, `${{tile.id}} ${{token}}`, '#fff');
  }}
  for (const road of snapshot.roads) {{
    const [[x1, y1], [x2, y2]] = road.frame_endpoints;
    const color = playerColors[road.color];
    pen.strokeStyle = color;
    pen.lineWidth = 3;
    pen.beginPath();
    pen.moveTo(x1 + (x2 - x1) * 0.28, y1 + (y2 - y1) * 0.28);
    pen.lineTo(x2 - (x2 - x1) * 0.28, y2 - (y2 - y1) * 0.28);
    pen.stroke();
    pointLabel(road.frame_xy[0] + 3, road.frame_xy[1] - 4, road.edge_id, color);
  }}
  for (const piece of snapshot.buildings) {{
    const [x, y] = piece.frame_xy;
    const color = playerColors[piece.color];
    pen.strokeStyle = color;
    pen.lineWidth = 2;
    const size = piece.type === 'city' ? 10 : 6;
    pen.strokeRect(x - size / 2, y - size / 2, size, size);
    const type = piece.type === 'city' ? 'City' : piece.type === 'settlement' ? 'Settlement' : '';
    pointLabel(x + 4, y + 7, `${{piece.vertex_id}}${{type ? ` ${{type}}` : ''}}`, color);
  }}
  if (snapshot.robber.frame_xy) {{
    const [x, y] = snapshot.robber.frame_xy;
    pen.beginPath();
    pen.arc(x, y, 10, 0, 2 * Math.PI);
    pen.strokeStyle = '#fff';
    pen.lineWidth = 2;
    pen.stroke();
    pointLabel(x + 7, y + 14, 'Robber', '#fff');
  }}
}}

function drawLayout() {{
  for (const tile of layout.tiles) {{
    const polygon = tile.frame_polygon;
    pen.beginPath();
    pen.moveTo(...polygon[0]);
    for (const point of polygon.slice(1)) pen.lineTo(...point);
    pen.closePath();
    const color = tile.terrain ? '#e9f9ff' : '#ffca75';
    pen.strokeStyle = color;
    pen.lineWidth = 1;
    pen.stroke();
    const [x, y] = tile.frame_xy;
    pen.textAlign = 'center';
    pointLabel(x, y - 4, tile.id, color);
    if (tile.terrain !== "desert") pointLabel(x, y + 8, resource(tile.terrain) ?? "?", color);
    pen.textAlign = 'start';
  }}
}}

function renderLayoutSummary() {{
  document.querySelector('#snapshot').hidden = false;
  document.querySelector('#snapshot-title').textContent = 'Automatic hex layout';
  document.querySelector('#tile-value').textContent = 'Tile match';
  const recognized = layout.tiles.filter(tile => tile.terrain).length;
  document.querySelector('#snapshot-summary').textContent = `${{recognized}} of 19 terrain tiles recognized`;
  const rows = document.querySelector('tbody');
  for (const tile of layout.tiles) {{
    const row = rows.insertRow();
    row.insertCell().textContent = tile.id;
    row.insertCell().textContent = resource(tile.terrain) ?? 'Unknown';
    row.insertCell().textContent = tile.supporting_sectors == null ? '—' : `${{tile.supporting_sectors}}/6`;
  }}
}}

function renderSnapshotSummary(showLayout) {{
  document.querySelector('#snapshot').hidden = false;
  const mode = snapshot.status === 'reviewed_snapshot' ? 'Visually reviewed' : 'Unreviewed candidates';
  const tile = snapshot.tiles.find(tile => tile.id === snapshot.robber.tile_id);
  const robber = tile ? `Robber on ${{tile.id}}${{resource(tile.terrain) ? `, ${{resource(tile.terrain)}}` : ''}}${{tile.number ? ` ${{tile.number}}` : ''}}`
    : 'Robber position unknown';
  const totals = ['blue', 'red', 'orange', 'white'].map(color => {{
    const roads = snapshot.roads.filter(piece => piece.color === color).length;
    const buildings = snapshot.buildings.filter(piece => piece.color === color);
    const settlements = buildings.filter(piece => piece.type === 'settlement').length;
    const cities = buildings.filter(piece => piece.type === 'city').length;
    const unknown = buildings.length - settlements - cities;
    const parts = [[roads, 'road', 'roads'], [settlements, 'settlement', 'settlements'],
                   [cities, 'city', 'cities'], [unknown, 'untyped building', 'untyped buildings']];
    const counts = parts.filter(([count]) => count > 0)
                       .map(([count, singular, plural]) => `${{count}} ${{count === 1 ? singular : plural}}`);
    return counts.length ? `${{color}} ${{counts.join(', ')}}` : '';
  }}).filter(Boolean).join(' · ');
  const placementSummary = `${{totals ? `${{totals}}. ` : ''}}Unlisted locations and unreadable building types are unknown.`;
  const placements = document.querySelector('#placements');
  if (showLayout) {{
    document.querySelector('#snapshot-title').textContent = 'Board snapshot';
    placements.textContent = `${{mode}} · ${{robber}}. ${{placementSummary}}`;
    return;
  }}
  document.querySelector('#snapshot-summary').textContent = `${{mode}} · ${{robber}} · ${{snapshot.tiles.length}} tiles`;
  placements.textContent = placementSummary;
  const rows = document.querySelector('tbody');
  for (const tile of snapshot.tiles) {{
    const row = rows.insertRow();
    row.insertCell().textContent = tile.id;
    row.insertCell().textContent = resource(tile.terrain) ?? "Unknown";
    row.insertCell().textContent = tile.number ?? (tile.number_status === 'unknown' ? 'Unknown' : '—');
  }}
}}

frame.onload = () => {{
  const width = canvas.width = frame.naturalWidth;
  const height = canvas.height = frame.naturalHeight;
  pen.drawImage(frame, 0, 0);
  if (report.frame_size && (width !== report.frame_size[0] || height !== report.frame_size[1])) {{
    status.textContent = 'Image orientation differs from the detector input. Export as PNG and rerun.';
    return;
  }}
  const zones = Object.entries(report.zones);
  for (const [name, zone] of zones) {{
    const [, , right, bottom] = zone.frame_xyxy;
    if (right > width || bottom > height) {{
      status.textContent = `${{name}} extends outside the ${{width}} × ${{height}} frame.`;
      return;
    }}
  }}
  const labels = {{board: 'Board', tray: 'Dice tray'}};
  for (const [name, zone] of zones) {{
    const color = name === 'board' ? '#78efff' : '#ffca75';
    const label = name === 'board' && report.status === 'board_located' ? 'Board found' : labels[name];
    box(zone.frame_xyxy, label, color, true);
    for (const detection of zone.detections ?? []) {{
      const confidence = Math.round(detection.confidence * 100);
      box(detection.frame_xyxy, `${{detection.class}} ${{confidence}}%`, color, false);
    }}
  }}
  const summaries = {{
    preview_only: 'Crop preview. Detection was skipped.',
    hex_layout_read: 'Board grid aligned from the image.',
    hex_alignment_failed: 'The 19-hex board outline could not be aligned.',
    board_located: `Board found by color and shape · Bounds [${{report.zones.board?.frame_xyxy.join(', ')}}]`,
    board_not_found: 'No board found by the color and shape locator.'
  }};
  const summary = summaries[report.status] ??
      ['Unreviewed detections', ...zones.map(([name, zone]) => `${{labels[name]}} ${{zone.detections.length}}`)].join(' · ');
  const traySummary = {{located: 'Red dice tray found', not_found: 'Red dice tray not found'}};
  status.textContent = [`${{width}} × ${{height}}`, summary, traySummary[report.tray_location_status]]
      .filter(Boolean).join(' · ');
  const showLayout = Boolean(layout?.tiles.length);
  const showSnapshot = Boolean(snapshot?.tiles?.length);
  if (showLayout || showSnapshot) {{
    if (showLayout) renderLayoutSummary();
    if (showSnapshot) renderSnapshotSummary(showLayout);
    const toggle = document.querySelector('#board-view');
    const [left, top, right, bottom] = report.zones.board.frame_xyxy;
    let detail = true;
    function renderView() {{
      const scale = detail ? 2.5 : 1;
      canvas.width = detail ? Math.round((right - left) * scale) : width;
      canvas.height = detail ? Math.round((bottom - top) * scale) : height;
      pen.setTransform(scale, 0, 0, scale, detail ? -left * scale : 0, detail ? -top * scale : 0);
      pen.drawImage(frame, 0, 0);
      if (!detail) {{
        box(report.zones.board.frame_xyxy, 'Board found', '#78efff', true);
        if (report.zones.tray) box(report.zones.tray.frame_xyxy, 'Dice tray', '#ffca75', true);
      }}
      if (showLayout) drawLayout();
      if (showSnapshot) drawSnapshot(!showLayout);
      toggle.textContent = detail ? 'Show full frame' : 'Show board detail';
    }}
    toggle.hidden = false;
    toggle.onclick = () => {{ detail = !detail; renderView(); }};
    renderView();
  }} else if (snapshot?.status === 'unmatched_calibration') {{
    status.textContent += ' · Board layout could not be matched to the calibration.';
  }} else if (layout?.status === 'alignment_failed' && report.status !== 'hex_alignment_failed') {{
    status.textContent += ' · The 19-hex board outline could not be aligned.';
  }}
}};
frame.onerror = () => {{ status.textContent = 'Could not open the image.'; }};
frame.src = "{data_url}";
</script>
</html>
"""
    atomic_write(path, page.encode("utf-8"))
