const messageInput = document.querySelector("#message");
const taskForm = document.querySelector("#task-form");
const startButton = document.querySelector("#start");
const followUpButton = document.querySelector("#follow-up");
const resetButton = document.querySelector("#reset");
const statusNode = document.querySelector("#status");
const skillList = document.querySelector("#skill-list");
const mcpList = document.querySelector("#mcp-list");
const runLogs = document.querySelector("#run-logs");
const planHint = document.querySelector("#plan-hint");
const activeModel = document.querySelector("#active-model");
const activeDatabase = document.querySelector("#active-database");
const pageTitle = document.querySelector("#page-title");
const crumbPage = document.querySelector("#crumb-page");
const settingsForm = document.querySelector("#settings-form");
const providerList = document.querySelector("#provider-list");
const modelCount = document.querySelector("#model-count");
const modelFacts = document.querySelector("#model-facts");
const detailState = document.querySelector("#detail-state");
const roundsInput = document.querySelector("#max-rounds");
const permissionSelect = document.querySelector("#permission");
const timeoutInput = document.querySelector("#timeout");
const saveButton = document.querySelector("#save-settings");
const testButton = document.querySelector("#test-model");
const settingsNote = document.querySelector("#settings-note");
const probeResult = document.querySelector("#probe-result");
const databaseList = document.querySelector("#database-list");
const databaseForm = document.querySelector("#database-form");
const databaseName = document.querySelector("#database-name");
const databaseUrl = document.querySelector("#database-url");
const addDatabaseButton = document.querySelector("#add-database");
const saveDatabaseButton = document.querySelector("#save-database");
const removeDatabaseButton = document.querySelector("#remove-database");
const databaseNote = document.querySelector("#database-note");

const views = {
  task: document.querySelector("#view-task"),
  settings: document.querySelector("#view-settings"),
};
const titles = { task: "任务", settings: "设置" };

let stream = null;
let stickToBottom = true;
let activePanel = null;
let settings = null;
let selectedId = "";
const probeState = {};
let databaseItems = [];
let databaseIndex = -1;
let savedDatabaseActive = "";

function setStatus(text, kind) {
  statusNode.textContent = text;
  statusNode.className = kind ? "status " + kind : "status";
}

async function readJson(response) {
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "请求失败");
  return payload;
}

function showView(name) {
  const view = views[name] ? name : "task";
  for (const [key, node] of Object.entries(views)) {
    node.hidden = key !== view;
  }
  for (const button of document.querySelectorAll(".nav-item")) {
    const active = button.dataset.view === view;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  pageTitle.textContent = titles[view];
  crumbPage.textContent = titles[view];
  if (location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
}

function runText(run) {
  const parts = [];
  if (run.logs && run.logs.length) parts.push(run.logs.join("\n"));
  if (run.error) parts.push(run.error);
  else if (run.reply) parts.push(run.reply);
  if (parts.length) return parts.join("\n\n");
  return run.running ? "任务已开始…" : "";
}

function selectedSkills() {
  return [...skillList.querySelectorAll("input:checked")].map((node) => node.value);
}

function selectedMcps() {
  return [...mcpList.querySelectorAll("input:checked")].map((node) => node.value);
}

function renderSkills(skills) {
  const checked = new Set(selectedSkills());
  skillList.replaceChildren();
  if (!skills.length) {
    const empty = document.createElement("p");
    empty.className = "field-hint";
    empty.textContent = "没有可用技能。";
    skillList.append(empty);
    return;
  }
  for (const skill of skills) {
    const label = document.createElement("label");
    label.className = "skill-option";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = skill.name;
    input.checked = checked.has(skill.name);
    const name = document.createElement("span");
    name.className = "skill-name";
    name.textContent = skill.name;
    label.append(input, name);
    skillList.append(label);
  }
}

function renderMcps(servers) {
  const checked = new Set(selectedMcps());
  mcpList.replaceChildren();
  if (!servers.length) {
    const empty = document.createElement("p");
    empty.className = "field-hint";
    empty.textContent = "没有配置 MCP。";
    mcpList.append(empty);
    return;
  }
  for (const server of servers) {
    const label = document.createElement("label");
    label.className = "skill-option";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = server.name;
    input.checked = checked.has(server.name);
    const name = document.createElement("span");
    name.className = "skill-name";
    name.textContent = server.label ? server.name + " · " + server.label : server.name;
    label.append(input, name);
    mcpList.append(label);
  }
}

function createRunPanel(logFile) {
  const section = document.createElement("section");
  section.className = "panel log-panel";
  const heading = document.createElement("div");
  heading.className = "panel-heading";
  const title = document.createElement("h2");
  title.textContent = "运行日志";
  const file = document.createElement("span");
  file.className = "log-file";
  file.textContent = logFile || "";
  title.append(file);
  const badge = document.createElement("span");
  badge.className = "live-label";
  const dot = document.createElement("i");
  badge.append(dot, document.createTextNode("实时"));
  heading.append(title, badge);
  const body = document.createElement("pre");
  body.className = "log-body";
  body.textContent = "任务已开始…";
  section.append(heading, body);
  body.addEventListener("scroll", () => {
    if (body !== activePanel?.body) return;
    stickToBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
  });
  runLogs.prepend(section);
  return { section, body, badge, file, logFile: logFile || "" };
}

function paintPanel(panel, run) {
  const text = runText(run);
  if (text && panel.body.textContent !== text) {
    panel.body.textContent = text;
    if (stickToBottom) panel.body.scrollTop = panel.body.scrollHeight;
  }
  if (run.log_file) {
    panel.logFile = run.log_file;
    panel.file.textContent = run.log_file;
  }
  if (run.running) {
    panel.badge.className = "live-label";
    panel.badge.lastChild.textContent = "实时";
    return;
  }
  if (run.error) {
    panel.badge.className = "live-label fail";
    panel.badge.lastChild.textContent = "失败";
    return;
  }
  panel.badge.className = "live-label done";
  panel.badge.lastChild.textContent = "已完成";
}

function tracksRun(run) {
  if (!activePanel || !activePanel.ready) return false;
  if (!activePanel.logFile) return true;
  return run.log_file === activePanel.logFile;
}

function renderRun(run) {
  if (tracksRun(run)) paintPanel(activePanel, run);
  const busy = run.running;
  startButton.disabled = busy;
  followUpButton.disabled = busy || !run.history;
  resetButton.disabled = busy;
  messageInput.disabled = busy;
  for (const input of skillList.querySelectorAll("input")) input.disabled = busy;
  for (const input of mcpList.querySelectorAll("input")) input.disabled = busy;
  saveButton.disabled = busy;
  roundsInput.disabled = busy;
  permissionSelect.disabled = busy;
  timeoutInput.disabled = busy;
  startButton.textContent = busy ? "执行中" : "运行新任务";
  if (busy) setStatus("执行中", "running");
  else if (tracksRun(run) && run.error) setStatus("失败", "error");
  else if (tracksRun(run) && run.reply) setStatus("已完成");
  else setStatus(run.history ? "空闲 · 对话 " + run.history + " 条" : "空闲");
}

function selectedProvider() {
  return (settings?.providers || []).find((item) => item.id === selectedId) || null;
}

function renderProviderList() {
  const providers = settings?.providers || [];
  modelCount.textContent = providers.length ? providers.length + " 个" : "";
  providerList.replaceChildren();
  for (const item of providers) {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "provider-card" + (probeState[item.id] ? " " + probeState[item.id] : "");
    card.role = "radio";
    card.dataset.id = item.id;
    card.setAttribute("aria-checked", item.id === selectedId ? "true" : "false");
    card.tabIndex = item.id === selectedId ? 0 : -1;
    const name = document.createElement("span");
    name.className = "provider-card-name";
    name.textContent = item.label;
    const model = document.createElement("span");
    model.className = "provider-card-model";
    model.textContent = item.model;
    const meta = document.createElement("span");
    meta.className = "provider-card-meta";
    meta.textContent = (item.local ? "本机" : "云端") + (item.active ? " · 使用中" : "");
    card.append(name, model, meta);
    card.addEventListener("click", () => selectProvider(item.id, true));
    providerList.append(card);
  }
}

function renderModelDetail() {
  const item = selectedProvider();
  modelFacts.replaceChildren();
  if (!item) {
    detailState.textContent = "";
    detailState.className = "state-pill";
    testButton.disabled = true;
    return;
  }
  testButton.disabled = false;
  const pending = settings && item.id !== settings.provider;
  detailState.textContent = item.active ? "使用中" : (pending ? "未保存" : "未启用");
  detailState.className = "state-pill " + (item.active ? "live" : (pending ? "pending" : "idle"));
  const rows = [
    ["名称", item.label, false],
    ["服务 ID", item.id, true],
    ["模型", item.model, true],
    ["接口", item.base_url, true],
    ["位置", item.local ? "本机" : "云端", false],
    ["密钥", item.api_key_hint, false],
  ];
  for (const [label, value, code] of rows) {
    const row = document.createElement("div");
    const term = document.createElement("dt");
    term.textContent = label;
    const desc = document.createElement("dd");
    desc.textContent = value;
    if (code) desc.className = "code";
    row.append(term, desc);
    modelFacts.append(row);
  }
}

function selectProvider(id, focus) {
  if (!settings?.providers?.some((item) => item.id === id) || id === selectedId) return;
  selectedId = id;
  probeResult.hidden = true;
  probeResult.replaceChildren();
  renderProviderList();
  renderModelDetail();
  if (focus) providerList.querySelector(`[data-id="${CSS.escape(id)}"]`)?.focus();
}

providerList.addEventListener("keydown", (event) => {
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
  const items = [...providerList.querySelectorAll(".provider-card")];
  const index = items.findIndex((node) => node.dataset.id === selectedId);
  if (index < 0) return;
  event.preventDefault();
  const next = event.key === "ArrowDown" ? index + 1 : index - 1;
  const card = items[Math.max(0, Math.min(items.length - 1, next))];
  if (card) selectProvider(card.dataset.id, true);
});

function showProbe(state, title, meta, reply) {
  probeResult.hidden = false;
  probeResult.className = "probe-card " + state;
  probeResult.replaceChildren();
  const heading = document.createElement("p");
  heading.className = "probe-title";
  heading.textContent = title;
  const detail = document.createElement("p");
  detail.className = "probe-meta";
  detail.textContent = meta;
  probeResult.append(heading, detail);
  if (reply) {
    const body = document.createElement("p");
    body.className = "probe-reply";
    body.textContent = reply;
    probeResult.append(body);
  }
}

function fillSettings(payload) {
  settings = payload;
  const known = (payload.providers || []).some((item) => item.id === selectedId);
  selectedId = known ? selectedId : payload.provider;
  renderProviderList();
  renderModelDetail();
  roundsInput.value = payload.max_rounds;
  permissionSelect.value = payload.permission;
  timeoutInput.value = payload.timeout;
  planHint.hidden = payload.permission !== "plan";
  const active = (payload.providers || []).find((item) => item.id === payload.provider);
  activeModel.replaceChildren(document.createTextNode("当前模型 "));
  const name = document.createElement("strong");
  name.textContent = active ? active.id : payload.provider;
  activeModel.append(name);
}

function rememberDatabaseForm() {
  if (databaseIndex < 0) return;
  databaseItems[databaseIndex] = {
    name: databaseName.value.trim(),
    url: databaseUrl.value.trim(),
  };
}

function syncDatabaseForm() {
  const item = databaseItems[databaseIndex];
  const empty = !item;
  databaseName.disabled = empty;
  databaseUrl.disabled = empty;
  databaseName.value = item ? item.name : "";
  databaseUrl.value = item ? item.url : "";
  removeDatabaseButton.disabled = empty;
}

function renderDatabaseList() {
  databaseList.replaceChildren();
  if (!databaseItems.length) {
    const empty = document.createElement("p");
    empty.className = "field-hint";
    empty.textContent = "还没有数据库连接。";
    databaseList.append(empty);
    return;
  }
  databaseItems.forEach((item, index) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "provider-card";
    card.setAttribute("aria-checked", index === databaseIndex ? "true" : "false");
    const name = document.createElement("span");
    name.className = "provider-card-name";
    name.textContent = item.name || "未命名";
    const meta = document.createElement("span");
    meta.className = "provider-card-meta";
    meta.textContent = item.name && item.name === savedDatabaseActive ? "使用中" : "";
    card.append(name, meta);
    card.addEventListener("click", () => {
      rememberDatabaseForm();
      databaseIndex = index;
      databaseNote.textContent = "";
      renderDatabaseList();
      syncDatabaseForm();
    });
    databaseList.append(card);
  });
}

function fillDatabases(payload) {
  databaseItems = (payload.databases || []).map((item) => ({
    name: item.name || "",
    url: item.url || "",
  }));
  savedDatabaseActive = payload.active || "";
  activeDatabase.replaceChildren(document.createTextNode("数据库源 "));
  const source = document.createElement("strong");
  source.textContent = savedDatabaseActive || "未选择";
  activeDatabase.append(source);
  databaseIndex = databaseItems.findIndex((item) => item.name === savedDatabaseActive);
  if (databaseIndex < 0 && databaseItems.length) databaseIndex = 0;
  renderDatabaseList();
  syncDatabaseForm();
}

function watchRun() {
  if (stream) stream.close();
  stream = new EventSource("/api/run/stream");
  stream.addEventListener("run", (event) => {
    renderRun(JSON.parse(event.data));
  });
  stream.onerror = () => setStatus("正在重连进度通道", "error");
}

document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => showView(button.dataset.view));
});
window.addEventListener("hashchange", () => showView(location.hash.slice(1)));

taskForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = messageInput.value.trim();
  if (!message) return;
  const skills = selectedSkills();
  const followUp = event.submitter === followUpButton;
  const couldFollowUp = !followUpButton.disabled;
  stickToBottom = true;
  activePanel = createRunPanel("");
  activePanel.ready = false;
  startButton.disabled = true;
  followUpButton.disabled = true;
  setStatus("正在开始", "running");
  try {
    const payload = await readJson(await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message,
        skill: skills.join(","),
        mcp: selectedMcps(),
        follow_up: followUp,
      }),
    }));
    activePanel.logFile = payload.log_file || "";
    activePanel.file.textContent = activePanel.logFile;
    activePanel.ready = true;
    const run = await readJson(await fetch("/api/run"));
    renderRun(run);
    watchRun();
  } catch (error) {
    if (activePanel) {
      activePanel.section.remove();
      activePanel = null;
    }
    setStatus(error.message, "error");
    startButton.disabled = false;
    followUpButton.disabled = !couldFollowUp;
  }
});

resetButton.addEventListener("click", async () => {
  try {
    await readJson(await fetch("/api/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    }));
    const run = await readJson(await fetch("/api/run"));
    renderRun(run);
  } catch (error) {
    setStatus(error.message, "error");
  }
});

settingsForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const provider = selectedProvider();
  if (!provider) return;
  saveButton.disabled = true;
  settingsNote.textContent = "正在保存…";
  try {
    const payload = await readJson(await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        provider: provider.id,
        permission: permissionSelect.value,
        max_rounds: Number(roundsInput.value),
        timeout: Number(timeoutInput.value),
      }),
    }));
    selectedId = provider.id;
    fillSettings(payload);
    settingsNote.textContent = "已保存到 web_settings.json";
  } catch (error) {
    settingsNote.textContent = error.message;
  } finally {
    saveButton.disabled = false;
  }
});

addDatabaseButton.addEventListener("click", () => {
  rememberDatabaseForm();
  databaseItems.push({ name: "", url: "" });
  databaseIndex = databaseItems.length - 1;
  databaseNote.textContent = "";
  renderDatabaseList();
  syncDatabaseForm();
  databaseName.focus();
});

removeDatabaseButton.addEventListener("click", () => {
  if (databaseIndex < 0) return;
  databaseItems.splice(databaseIndex, 1);
  databaseIndex = Math.min(databaseIndex, databaseItems.length - 1);
  databaseNote.textContent = "已从列表移除，保存后写入配置文件";
  renderDatabaseList();
  syncDatabaseForm();
});

databaseForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  rememberDatabaseForm();
  const current = databaseItems[databaseIndex];
  saveDatabaseButton.disabled = true;
  databaseNote.textContent = "正在保存…";
  try {
    const payload = await readJson(await fetch("/api/databases", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        active: current ? current.name : "",
        databases: databaseItems,
      }),
    }));
    fillDatabases(payload);
    databaseNote.textContent = "已保存到 databases.json";
  } catch (error) {
    databaseNote.textContent = error.message;
  } finally {
    saveDatabaseButton.disabled = false;
  }
});

testButton.addEventListener("click", async () => {
  const provider = selectedProvider();
  if (!provider) return;
  const testingId = provider.id;
  testButton.disabled = true;
  showProbe("busy", "正在测试连接…", provider.label + " · " + provider.base_url, "");
  try {
    const response = await fetch("/api/settings/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: testingId }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "请求失败");
    const latency = typeof payload.latency_ms === "number" ? "耗时 " + payload.latency_ms + " ms" : "";
    const state = payload.ok ? "ok" : "fail";
    probeState[testingId] = state;
    renderProviderList();
    if (selectedId !== testingId) return;
    if (payload.ok) showProbe("ok", "连接成功", latency, payload.reply || "");
    else showProbe("fail", "连接失败", [latency, payload.error].filter(Boolean).join(" · "), "");
  } catch (error) {
    probeState[testingId] = "fail";
    renderProviderList();
    if (selectedId !== testingId) return;
    showProbe("fail", "连接失败", error.message, "");
  } finally {
    if (selectedId === testingId) testButton.disabled = false;
  }
});

async function boot() {
  showView(location.hash.slice(1) || "task");
  try {
    const [payload, run, databases, skills, mcps] = await Promise.all([
      readJson(await fetch("/api/settings")),
      readJson(await fetch("/api/run")),
      readJson(await fetch("/api/databases")),
      readJson(await fetch("/api/skills")),
      readJson(await fetch("/api/mcp")),
    ]);
    fillSettings(payload);
    fillDatabases(databases);
    renderSkills(skills.skills || []);
    renderMcps(mcps.servers || []);
    renderRun(run);
    watchRun();
  } catch (error) {
    setStatus(error.message, "error");
  }
}

boot();
