import {byId, node, get, post, fill} from "./client.js";

const names = {settlement: "Settlements", city: "Cities", road: "Roads", robber: "Robber",
  number_token: "Number tokens", terrain_hex: "Terrain hexes", die: "Individual dice",
  board: "Board", dice_tray: "Dice tray", harbor: "Harbors"};
const formats = {boxes: "Bounding boxes", intersection: "Intersection crops", edge: "Edge crops",
  tile: "Tile crops", number: "Number token crops"};
export const attributeNames = {color: "Player color", location: "Board location", terrain: "Terrain type",
  face: "Top face", number: "Printed value", harbor: "Harbor type"};
const task = byId("dataset-task");
const groups = byId("target-groups");
const fields = byId("target-attributes");
const location = byId("suggest-location");
const type = byId("suggest-type");
const color = byId("suggest-color");
const menu = byId("dataset-select");
const newName = byId("new-dataset-name");
const openButton = byId("open-dataset");
const createButton = byId("create-dataset");
let spec;

export function validValues(config, target) {
  const supported = spec.attributes[target] ?? {};
  return Object.fromEntries(Object.entries(config.attributes).filter(([key]) => supported[key])
    .map(([key, values]) => [key, values.filter(value => supported[key].includes(value))]));
}

function option(parent, name, value, title, checked = false) {
  const input = node("input");
  input.type = "checkbox";
  input.name = name;
  input.value = value;
  input.checked = checked;
  const label = node("label");
  label.append(input, title);
  parent.append(label);
  return input;
}

function selected(name) {
  return [...byId("folder-form").querySelectorAll('input[name="' + name + '"]:checked')].map(input => input.value);
}

function renderGroups() {
  groups.replaceChildren();
  for (const [title, targets] of Object.entries(spec.groups)) {
    const group = node("div", undefined, "target-group");
    const all = targets.length > 1 ? option(group, "group", title, title) : null;
    if (!all) group.append(node("strong", title));
    const row = node("div", undefined, "inline-controls");
    const boxes = targets.map(target => option(row, "target", target, names[target] ?? target));
    if (all) group.onchange = event => {
      if (event.target === all) boxes.forEach(box => box.checked = all.checked);
      all.checked = boxes.every(box => box.checked);
      all.indeterminate = !all.checked && boxes.some(box => box.checked);
    };
    group.append(row);
    groups.append(group);
  }
  renderSettings();
}

function renderSettings() {
  const targets = selected("target");
  byId("target-count").textContent = targets.length + " selected";
  byId("target-settings").hidden = !targets.length;
  const head = spec.grid[targets[0]];
  const tasks = ["boxes"];
  if (head && targets.every(target => spec.grid[target] === head)) tasks.push(head);
  fill(task, tasks.map(key => [key, formats[key]]), null);
  const grid = task.value !== "boxes";
  byId("task-note").textContent = grid ? "Board Setup projects the review locations."
    : "Draw or adjust boxes on the original image.";
  const choices = new Map();
  for (const target of targets) {
    for (const [key, values] of Object.entries(spec.attributes[target] ?? {})) {
      if (grid && key === "location") continue;
      if (!choices.has(key)) choices.set(key, new Set());
      values.forEach(value => choices.get(key).add(value));
    }
  }
  const previous = new FormData(byId("folder-form"));
  fields.replaceChildren();
  for (const [key, values] of choices) {
    const field = node("div");
    const required = task.value === "number" && key === "number";
    const enabled = option(field, "attribute", key, attributeNames[key], required || previous.getAll("attribute").includes(key));
    enabled.disabled = required;
    const row = node("div", undefined, "inline-controls");
    row.hidden = !enabled.checked;
    enabled.onchange = () => row.hidden = !enabled.checked;
    const controls = [...values].map(value => option(row, key, value, value,
      !previous.has(key) || previous.getAll(key).includes(value)));
    for (const title of ["All", "None"]) {
      const button = node("button", title);
      button.type = "button";
      button.onclick = () => {
        controls.forEach(box => box.checked = title === "All");
        updateHelpers();
      };
      row.append(button);
    }
    field.append(row);
    fields.append(field);
  }
  location.checked = true;
  location.disabled = grid;
  updateHelpers();
}

function selection() {
  const attributes = Object.fromEntries(selected("attribute").map(key => [key, selected(key)]));
  const suggest = [location, type, color].filter(input => input.checked && !input.parentElement.hidden &&
    !byId("target-helpers").hidden).map(input => input.id.slice("suggest-".length));
  return {targets: selected("target"), attributes, task: task.value, suggest};
}

function updateHelpers() {
  const targets = selected("target");
  const pieces = targets.some(target => spec.pieces.includes(target));
  const grid = task.value !== "boxes";
  byId("target-helpers").hidden = !grid && !pieces;
  byId("location-title").textContent = grid ? "Project locations" : "Suggest piece boxes";
  type.parentElement.hidden = !pieces || !location.checked;
  color.parentElement.hidden = !pieces || !location.checked || !selected("attribute").includes("color");
  byId("helper-note").textContent = pieces && location.checked
    ? "Only visible pieces can be suggested. Use Opening Complete to enable piece detection."
    : grid ? "Read the crop yourself. No labels are filled in." : "Draw each box manually.";
  byId("save-dataset").disabled = !targets.length || Object.values(selection().attributes).some(values => !values.length);
}

function updateOpen() {
  menu.disabled = openButton.hidden || menu.options.length < 2;
  openButton.disabled = menu.disabled || !menu.value;
}

async function refreshFolders(preferred) {
  const {root, names} = await get("/api/dataset/folders");
  fill(menu, names.map(name => [name, name]), names.length ? "Choose a dataset" : "No saved datasets", preferred);
  const rootLabel = byId("dataset-root");
  rootLabel.textContent = "Dataset location · " + root;
  rootLabel.hidden = false;
  updateOpen();
}

export async function closePicker(name) {
  byId("dataset-picker").hidden = false;
  showCreate(false);
  await refreshFolders(name);
  (menu.disabled ? createButton : menu).focus();
}

function showCreate(creating) {
  byId("dictionary").hidden = !creating;
  byId("dataset-choices").hidden = openButton.hidden = creating;
  openButton.type = creating ? "button" : "submit";
  byId("dataset-name-field").hidden = newName.disabled = !creating;
  updateOpen();
  createButton.textContent = creating ? "Cancel" : "Create dataset";
  createButton.setAttribute("aria-expanded", String(creating));
  if (creating) {
    newName.value = "";
    type.checked = true;
    color.checked = false;
    fields.replaceChildren();
    renderGroups();
    newName.focus();
  }
}

export function initPicker(action, onOpened) {
  action(refreshFolders);
  menu.onchange = updateOpen;
  createButton.onclick = () => action(async () => {
    spec ??= await get("/api/dataset/dictionary");
    showCreate(byId("dictionary").hidden);
  });
  groups.onchange = task.onchange = renderSettings;
  fields.onchange = location.onchange = updateHelpers;
  byId("folder-form").onsubmit = event => {
    event.preventDefault();
    action(async () => {
      spec ??= await get("/api/dataset/dictionary");
      const create = !byId("dictionary").hidden;
      const name = create ? newName.value.trim() : menu.value;
      await onOpened(await post("/api/dataset/folder", {name, create, selection: create ? selection() : undefined}));
    });
  };
}
