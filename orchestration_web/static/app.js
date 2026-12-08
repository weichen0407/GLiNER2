"use strict";

const element = (id) => document.getElementById(id);
const query = element("query");
const history = element("history");
const runButton = element("run-button");
const examples = element("example-list");
const modelState = element("model-state");
const loadModel = element("load-model");
const unloadModel = element("unload-model");
const branchBadge = element("branch-badge");
const table = element("matrix-table");
let running = false;
let changingModel = false;
let modelActionError = "";
let statusTimer;
let statusRequestId = 0;
let lastInput = null;
let selectedExample = null;
let toolIds = [];
let resultJson = "";

function node(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function setText(id, text) {
  const item = element(id);
  if (item.textContent !== text) item.textContent = text;
}

function message(id, text) {
  setText(id, text);
  element(id).hidden = !text;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) {
    const error = new Error(payload.error || "请求失败，请再试一次。");
    error.currentStatus = payload.current_status;
    throw error;
  }
  return payload;
}

function duration(ms) {
  return ms >= 1_000 ? (ms / 1_000).toFixed(2) + " s" : ms.toFixed(1) + " ms";
}

function readInput() {
  return {
    query: query.value.trim(),
    history: history.value.split(/[\s,，、]+/u).filter(Boolean),
  };
}

function syncControls() {
  const input = readInput();
  const historyLength = input.history.length;
  setText("char-count", Array.from(query.value).length.toLocaleString("zh-CN") + " 字符");
  setText("history-count", historyLength ? " · " + historyLength : "");
  const state = modelState.dataset.state;
  loadModel.disabled = changingModel || running || !["unloaded", "error"].includes(state);
  unloadModel.disabled = changingModel || running || state !== "ready";
  runButton.disabled = changingModel || running || comparison.active || state !== "ready" || !input.query;
  runButton.classList.toggle("is-running", running);
  setText("run-label", running || comparison.active ? "运行中" : comparison.enabled ? "运行对比" : "运行推理");
  comparison.updateControls(running, historyLength);
  setText("result-context", running
    ? (lastInput ? "推理中 · 下方为上次结果" : "模型正在计算")
    : (lastInput && lastInput !== JSON.stringify(input) ? "下方为上次运行的结果" : ""));
  for (const item of examples.querySelectorAll("button")) {
    item.setAttribute("aria-pressed", String(item.dataset.id === selectedExample));
  }
}

async function refreshStatus() {
  window.clearTimeout(statusTimer);
  const requestId = ++statusRequestId;
  let nextPoll = 400;
  try {
    const status = await request("/api/status", {cache: "no-store"});
    if (requestId !== statusRequestId) return;
    modelState.dataset.state = status.state;
    toolIds = status.tool_ids;
    comparison.available = status.compare_available === true;
    setText("load-time", status.load_ms === null ? "—" : duration(status.load_ms));
    const states = {
      ready: ["模型已就绪", status.device?.toUpperCase() + " · 基础模型与编排头已加载"],
      loading: ["正在加载模型", status.phase],
      unloading: ["正在卸载模型", status.phase],
      unloaded: status.load_ms === null
        ? ["模型未加载", "点击「加载模型」开始"]
        : ["模型已卸载", "显示上次加载耗时"],
      error: ["模型加载失败", status.phase],
    };
    const [label, detail] = states[status.state];
    setText("model-state-text", label);
    setText("load-detail", detail);
    message("load-error", status.error || modelActionError);
    if (!["loading", "unloading"].includes(status.state)) nextPoll = 3_000;
  } catch {
    if (requestId !== statusRequestId) return;
    modelState.dataset.state = "offline";
    comparison.available = false;
    setText("model-state-text", "服务未连接");
    setText("load-detail", "等待本地服务");
    message("load-error", "本地推理服务无法连接。服务恢复后页面会自动连接。");
    nextPoll = 2_000;
  }
  syncControls();
  statusTimer = window.setTimeout(refreshStatus, nextPoll);
}

async function changeModel(action) {
  changingModel = true;
  modelActionError = "";
  syncControls();
  try {
    await request("/api/model/" + action, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
    });
  } catch (error) {
    modelActionError = error.message || "模型操作失败，请再试一次。";
  } finally {
    await refreshStatus();
    changingModel = false;
    syncControls();
  }
}

async function loadExamples() {
  try {
    const cases = await request("/examples.json");
    setText("example-total", String(cases.length));
    for (const example of cases) {
      const button = node("button", "example");
      button.type = "button";
      button.dataset.id = example.id;
      button.setAttribute("aria-pressed", "false");
      const tags = node("span", "example-tags");
      tags.append(...example.tags.map((tag) => node("span", "example-tag", tag)));
      button.append(node("span", "example-title", example.title), tags);
      button.addEventListener("click", () => {
        selectedExample = example.id;
        query.value = example.query;
        history.value = example.history.join(", ");
        element("history-options").open = false;
        message("run-error", "");
        syncControls();
        query.focus();
      });
      examples.append(button);
    }
  } catch {
    examples.append(node("p", "aside-note", "案例加载失败，请刷新页面。"));
  }
}

function renderRoute(prediction) {
  const {is_rd: isRd, plan} = prediction;
  const labels = isRd ? ["START", ...plan, "STOP"] : ["START", "通用模型分流"];
  const steps = labels.map((label, index) => {
    const endpoint = index === 0 || index === labels.length - 1;
    const step = node("li", endpoint ? "endpoint" : "");
    step.append(node("span", "", label));
    return step;
  });
  element("route-steps").replaceChildren(...steps);
  branchBadge.classList.toggle("general", !isRd);
  branchBadge.textContent = isRd ? "研发 · " + plan.length + " 步" : "通用请求";
  branchBadge.hidden = false;
  resultJson = JSON.stringify(prediction, null, 2);
  setText("result-json", resultJson);
  setText("copy-result", "复制");
  element("route-empty").hidden = true;
  element("route-content").hidden = false;
  return isRd ? labels : [];
}

function renderMatrix(matrix, route) {
  const {rows, columns, scores, maximum} = matrix;
  const [maxRow, maxColumn] = maximum;
  const flatScores = scores.flat();
  const low = Math.min(...flatScores);
  const high = Math.max(...flatScores);
  const palette = ["#f5f7ff", "#e6ecff", "#cdd8fc", "#a4b6ef", "#7085d6", "#485fbd", "#263eaa"];
  const transitions = new Map(route.slice(0, -1).map((tool, index) => [tool, route[index + 1]]));
  const thead = node("thead");
  const titles = node("tr");
  titles.append(node("th", "", "当前 / 下一步"));
  for (const column of columns) {
    const item = node("th");
    item.scope = "col";
    item.append(node("span", "", column));
    titles.append(item);
  }
  thead.append(titles);
  const tbody = node("tbody");
  const peak = "最高分 · " + rows[maxRow] + " → " + columns[maxColumn] + "  " + scores[maxRow][maxColumn].toFixed(4);
  tbody.addEventListener("pointerleave", () => setText("matrix-details", peak));
  for (const [rowIndex, rowName] of rows.entries()) {
    const row = node("tr");
    const rowLabel = node("th", "", rowName);
    rowLabel.scope = "row";
    row.append(rowLabel);
    for (const [colIndex, colName] of columns.entries()) {
      const score = scores[rowIndex][colIndex];
      const bucket = high === low ? 0 : Math.round((score - low) / (high - low) * (palette.length - 1));
      const cell = node("td", "", score.toFixed(1));
      cell.style.backgroundColor = palette[bucket];
      cell.style.color = bucket >= 5 ? "#fff" : "#161e36";
      const selected = transitions.get(rowName) === colName;
      const isMax = rowIndex === maxRow && colIndex === maxColumn;
      cell.classList.toggle("on-route", selected);
      cell.classList.toggle("maximum", isMax);
      const labels = [isMax ? "全局最高" : "", selected ? "解码路径" : ""].filter(Boolean);
      cell.title = rowName + " → " + colName + "  " + score.toFixed(4);
      if (labels.length) cell.title += " · " + labels.join(" / ");
      cell.addEventListener("pointerenter", () => setText("matrix-details", cell.title));
      cell.addEventListener("click", () => setText("matrix-details", cell.title));
      row.append(cell);
    }
    tbody.append(row);
  }
  table.replaceChildren(thead, tbody);
  setText("matrix-details", peak);
  element("matrix-empty").hidden = true;
  element("matrix-content").hidden = false;
}

async function run(event) {
  event.preventDefault();
  const input = readInput();
  if (runButton.disabled) return;
  const unknown = input.history.filter((tool) => !toolIds.includes(tool));
  if (unknown.length) {
    element("history-options").open = true;
    message("run-error", "历史中有未知工具 ID（" + unknown.join("、") + "）");
    history.focus();
    return;
  }
  running = true;
  element("results-title").closest("section").setAttribute("aria-busy", "true");
  syncControls();
  message("run-error", "");
  setText("inference-detail", "模型正在计算");
  if (comparison.enabled) comparison.start(input.query);
  try {
    const result = await request("/api/predict", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(input),
    });
    renderMatrix(result.matrix, renderRoute(result.prediction));
    setText("inference-time", duration(result.inference_ms));
    setText("input-tokens", result.input_tokens.toLocaleString("zh-CN") + " tokens");
    lastInput = JSON.stringify(input);
  } catch (error) {
    message("run-error", error.message || "推理请求失败。");
  } finally {
    running = false;
    element("results-title").closest("section").setAttribute("aria-busy", "false");
    setText("inference-detail", "分词、编码和解码的耗时");
    syncControls();
  }
}

for (const field of [query, history]) {
  field.addEventListener("input", () => {
    selectedExample = null;
    message("run-error", "");
    syncControls();
  });
}
element("clear-input").addEventListener("click", () => {
  query.value = "";
  history.value = "";
  selectedExample = null;
  message("run-error", "");
  syncControls();
  query.focus();
});
element("run-form").addEventListener("submit", run);
loadModel.addEventListener("click", () => changeModel("load"));
unloadModel.addEventListener("click", () => changeModel("unload"));
element("copy-result").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(resultJson);
    setText("copy-result", "已复制");
  } catch {
    const range = document.createRange();
    range.selectNodeContents(element("result-json"));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    setText("copy-result", "已选中");
  }
});

const comparison = new EurekaComparison(syncControls);
loadExamples();
refreshStatus();
