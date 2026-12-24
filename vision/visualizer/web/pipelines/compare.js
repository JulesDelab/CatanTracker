import {byId, fill, get, node, notice, post} from "./client.js";
import {traceControls, traceStage} from "./trace.js";

const runs = byId("compare-results");
const runButton = byId("compare-run");
const menus = ["setup", "start", "frame"].map(key => byId("compare-" + key));
const pipeline = byId("compare-pipeline");
const groups = [["correct", "Correct"], ["missed", "Missed"], ["extra", "Extra"], ["wrong_class", "Wrong class"]];
let busy = false;

async function perform(button, task) {
  if (busy) return;
  busy = button.disabled = true;
  notice();
  try {
    await task();
  } catch (error) {
    notice(error.message, true);
  } finally {
    busy = button.disabled = false;
  }
}

function evidence(result, name) {
  const {item, metrics} = result;
  const wrapper = node("section", undefined, "trace-run");
  const link = node("a", "Open saved run");
  link.href = "/algorithms?" + new URLSearchParams({result: item.summary.id});
  wrapper.append(node("h3", name + " · " + item.request.threshold), link,
    node("p", `${metrics.alignment.replaceAll("_", " ")} · ${metrics.visible} visible locations · ${item.summary.processing_ms} ms`));
  if (metrics.review) {
    const stats = node("dl", undefined, "trace-stats");
    for (const [key, title] of groups) stats.append(node("dt", title), node("dd", metrics.review[key].length));
    wrapper.append(stats);
    const details = node("details");
    details.append(node("summary", "Review differences"));
    for (const [key, title] of groups.slice(1)) {
      for (const record of metrics.review[key]) {
        const description = key === "wrong_class" ? `${record.expected} → ${record.observed}` : record.expected ?? record.observed;
        details.append(node("p", `${title} · ${record.location} · ${description}`));
      }
    }
    if (details.children.length > 1) wrapper.append(details);
  } else {
    wrapper.append(node("p", `${Object.keys(metrics.observed).length} piece readings · review labels needed for accuracy`, "muted"));
  }
  const stage = node("div", undefined, "trace-panel");
  wrapper.append(stage);
  return {wrapper, stage, item};
}

byId("compare-load").addEventListener("click", event => perform(event.currentTarget, async () => {
  const [state, definitions] = await Promise.all([get("/api/studio"), get("/api/studio/pipelines")]);
  for (const [index, phase] of ["setup", "start", "gameplay"].entries()) {
    const items = state.attempts.filter(item => item.phase === phase && !item.historical &&
      item.workflow !== "comparison" && (!item.issue || phase === "gameplay"));
    fill(menus[index], items.map(item => [item.id, `${item.name} · ${item.id.slice(0, 6)}`]), "Choose a saved run",
      menus[index].value || (phase === "setup" ? state.setup : phase === "start" ? state.opening : ""));
  }
  fill(pipeline, definitions.items.filter(item => item.reader === "game.Game.inspect")
    .map(item => [`${item.id}@${item.version}`, `${item.name} · v${item.version}`]), null, pipeline.value || "photo-game@2");
  runButton.disabled = menus.some(menu => menu.options.length < 2);
  if (runButton.disabled) notice("Save Board Setup and Opening Complete results, then inspect an In Play frame.");
}));

byId("compare-form").addEventListener("submit", event => {
  event.preventDefault();
  perform(runButton, async () => {
    runs.hidden = true;
    const {results} = await post("/api/studio/compare", {
      setup: menus[0].value, start: menus[1].value, frame: menus[2].value, pipeline: pipeline.value,
      baseline: Number(byId("compare-a").value), candidate: Number(byId("compare-b").value),
      reviewed: byId("compare-reviewed").value,
    });
    const sides = results.map((result, index) => evidence(result, ["Baseline", "Candidate"][index]));
    const [before, after] = results.map(result => result.metrics);
    const keys = new Set([...Object.keys(before.observed), ...Object.keys(after.observed)]);
    const changed = [...keys].filter(key => before.observed[key] !== after.observed[key]);
    const summary = node("p", changed.length
      ? `${changed.length} changed piece readings · ${changed.join(", ")}`
      : "No change in piece readings on this frame.", "trace-change");
    const grid = node("div", undefined, "comparison");
    grid.append(...sides.map(side => side.wrapper));
    const render = key => sides.forEach(side => traceStage(side.stage, side.item, key));
    runs.replaceChildren(summary, traceControls(render, "foreground"), grid);
    render("foreground");
    runs.hidden = false;
  });
});
