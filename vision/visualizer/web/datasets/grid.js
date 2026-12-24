import {byId, fill, node} from "./client.js";

const board = byId("grid-board");
const crop = byId("grid-crop");
const menu = byId("grid-site");
const color = byId("grid-color");
const colorChoice = byId("grid-color-choice");
const names = {intersection: "Intersections", edge: "Edges", tile: "Tiles", number: "Number tokens"};
const titles = {empty: "Empty", settlement: "Settlement", city: "City", road: "Road",
  robber: "Robber", absent: "No robber", unknown: "Unknown", occluded: "Occluded", no_token: "No token",
  out_of_scope: "Out of scope"};
const symbols = {empty: "–", absent: "–", settlement: "S", city: "C", road: "R", robber: "R",
  occluded: "?", unknown: "?", out_of_scope: "?", no_token: "–"};
let data, model, image, labels, suggestions, head, current, base;
let dirty = false;

export function clearGrid() {
  byId("grid-panel").hidden = true;
  dirty = false;
  data = undefined;
}

export function gridChanged() {
  return dirty;
}

export function gridSubmission() {
  return {setup: data.setup, base, labels, reviewer: byId("grid-reviewer").value,
    suggestion_id: data.suggestion_id,
    notes: byId("grid-notes").value};
}

function changed() {
  dirty = true;
  byId("grid-status").textContent = "Unsaved changes";
}

function sites(type) {
  return Object.keys(data.sites).filter(id => data.sites[id].head === type);
}

function chooseHead(type, preferred) {
  head = type;
  const ids = sites(head);
  current = preferred ?? ids.find(key => !labels[key]) ?? ids[0];
  const buttons = [...model.heads[head], ...model.excluded, ""].map(cls => {
    const button = node("button", titles[cls] ?? "Clear label");
    button.type = "button";
    button.dataset.cls = cls;
    button.onclick = () => {
      const previous = labels[current];
      if (cls) {
        labels[current] = {class: cls};
        if (previous?.color && hasColor(cls)) labels[current].color = previous.color;
      } else delete labels[current];
      changed();
      render();
    };
    return button;
  });
  byId("grid-classes").replaceChildren(...buttons);
  render();
}

const hasColor = cls => ["settlement", "city", "road"].includes(cls);

function allowedSuggestions() {
  const allowed = model.dataset?.suggest ?? [];
  const result = {};
  for (const [id, draft] of Object.entries(data.suggestions ?? {})) {
    const site = data.sites[id];
    if (!site) continue;
    const hint = {};
    if (allowed.includes("type") && hasColor(draft.class) && model.heads[site.head].includes(draft.class)) {
      hint.class = draft.class;
    }
    if (allowed.includes("color") && model.dataset.attributes.color?.includes(draft.color)) {
      hint.color = draft.color;
    }
    if (hint.class || hint.color) result[id] = hint;
  }
  return result;
}

export function openGrid(source, config, review) {
  const previous = data?.setup === review.setup && review.sites[current] ? current : null;
  clearGrid();
  data = review;
  model = config;
  suggestions = allowedSuggestions();
  const colors = model.dataset?.attributes.color ?? [];
  fill(colorChoice, colors.map(name => [name, name]), "Unknown");
  for (const value of model.heads.number ?? []) titles[value] = value;
  byId("grid-title").textContent = model.title;
  byId("grid-help").textContent = model.heads.number
    ? "Read the whole token including both digits. Choose No token for the desert. Skip unclear or covered values with Unknown or Occluded. Only verified numbers train the model."
    : "Only label empty sites you can verify. Unknown and occluded sites stay in the review and are excluded from training.";
  if (model.excluded.includes("out_of_scope")) {
    byId("grid-help").textContent += " Choose Out of scope for an object or value outside this dataset.";
  }
  image = source;
  const revision = data.history.find(item => item.setup_run === data.setup);
  base = revision?.id ?? null;
  labels = structuredClone(revision?.labels ?? {});
  byId("grid-notes").value = revision?.notes ?? "";
  byId("grid-status").textContent = revision ? "Revision " + revision.id : "No grid revision yet";
  byId("grid-panel").hidden = false;
  byId("grid-editor").hidden = byId("grid-form").hidden = !!data.issue;
  byId("grid-message").textContent = data.issue ?? "";
  byId("grid-progress").textContent = "";
  byId("grid-history").replaceChildren(...data.history.map(item => {
    const details = node("details");
    details.append(node("summary", "Revision " + item.id + " · " + item.reviewer + " · " + item.created_at +
      (item.setup_run === data.setup ? "" : " · Previous Setup")));
    if (item.suggestion_id) {
      const link = node("a", "Original suggestion run");
      link.href = "/algorithms?" + new URLSearchParams({result: item.suggestion_id});
      details.append(link);
    }
    if (item.notes) details.append(node("p", item.notes));
    details.append(node("pre", Object.entries(item.labels).map(([id, label]) =>
      [id, titles[label.class], label.color].filter(Boolean).join(" ")).join("\n")));
    return details;
  }));
  if (data.issue) return;
  board.width = image.naturalWidth;
  board.height = image.naturalHeight;
  const types = Object.keys(model.heads).filter(type => sites(type).length);
  byId("grid-heads").replaceChildren(...types.map(type => {
    const button = node("button");
    button.type = "button";
    button.dataset.head = type;
    button.onclick = () => chooseHead(type);
    return button;
  }));
  chooseHead(data.sites[previous]?.head ?? types[0], previous);
}

function render() {
  const ids = sites(head);
  const entries = Object.values(labels);
  const skipped = entries.filter(item => model.excluded.includes(item.class)).length;
  byId("grid-progress").textContent = entries.length + " / " + Object.keys(data.sites).length +
    " reviewed · " + (entries.length - skipped) + " usable · " + skipped + " excluded";
  for (const button of byId("grid-heads").children) {
    const type = button.dataset.head;
    const keys = sites(type);
    button.textContent = names[type] + " " + keys.filter(id => labels[id]).length + "/" + keys.length;
    button.setAttribute("aria-pressed", type === head);
  }
  fill(menu, ids.map(id => [id, id + " · " + (titles[labels[id]?.class] ??
    (suggestions[id] ? "Suggested" : "Unreviewed"))]), null, current);
  byId("grid-next").disabled = ids.every(id => labels[id]);
  const label = labels[current];
  for (const button of byId("grid-classes").children) {
    button.setAttribute("aria-pressed", button.dataset.cls === label?.class);
    button.disabled = !button.dataset.cls && !label;
  }
  byId("grid-color-field").hidden = !!model.dataset || !hasColor(label?.class);
  byId("grid-color-menu").hidden = !model.dataset?.attributes.color?.length || !hasColor(label?.class);
  const colorEditor = model.dataset ? colorChoice : color;
  colorEditor.value = label?.color ?? "";
  const draft = suggestions[current];
  const pending = ids.filter(id => suggestions[id] && !labels[id]);
  const offerType = draft?.class && !label;
  const offerColor = draft?.color && !label?.color && (!label || hasColor(label.class));
  byId("grid-suggestions").hidden = !(pending.length || offerColor);
  byId("grid-suggestion").textContent = offerType || offerColor
    ? "Suggested " + [offerType && titles[draft.class], offerColor && draft.color].filter(Boolean).join(" · ") +
      (!label && !offerType ? ". Choose the piece type first." : "")
    : pending.length + " locations have suggestions to review.";
  byId("grid-apply").hidden = !offerType && !(label && offerColor);
  byId("grid-next-suggestion").disabled = !pending.some(id => id !== current);
  const site = data.sites[current];
  byId("grid-caption").textContent = current + " · 64 × 64 px" + (head === "edge" ? " · rotated to horizontal" : "");
  const ctx = crop.getContext("2d");
  ctx.resetTransform();
  ctx.clearRect(0, 0, crop.width, crop.height);
  ctx.translate(crop.width / 2, crop.height / 2);
  ctx.scale(crop.width / site.span, crop.height / site.span);
  ctx.rotate(-site.angle);
  ctx.drawImage(image, -site.x, -site.y);
  drawBoard(ids);
}

function drawBoard(ids) {
  const ctx = board.getContext("2d");
  ctx.drawImage(image, 0, 0);
  const selected = data.sites[current];
  ctx.save();
  ctx.translate(selected.x, selected.y);
  ctx.rotate(selected.angle);
  ctx.strokeStyle = "#ffc372";
  ctx.lineWidth = Math.max(2, board.width / 460);
  ctx.strokeRect(-selected.span / 2, -selected.span / 2, selected.span, selected.span);
  ctx.restore();
  for (const id of ids) {
    const {x, y, span} = data.sites[id];
    const cls = labels[id]?.class;
    const r = Math.min(span * .29, Math.max(8, board.width * .016));
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.lineWidth = r / 3;
    ctx.strokeStyle = "#11161ca8";
    ctx.stroke();
    ctx.lineWidth = r / 7;
    ctx.strokeStyle = id === current ? "#ffc372" : suggestions[id] && !cls ? "#74e2f3" : "#fffd";
    ctx.stroke();
    if (!cls) continue;
    // Keep the piece itself visible under the marker.
    const offset = r * .86;
    ctx.beginPath();
    ctx.arc(x + offset, y - offset, r * .76, 0, Math.PI * 2);
    ctx.fillStyle = model.excluded.includes(cls) ? "#9e4450" : "#176255";
    ctx.fill();
    ctx.fillStyle = "#fff";
    ctx.font = "bold " + (r * 1.12) + "px system-ui";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(symbols[cls] ?? cls, x + offset, y - offset, r * 1.3);
  }
}

board.addEventListener("click", event => {
  const rect = board.getBoundingClientRect();
  const x = (event.clientX - rect.left) * board.width / rect.width;
  const y = (event.clientY - rect.top) * board.height / rect.height;
  const distance = key => Math.hypot(x - data.sites[key].x, y - data.sites[key].y);
  const id = sites(head).sort((a, b) => distance(a) - distance(b))[0];
  if (distance(id) > data.sites[id].span * .48) return;
  current = id;
  render();
});
menu.onchange = () => {
  current = menu.value;
  render();
};
function nextSite(suggested) {
  const ids = sites(head);
  const start = ids.indexOf(current) + 1;
  current = [...ids.slice(start), ...ids.slice(0, start)].find(id => !labels[id] && (!suggested || suggestions[id])) ?? current;
  render();
}
byId("grid-next").onclick = () => nextSite(false);
byId("grid-next-suggestion").onclick = () => nextSite(true);
byId("grid-apply").onclick = () => {
  // A manually chosen type takes precedence over a proposed one.
  labels[current] = {...suggestions[current], ...labels[current]};
  changed();
  render();
};
color.oninput = colorChoice.onchange = event => {
  const value = event.target.value.trim();
  if (value) labels[current].color = value;
  else delete labels[current].color;
  changed();
  if (model.dataset) render();
};
byId("grid-notes").oninput = changed;
