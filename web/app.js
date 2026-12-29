"use strict";

// Small DOM helper. Texts from the game data always enter the page through textContent/createTextNode.
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "class") el.className = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (value === true) el.setAttribute(key, "");
    else if (value !== false && value != null) el.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child == null || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}
const $ = (id) => document.getElementById(id);

// Lists are redrawn after every click (e.g. ticking a quest). Which folding sections are open is remembered by a key,
// so they do not snap shut.
const openKeys = new Set();
function folding(key, summary, ...content) {
  return h("details", { open: openKeys.has(key), ontoggle: (e) => { e.target.open ? openKeys.add(key) : openKeys.delete(key); } },
    summary, ...content);
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Planner": "1" }, body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Error " + response.status);
  return data;
}

// Remembers small things per browser (selection, ticked packing list). If storage is missing everything still works.
const store = {
  get(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode or similar */ } },
};

const SECTION_TITLES = {
  keys: "Keys", bring: "Bring", find: "Find in raid",
  handin: "Obtain & hand in (no raid needed)", notes: "Weapons & gear",
};
const HIDDEN_LABELS = {
  locked: "prerequisites missing", done: "done", level: "level too low", blocked: "blocked by another quest",
  other_faction: "other faction", failed: "failed",
};

const app = {
  loadSeq: 0, // counts loadMap calls: a late answer of an older call must not overwrite a newer map
  page: "map", // "map" = quests and plan, "hideout" = hideout upgrades
  hideoutTracked: [], // stations whose next level the player is collecting items for (only for this run of the planner)
  hideoutPlan: null, // summed needs of those targets (also shown in the raid plan as "find in raid")
  search: "", state: null, maps: [], mapKey: null, view: null, selected: new Set(), plan: null, openPreds: new Set(), busy: false,
  route: null, order: null, spawn: null, extract: null, zoom: { z: 1, x: 0, y: 0 },
  mode: "plan", // "plan" = planning, "route" = route mode with the large map
  onTick: null, // called for every tick in route mode (progress bar)
};
const PALETTE = ["#e6b422", "#4fb3ff", "#ff6b6b", "#7ddc7d", "#c58bff", "#ff9f43", "#3dd6d0", "#f78fb3"];

// --- Start --------------------------------------------------------------------------------------------------

async function init() {
  $("btn-refresh").addEventListener("click", () => app.mapKey && loadMap(app.mapKey));
  $("btn-update").addEventListener("click", updateData);
  $("btn-settings").addEventListener("click", () => openSetup(false));
  $("setup-cancel").addEventListener("click", () => $("setup").close());
  $("setup-form").addEventListener("submit", saveSetup);
  $("f-logdir").addEventListener("change", checkLogDir);
  $("btn-update-check").addEventListener("click", checkUpdateNow);
  $("btn-prestige").addEventListener("click", resetQuests);
  let searchTimer = null;
  $("quest-search").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { app.search = e.target.value.trim(); if (app.view) renderQuests(); }, 200);
  });
  $("btn-hideout").addEventListener("click", openHideout);
  await refreshState();
  if (!app.state.configured) openSetup(true);
  app.hideoutTracked = loadHideoutTracked();
  await loadHideoutPlan();
  await loadMaps();
  const wanted = (location.hash.match(/^#map=([\w-]+)$/) || [])[1] || store.get("lastMap", null);
  if (wanted && app.maps.some((m) => m.key === wanted)) await loadMap(wanted);
  await coop.init(); // after the first map, so a room's plan can be applied to it
}

async function refreshState() {
  app.state = await api("/api/state");
  const cfg = app.state.config;
  $("version").textContent = app.state.version; // e.g. "v1.0.0 2026-12-22", or "dev" when run from the repository
  $("player").textContent = app.state.configured ? `${cfg.faction} · Level ${cfg.pmc_level} · ${cfg.mode.toUpperCase()}` : "";
  renderBanner();
}

function renderBanner() {
  const banner = $("banner");
  banner.replaceChildren();
  const { has_data, data, config, update } = app.state;
  const rows = [];
  if (update && update.available) {
    rows.push(h("div", { class: "banner-row" }, h("span", {}, `A new version is available: ${update.latest} (you have ${update.current}).`),
      h("button", { class: "primary", onclick: installUpdate }, "Update now")));
  }
  if (!has_data) {
    rows.push(h("div", { class: "banner-row" }, h("span", {}, "No game data yet. It is downloaded once from tarkov.dev (about 1 MB), after that everything runs offline."),
      h("button", { class: "primary", onclick: updateData }, "Download now")));
  } else if (data.mode !== config.mode) {
    rows.push(h("div", { class: "banner-row" }, h("span", {}, `The game data is for ${data.mode.toUpperCase()}, but you play ${config.mode.toUpperCase()}.`),
      h("button", { class: "primary", onclick: updateData }, "Update data")));
  } else if (!app.state.has_hideout) {
    rows.push(h("div", { class: "banner-row" }, h("span", {}, "New: hideout upgrades. They need a one-time data update (about 1 MB)."),
      h("button", { class: "primary", onclick: updateData }, "Update data")));
  }
  banner.append(...rows);
  banner.hidden = rows.length === 0;
}

async function installUpdate() {
  if (!confirm("Install the update now?\n\nThe planner closes and starts again by itself in a few seconds. Your settings and marks are kept.")) return;
  try {
    await api("/api/update-install", {});
    document.body.replaceChildren(h("p", { style: "padding:24px;font-size:18px" },
      "Updating … the planner restarts in a few seconds and opens in a new browser tab. You can close this tab."));
  } catch (error) {
    alert("Update failed.\n\n" + error.message);
  }
}

async function checkUpdateNow() {
  const out = $("f-update-info");
  out.textContent = "Checking …";
  try {
    const result = await api("/api/update-check", {});
    app.state.update = result.update;
    app.state.update_error = result.update_error;
    out.textContent = result.update_error ? result.update_error
      : result.update.dev ? "This is a development copy, there are no updates."
      : result.update.available ? `New version ${result.update.latest} available, see the banner at the top.`
      : `You have the newest version (${result.update.current}).`;
    renderBanner();
  } catch (error) {
    out.textContent = error.message;
  }
}

async function loadMaps() {
  app.maps = app.state.has_data ? await api("/api/maps") : [];
  const list = $("maps");
  list.replaceChildren(...app.maps.map((map) => h("li", {},
    h("button", { "data-key": map.key, onclick: () => { coop.pushMap(map.key); loadMap(map.key); } }, map.name))));
  if (app.mapKey) markCurrentMap();
}

function markCurrentMap() {
  for (const button of document.querySelectorAll("#maps button")) {
    button.setAttribute("aria-current", String(app.page !== "hideout" && button.dataset.key === app.mapKey));
  }
  $("btn-hideout").setAttribute("aria-current", String(app.page === "hideout"));
}

// --- Load a map (syncs with the log first) -------------------------------------------------------------------

// Choosing another map starts with nothing selected. Reloading the same map (re-sync, Done, update) keeps the selection.
async function loadMap(key) {
  leaveHideout(); // choosing a map (also by a teammate in a room) shows the quests again
  const sameMap = key === app.mapKey;
  const seq = ++app.loadSeq;
  app.mapKey = key;
  store.set("lastMap", key);
  markCurrentMap();
  $("quests").replaceChildren(h("p", { class: "muted" }, "Syncing with the quest log …"));
  let view;
  try {
    view = await api("/api/map/" + encodeURIComponent(key));
  } catch (error) {
    if (seq === app.loadSeq) $("quests").replaceChildren(h("p", { class: "error" }, error.message));
    return;
  }
  if (seq !== app.loadSeq) return; // another map was chosen meanwhile (e.g. by a teammate)
  app.view = view;
  const log = app.view.log;
  $("log-stand").textContent = log.found ? `Log status: ${log.stand_text || "–"} (${log.ms} ms)` : "Log status: no log folder found";
  const known = new Set([...app.view.active, ...app.view.available, ...app.view.gated, ...app.view.anywhere_active, ...app.view.anywhere_available].map((q) => q.id));
  app.selected = sameMap ? new Set([...app.selected].filter((id) => known.has(id))) : new Set();
  if (!sameMap) for (const kind of ["pack", "stops"]) store.set(`${kind}:${key}`, {}); // another map: ticks start fresh
  // Spawn and extract only count for the current run of the planner, like the ticked stops: after a restart they start empty.
  const stored = store.get("route:" + key, {});
  const saved = stored.session === app.state.session ? stored : {};
  app.spawn = saved.spawn || null;
  app.extract = saved.extract ?? null; // "" means deliberately no extract, null means not chosen yet
  coop.pushQuests(); // the log may have changed
  if (coop.hasPlan(key)) { await coop.applyPlan(key); return; } // the room's plan replaces the local selection
  renderQuests();
  await refreshRight();
}

// Reload map/route and items. A new selection discards the manual order.
async function refreshRight() {
  app.order = null;
  await Promise.all([loadPlan(), loadRoute()]);
}

// --- Quest list ---------------------------------------------------------------------------------------------

const STATE_LABELS = {
  active: "active", available: "available", done: "done", failed: "failed", locked: "prerequisites missing", level: "level too low",
  blocked: "blocked", other_faction: "other faction", gated: "story / trader progress",
};

// Search over all quests of every map and state. The usual actions work on the results as well.
async function renderSearch() {
  const text = app.search;
  const answer = await api("/api/search", { q: text });
  if (text !== app.search) return; // typed on meanwhile
  const nodes = [h("div", { class: "selbar" }, h("span", { class: app.selected.size ? "" : "muted" },
    app.selected.size ? `${app.selected.size} selected` : "Nothing selected"))];
  nodes.push(h("p", { class: "muted small" }, answer.total
    ? `${answer.total} quest(s) found` + (answer.total > answer.results.length ? `, the first ${answer.results.length} are shown` : "")
      + ". Only objectives on the chosen map are used for items and route."
    : "No quest found."));
  nodes.push(...answer.results.map((q) => questCard({ ...q, extra: q.map, state: STATE_LABELS[q.category] || q.category })));
  $("quests").replaceChildren(...nodes);
}

function renderQuests() {
  if (app.search) { renderSearch(); return; }
  const view = app.view;
  $("quests-title").textContent = "Quests · " + view.map.name;
  const root = $("quests");
  // Bar at the top of the list: stays visible while scrolling. The route is started from the plan on the right.
  const nodes = [h("div", { class: "selbar" },
    h("span", { class: app.selected.size ? "" : "muted" }, app.selected.size ? `${app.selected.size} selected` : "Nothing selected"))];
  if (!view.level_known) nodes.push(h("p", { class: "muted small" }, "PMC level unknown, the level filter is off (see Settings)."));

  const tab = store.get("questTab", "trader") === "story" ? "story" : "trader";
  nodes.push(h("div", { class: "tabs", role: "tablist" },
    ...[["trader", "Trader quests"], ["story", `Story line (${view.gated.length})`]].map(([key, label]) =>
      h("button", { role: "tab", "aria-selected": String(tab === key), onclick: () => { store.set("questTab", key); renderQuests(); } }, label))));
  if (tab === "story") {
    nodes.push(...storyTab(view));
    root.replaceChildren(...nodes);
    return;
  }

  const safeActive = view.active.filter(isSafeActive);
  nodes.push(sectionHead(`Active (${view.active.length})`, headActions(...selectButtons(
    view.active, "Select all active", "Deselect all active", safeActive,
    "Selects all surely active quests (from the log or set manually), without \"objectives done\" and without guessed ones"))));
  nodes.push(...questList(view.active, "No active quests on this map."));

  nodes.push(sectionHead(`Available, not accepted (${view.available.length})`, headActions(
    ...selectButtons(view.available, "Select all", "Deselect all"),
    h("button", { class: "small", disabled: !view.available.length, onclick: markAllDone,
      title: "Marks every quest in this list as done" }, "Mark all done"))));
  nodes.push(h("p", { class: "muted small" },
    "Prerequisites are done and your level fits, but the log has no \"accepted\" event for these quests. "
    + "They are either new quests or quests you finished before the oldest log file. The log cannot tell which. "
    + "Click Done on the ones you have finished and they disappear from this list."));
  nodes.push(...questList(view.available, "Nothing available."));

  if (view.gated.length) nodes.push(h("p", { class: "muted small" }, `${view.gated.length} more quests depend on story or trader progress, see the "Story line" tab.`));

  // Like in the game's quest list: a quest sits under its location, quests without one are "any location"
  const anywhereRows = [...view.anywhere_active, ...view.anywhere_available];
  if (anywhereRows.length) {
    const group = folding("any-location", h("summary", {}, `Any location (${anywhereRows.length})`),
      h("p", { class: "muted small" }, "Quests that the game does not tie to one map. Their objectives that fit this map are used for items and route. "
        + "You can also mark any other quest as \"any location\" in its ⋯ menu."),
      h("div", { class: "group-actions" }, ...selectButtons(anywhereRows, "Select all", "Deselect all")),
      ...questList(anywhereRows, ""));
    group.classList.add("group");
    nodes.push(group);
  }
  const hidden = Object.entries(view.hidden).filter(([, n]) => n > 0);
  if (hidden.length) nodes.push(h("p", { class: "hidden-note" }, "Hidden: " + hidden.map(([k, n]) => `${n}× ${HIDDEN_LABELS[k] || k}`).join(", ")));
  if (view.unknown_quests.length) nodes.push(h("p", { class: "hidden-note" }, `${view.unknown_quests.length} quest(s) from the log are unknown in the game data (e.g. brand new). They are not shown.`));
  root.replaceChildren(...nodes);
}

// Quests that need story or trader progress the log cannot show. The story characters' own quests (Taran, Voevoda,
// Mr. Kerman, Survivor, Radio station) are not part of the public game data, so they cannot be listed here.
function storyTab(view) {
  const nodes = [h("p", { class: "muted small" },
    "These quests need story progress (or a trader loyalty level) that the log cannot show, so they are most likely not offered to you yet. "
    + "If you can already accept one in the game, click Active (or Done if you finished it). "
    + "The quests of the story characters themselves (Taran, Voevoda, Mr. Kerman, Survivor, Radio station) are not in the public game data and cannot be shown.")];
  nodes.push(sectionHead(`Depends on story progress (${view.gated.length})`, headActions(...selectButtons(view.gated, "Select all", "Deselect all"))));
  nodes.push(...questList(view.gated, "Nothing on this map depends on story progress."));
  if (view.unknown_quests.length) nodes.push(h("p", { class: "hidden-note" }, `${view.unknown_quests.length} quest(s) from your log are unknown in the game data (e.g. brand new, or story quests). They are not shown.`));
  return nodes;
}

function isSafeActive(q) { return (q.source === "log" || q.source === "override") && !q.ready; }

// A "select all" / "deselect all" pair for one list. `selectable` can be a subset of `rows` (e.g. only the surely active).
function selectButtons(rows, selectLabel, deselectLabel, selectable = rows, title = "") {
  return [
    h("button", { class: "small", disabled: selectable.length === 0, title, onclick: () => {
      selectable.forEach((q) => app.selected.add(q.id));
      selectionChanged();
    } }, selectLabel),
    h("button", { class: "small", disabled: !rows.some((q) => app.selected.has(q.id)), onclick: () => {
      rows.forEach((q) => app.selected.delete(q.id));
      selectionChanged();
    } }, deselectLabel),
  ];
}
function headActions(...buttons) { return h("span", { class: "head-actions" }, ...buttons); }
function sectionHead(title, ...extra) { return h("div", { class: "section-head" }, h("h3", {}, title), ...extra); }
function questList(quests, emptyText) {
  return quests.length ? quests.map(questCard) : (emptyText ? [h("p", { class: "muted small" }, emptyText)] : []);
}

async function markAllDone() {
  const ids = app.view.available.map((q) => q.id);
  if (!ids.length) return;
  if (!confirm(`Mark all ${ids.length} listed quests as done?\n\nOnly do this if you have already finished them. You can undo single quests with ⋯ > Reset.`)) return;
  await api("/api/override-many", { quests: ids, state: "done" });
  await loadMap(app.mapKey);
}

// After a prestige the log files still tell the old story: ignore everything up to now and start with a clean quest list.
async function resetQuests() {
  if (!confirm("Forget all quest progress the log files and your manual marks show until now?\n\n"
    + "Use this right after a prestige. Quests you accept or finish from now on are tracked again. "
    + "Your hideout levels are kept.")) return;
  await api("/api/quests/reset", {});
  $("setup").close();
  coop.lastQuests = ""; // the room gets the new, empty status
  await loadMap(app.mapKey);
}

// One click on a quest action: send it to the server, then reload the list.
function quickAction(label, path, body, title) {
  return h("button", { class: "small", title: title || "", onclick: async () => { await api(path, body); await loadMap(app.mapKey); } }, label);
}

function questCard(q) {
  const badges = [];
  badges.push(...coop.badges(q.id));
  if (q.state) badges.push(h("span", { class: "badge" + (q.category === "done" ? " ready" : "") }, q.state));
  if (q.ready) badges.push(h("span", { class: "badge ready" }, "Objectives done"));
  if (q.source === "override") badges.push(h("span", { class: "badge manual" }, "manual"));
  if (q.source === "inferred") badges.push(h("span", { class: "badge guess", title: "Derived from a follow-up quest" }, "probably accepted"));
  if (q.any_location === "manual") badges.push(h("span", { class: "badge manual", title: "You marked this quest as any location" }, "any location"));
  if (q.gate) badges.push(h("span", { class: "badge guess", title: "Needs " + q.gate }, q.gate.startsWith("trader") ? "trader level" : "story progress"));
  else if (q.trader_hint) badges.push(h("span", { class: "badge", title: "Trader level required, not checked" }, "Trader level"));

  const checkbox = h("input", { type: "checkbox", "aria-label": q.name, checked: app.selected.has(q.id),
    onchange: (e) => { e.target.checked ? app.selected.add(q.id) : app.selected.delete(q.id); selectionChanged(); } });
  const setState = (label, state, title) => quickAction(label, "/api/override", { quest: q.id, state }, title);
  const actions = h("div", { class: "quest-actions", hidden: !openKeys.has("actions:" + q.id) },
    setState("Done", "done"), setState("Active", "active"), setState("Objectives done", "ready", "All objectives finished, only the hand-in is left"),
    q.override ? setState("Reset (log decides)", "clear") : null,
    q.any_location === "manual" ? quickAction("Remove any-location mark", "/api/anywhere", { quest: q.id, value: false }) : null,
    q.any_location === null ? quickAction("Mark as any location", "/api/anywhere", { quest: q.id, value: true },
      "Show this quest on every map and count all its objectives") : null,
    q.has_preds ? h("button", { class: "small", onclick: () => togglePreds(q.id) }, "Show prerequisites") : null,
    q.wiki ? h("a", { href: q.wiki, target: "_blank", rel: "noopener noreferrer" }, "Wiki") : null);
  const info = h("div", { class: "preds", hidden: true });
  const toggleInfo = async () => {
    info.hidden = !info.hidden;
    if (info.hidden || info.childNodes.length) return;
    info.replaceChildren(h("span", { class: "muted" }, "Loading …"));
    try {
      const data = await api(`/api/quest/${encodeURIComponent(q.id)}/info`);
      info.replaceChildren(h("strong", {}, "What to do"), h("ul", { class: "objectives" }, data.objectives.map((o) =>
        h("li", {}, o.text + (o.optional ? " (optional)" : "") + (o.maps.length ? ` [${o.maps.join(", ")}]` : "")))));
    } catch (error) {
      info.replaceChildren(h("span", { class: "error" }, error.message));
    }
  };
  actions.prepend(h("button", { class: "small", onclick: toggleInfo }, "What to do"));
  const preds = h("div", { class: "preds", id: "preds-" + q.id, hidden: !app.openPreds.has(q.id) });
  if (app.openPreds.has(q.id)) fillPreds(q.id, preds);

  return h("div", { class: "quest" },
    h("div", { class: "quest-row" }, checkbox,
      h("span", { class: "quest-name" }, h("span", { class: "title" }, q.name),
        h("span", { class: "meta" }, (q.level > 0 ? `${q.trader} · Lvl ${q.level}` : q.trader) + (q.extra ? ` · ${q.extra}` : ""))),
      badges,
      // In the "available" list the most common action gets its own button: "I already finished this"
      q.category === "available" ? quickAction("Done", "/api/override", { quest: q.id, state: "done" }, "I already finished this quest") : null,
      h("button", { class: "small ghost", "aria-label": "Actions", onclick: () => {
        actions.hidden = !actions.hidden;
        actions.hidden ? openKeys.delete("actions:" + q.id) : openKeys.add("actions:" + q.id);
      } }, "⋯")),
    actions, info, preds);
}

// --- Prerequisites (only on request) -------------------------------------------------------------------------

async function togglePreds(id) {
  const box = $("preds-" + id);
  if (app.openPreds.has(id)) { app.openPreds.delete(id); box.hidden = true; return; }
  app.openPreds.add(id);
  box.hidden = false;
  await fillPreds(id, box);
}

async function fillPreds(id, box) {
  box.replaceChildren(h("span", { class: "muted" }, "Loading prerequisites …"));
  const data = await api(`/api/quest/${encodeURIComponent(id)}/predecessors`);
  const stateText = (p) => ({ active: "accepted", done: "done", failed: "failed", available: "available", locked: "locked" }[p.category] || p.category);
  box.replaceChildren(
    h("strong", {}, `Prerequisites (${data.predecessors.length})`),
    h("ul", {}, data.predecessors.map((p) => h("li", {}, `${p.name} – ${stateText(p)}${p.source === "inferred" ? " (derived)" : p.source === "override" ? " (manual)" : ""}`))),
    h("div", { class: "quest-actions" },
      h("button", { class: "small", onclick: async () => { await api("/api/predecessors/mark", { quest: id }); await loadMap(app.mapKey); } }, "Mark all prerequisites as done"),
      data.bulk_marked ? h("button", { class: "small", onclick: async () => { await api("/api/predecessors/unmark", { quest: id }); await loadMap(app.mapKey); } }, `Undo these marks (${data.bulk_marked})`) : null));
}

// --- Planung rechts -----------------------------------------------------------------------------------------

function selectionChanged() {
  renderQuests();
  refreshRight();
  coop.pushPlan();
}

async function loadPlan() {
  const box = $("result");
  if (!app.selected.size) {
    app.plan = null;
    box.replaceChildren(h("p", { class: "muted" }, "Tick quests to see the map, route, items and packing list here."));
    return;
  }
  try {
    app.plan = await api("/api/plan", { map: app.mapKey, quests: [...app.selected] });
  } catch (error) {
    box.replaceChildren(h("p", { class: "error" }, error.message));
    return;
  }
  renderPlan();
}

function needLine(need) {
  const label = need.alts.length
    ? folding("need:" + need.label, h("summary", {}, need.label), h("ul", {}, need.alts.map((name) => h("li", {}, name))))
    : need.label;
  return h("div", { class: "need" }, need.count > 1 ? h("span", { class: "count" }, need.count + "× ") : null, label,
    need.fir ? h("span", { class: "fir" }, "FiR") : null, need.optional ? h("span", { class: "muted" }, " (optional)") : null);
}

function renderPlan() {
  const plan = app.plan;
  const packChecked = loadTicks("pack");
  const nodes = [];
  if (plan.access.length) {
    nodes.push(h("div", { class: "card" }, h("h3", {}, "Map access"), plan.access.map(needLine)));
  }
  for (const quest of plan.quests) {
    const card = h("div", { class: "card" }, h("h3", {}, quest.name, " ", coop.badges(quest.id)));
    let any = false;
    for (const [section, title] of Object.entries(SECTION_TITLES)) {
      const needs = quest.needs[section];
      if (!needs.length) continue;
      any = true;
      card.append(h("div", { class: "need-title" }, title));
      card.append(...needs.map((n) => section === "notes" && n.text ? h("div", { class: "need" }, n.text) : needLine(n)));
    }
    if (!any) card.append(h("p", { class: "muted small" }, "No items needed."));
    card.append(folding("objectives:" + quest.id, h("summary", { class: "muted small" }, "Objectives"),
      h("ul", { class: "objectives" }, quest.objectives.map((o) =>
        h("li", { class: o.here ? "" : "elsewhere", title: o.here ? "" : "Other location" }, o.text + (o.optional ? " (optional)" : ""))))));
    nodes.push(card);
  }
  if (app.hideoutPlan && app.hideoutPlan.find.length) { // items for the planned hideout upgrades that can only be found in a raid
    nodes.push(h("div", { class: "card" }, h("h3", {}, "Hideout upgrades: find in raid"),
      app.hideoutPlan.find.map((row) => h("div", { class: "need" }, h("span", { class: "count" }, row.count + "× "), row.name, h("span", { class: "fir" }, "FiR")))));
  }
  const rows = plan.packing.map((row) => {
    const done = packChecked.has(row.key);
    const label = row.alts.length ? folding("pack:" + row.key, h("summary", {}, row.label), h("ul", {}, row.alts.map((n) => h("li", {}, n)))) : row.label;
    return h("li", {}, h("label", {},
      h("input", { type: "checkbox", checked: done, onchange: (e) => {
        e.target.checked ? packChecked.add(row.key) : packChecked.delete(row.key);
        saveTicks("pack", packChecked);
        e.target.closest("li").querySelector(".what").classList.toggle("done", e.target.checked);
      } }),
      h("span", { class: "what" + (done ? " done" : "") },
        h("span", { class: "count" }, `${row.count}× `), label, row.fir ? h("span", { class: "fir" }, "FiR") : null,
        h("span", { class: "for" }, `${SECTION_TITLES[row.section].split(" (")[0]} · ${row.quests.join(", ")}`))));
  });
  nodes.push(h("div", { class: "card" }, h("h3", {}, "Packing list"),
    rows.length ? h("ul", { class: "pack" }, rows) : h("p", { class: "muted small" }, "Nothing to bring for this selection.")));
  $("result").replaceChildren(...nodes);
}

// --- Hideout upgrades ---------------------------------------------------------------------------------------
// The goal is everything on max, one level after the other, so each station only shows its NEXT level. The logs do not know
// the hideout levels: the player confirms every finished level with "Level N built". "Collect" marks the stations the player is
// gathering items for right now; the server sums the next level of exactly those. Personal, never shared in co-op.

function loadHideoutTracked() { // only for the current run of the planner, like the ticked stops
  const saved = store.get("hideout:tracked", {});
  return saved.session === app.state.session && Array.isArray(saved.ids) ? saved.ids : [];
}

function saveHideoutTracked() { store.set("hideout:tracked", { session: app.state.session, ids: app.hideoutTracked }); }

async function loadHideoutPlan() {
  app.hideoutPlan = null;
  if (!app.state.has_hideout || !app.hideoutTracked.length) return;
  try { app.hideoutPlan = await api("/api/hideout/plan", { next: app.hideoutTracked }); } catch { /* data missing: nothing to show */ }
}

async function openHideout() {
  app.page = "hideout";
  document.body.classList.add("on-hideout");
  markCurrentMap();
  await renderHideout();
}

function leaveHideout() {
  if (app.page !== "hideout") return;
  app.page = "map";
  document.body.classList.remove("on-hideout");
  markCurrentMap();
}

function duration(seconds) {
  const hours = Math.round(seconds / 3600);
  if (hours >= 48) return `${Math.floor(hours / 24)} d` + (hours % 24 ? ` ${hours % 24} h` : "");
  return hours >= 1 ? `${hours} h` : `${Math.max(1, Math.round(seconds / 60))} min`;
}

async function setStationLevel(id, level, built) {
  if (built) { // the collected level is done, so the station is no longer on the collect list
    app.hideoutTracked = app.hideoutTracked.filter((x) => x !== id);
    saveHideoutTracked();
  }
  await api("/api/hideout/level", { station: id, level });
  await renderHideout();
}

function itemLines(rows) {
  return rows.map((r) => h("li", {}, h("span", { class: "count" }, r.count + "× "), r.name, r.fir ? h("span", { class: "fir" }, "FiR") : null));
}

function stationCard(s) {
  const next = s.next;
  const tracked = app.hideoutTracked.includes(s.id);
  const head = h("div", { class: "station-head" },
    h("span", { class: "name" }, s.name),
    h("span", { class: "hlevel", title: "Current level / highest level" }, `${s.level}/${s.max}`),
    h("button", { class: "small", "aria-label": "Lower level of " + s.name, title: "Set the level one lower", disabled: s.level === 0,
      onclick: () => setStationLevel(s.id, s.level - 1, false) }, "−"),
    next ? h("button", { class: "small primary", title: "Click when this level is built in your hideout",
      onclick: () => setStationLevel(s.id, s.level + 1, true) }, `Level ${next.level} built ✓`) : h("span", { class: "muted small" }, "max"));
  if (!next) return h("div", { class: "station" }, head);
  return h("div", { class: "station" + (s.blocked ? " blocked" : "") + (tracked ? " planned" : "") }, head,
    h("div", { class: "muted small" }, `Next: level ${next.level} · build time ${duration(next.time)}`),
    next.items.length ? h("ul", { class: "need-list" }, itemLines(next.items)) : h("p", { class: "muted small" }, "No items needed."),
    next.stations.map((r) => h("div", { class: "prereq " + (r.met ? "ok" : "bad"), title: r.met ? "built" : "build this first" },
      `${r.met ? "✓" : "✗"} ${r.name} level ${r.level}`)),
    next.traders.map((r) => h("div", { class: "muted small" }, `Trader ${r.name} level ${r.level} (not checked)`)),
    next.skills.map((r) => h("div", { class: "muted small" }, `Skill ${r.name} level ${r.level} (not checked)`)),
    h("label", { class: "check small" },
      h("input", { type: "checkbox", checked: tracked, onchange: async (e) => {
        app.hideoutTracked = app.hideoutTracked.filter((x) => x !== s.id);
        if (e.target.checked) app.hideoutTracked.push(s.id);
        saveHideoutTracked();
        await renderHideout();
      } }), " Collect the items for this level"));
}

function hideoutResult(plan) {
  if (!plan || !plan.upgrades.length) {
    return [h("p", { class: "muted" }, "Tick \"Collect the items for this level\" on the stations you are working on. What they need is summed up here.")];
  }
  const cards = [h("div", { class: "card" }, h("h3", {}, "Collecting for"),
    h("ul", {}, plan.upgrades.map((u) => h("li", {}, `${u.name}: level ${u.to} (${duration(u.time)})`))))];
  if (plan.find.length) cards.push(h("div", { class: "card" }, h("h3", {}, "Find in raid"), h("ul", { class: "need-list" }, itemLines(plan.find))));
  if (plan.other.length) cards.push(h("div", { class: "card" }, h("h3", {}, "Buy, barter or any origin"), h("ul", { class: "need-list" }, itemLines(plan.other))));
  const before = [
    ...plan.stations.map((r) => h("li", { class: r.status === "plan" ? "prereq ok" : "prereq bad" },
      `${r.name} level ${r.level} for ${r.for.join(", ")} ` + (r.status === "plan" ? "(also on this list)" : "(build it first)"))),
    ...plan.traders.map((r) => h("li", { class: "muted" }, `Trader ${r.name} level ${r.level} for ${r.for.join(", ")} (not checked)`)),
    ...plan.skills.map((r) => h("li", { class: "muted" }, `Skill ${r.name} level ${r.level} for ${r.for.join(", ")} (not checked)`)),
  ];
  if (before.length) cards.push(h("div", { class: "card" }, h("h3", {}, "Requirements"), h("ul", {}, before)));
  return cards;
}

async function renderHideout() {
  const root = $("hideout-page");
  if (!app.state.has_hideout) {
    root.replaceChildren(h("h2", {}, "Hideout upgrades"),
      h("p", { class: "muted" }, "The game data on this PC has no hideout part yet. One data update (about 1 MB) adds it."),
      h("button", { class: "primary", onclick: updateData }, "Update data"));
    return;
  }
  let view;
  try {
    view = await api("/api/hideout");
  } catch (error) {
    root.replaceChildren(h("p", { class: "error" }, error.message));
    return;
  }
  const open = new Set(view.stations.filter((s) => s.next).map((s) => s.id));
  app.hideoutTracked = app.hideoutTracked.filter((id) => open.has(id)); // a station at max has nothing left to collect
  saveHideoutTracked();
  await loadHideoutPlan();
  // one flat list: h() only flattens one level, a nested list would be printed as text
  const group = (title, rows) => rows.length ? [h("div", { class: "need-title" }, `${title} (${rows.length})`), ...rows.map((s) => stationCard(s))] : [];
  root.replaceChildren(h("div", { class: "hideout-grid" },
    h("div", {},
      h("h2", {}, "Hideout upgrades"),
      h("p", { class: "muted small" }, "The planner assumes you want everything on max and shows the next level of each station. "
        + "The game does not log your hideout, so click \"Level N built\" when you have built it."),
      group("Ready to build", view.stations.filter((s) => s.next && !s.blocked)),
      group("Waiting for another station", view.stations.filter((s) => s.next && s.blocked)),
      group("At max level", view.stations.filter((s) => !s.next))),
    h("div", {}, h("h2", {}, "Collecting"), hideoutResult(app.hideoutPlan))));
  if (app.plan) renderPlan(); // the raid plan lists the "find in raid" items too
  if (app.mode === "route" && app.route) renderRoute();
}

// --- Map & route --------------------------------------------------------------------------------------------

function routeBody() {
  return { map: app.mapKey, quests: [...app.selected], spawn: app.spawn, extract: app.extract, order: app.order };
}

async function loadRoute() {
  const box = $("route");
  if (!app.selected.size) {
    app.route = null;
    box.replaceChildren();
    if (app.mode === "route") stopRoute();
    return;
  }
  try {
    app.route = await api("/api/route", routeBody());
  } catch (error) {
    box.replaceChildren(h("p", { class: "error" }, error.message));
    return;
  }
  renderRoute();
}

function routeSettingsChanged() {
  store.set("route:" + app.mapKey, { spawn: app.spawn, extract: app.extract, session: app.state.session });
  app.order = null; // new start or exit: the order is recalculated
  loadRoute();
  coop.pushPlan();
}

// Ticked stops and packing list only count for the current log status (after a new raid they start empty) and for the
// current run of the planner (after a restart they start empty too).
// In a co-op room the ticked stops belong to the room (shared by everyone); the packing list stays personal.
function loadTicks(kind) {
  if (kind === "stops" && coop.active()) return coop.ticks(app.mapKey);
  const saved = store.get(`${kind}:${app.mapKey}`, {});
  return new Set(saved.stand === app.view.log.stand && saved.session === app.state.session ? saved.keys : []);
}
function saveTicks(kind, checked) {
  if (kind === "stops" && coop.active()) return; // sent to the room by the tick box
  store.set(`${kind}:${app.mapKey}`, { stand: app.view.log.stand, session: app.state.session, keys: [...checked] });
}

function pin(point, cls, text, title, color, stopId) {
  return h("span", {
    class: `pin ${cls}${point.outside ? " outside" : ""}`, title, "data-stop": stopId,
    style: `left:${point.u * 100}%;top:${point.v * 100}%` + (color ? `;background:${color}` : ""),
  }, text);
}

function linesOverlay(path) {
  if (path.length < 2) return null;
  const holder = document.createElement("div");
  // Only numbers from the server, so this is harmless.
  const points = path.map((p) => `${Number(p.u).toFixed(4)},${Number(p.v).toFixed(4)}`).join(" ");
  holder.innerHTML = `<svg class="lines" viewBox="0 0 1 1" preserveAspectRatio="none"><polyline class="shadow" points="${points}"/><polyline points="${points}"/></svg>`;
  return holder.firstChild;
}

// Building blocks of the route view. Used in the planning view (small preview) and in route mode (large).
function routeParts(r, large) {
  const spawn = r.spawn_areas.find((a) => a.key === r.spawn);
  const extract = r.extracts.find((x) => x.id === r.extract);

  const spawnSelect = h("select", { onchange: (e) => { app.spawn = e.target.value || null; routeSettingsChanged(); } },
    h("option", { value: "" }, "automatic"),
    r.spawn_areas.map((a) => h("option", { value: a.key, selected: a.key === r.spawn }, `${a.label} (${a.count} spawns)`)));
  const extractSelect = h("select", { onchange: (e) => { app.extract = e.target.value; routeSettingsChanged(); } },
    h("option", { value: "" }, "none chosen"),
    r.extracts.map((x) => h("option", { value: x.id, selected: x.id === r.extract }, x.label + (x.warn ? " ⚠" : ""))));
  const controls = h("div", { class: "route-controls" },
    h("label", {}, "Spawn area", spawnSelect), h("label", {}, "Extract", extractSelect),
    app.order ? h("button", { class: "small", onclick: () => { app.order = null; loadRoute(); coop.pushPlan(); } }, "Recalculate order") : null);

  const pins = [];
  if (spawn) pins.push(pin(spawn, "spawn", "S", "Spawn: " + spawn.label));
  for (const stop of r.stops) {
    stop.points.forEach((p, i) => pins.push(pin(p, i === 0 ? "" : "alt", i === 0 ? stop.n : "", stop.text, PALETTE[stop.color], stop.id)));
  }
  // BTR objectives: a marker where they are, but no number and no part of the route line
  for (const goal of r.unplaced.filter((g) => g.btr)) {
    goal.points.forEach((p) => pins.push(pin(p, "btr", "B", "BTR: " + goal.text + " (" + goal.quest_name + ")", PALETTE[goal.color], goal.id)));
  }
  if (extract) {
    pins.push(pin(extract, "extract", "E", "Extract: " + extract.label));
    extract.switch_points.forEach((p) => pins.push(pin(p, "switch", "", "Switch: " + p.name)));
  }
  const path = [spawn, ...r.stops.map((s) => s.visit), extract].filter(Boolean);
  const mapBox = h("div", { class: "mapbox", style: `aspect-ratio:${r.geo.aspect}` },
    r.geo.image ? h("img", { src: r.geo.image, alt: "Map" }) : h("div", { class: "grid" }), linesOverlay(path), pins);
  const view = h("div", { class: "mapview", style: `--aspect:${r.geo.aspect}` }, mapBox, h("div", { class: "map-tools" },
    h("button", { class: "small", title: "Zoom in", onclick: () => zoomBy(mapBox, view, 1.5) }, "+"),
    h("button", { class: "small", title: "Zoom out", onclick: () => zoomBy(mapBox, view, 1 / 1.5) }, "−"),
    h("button", { class: "small", title: "Reset view", onclick: () => { app.zoom = { z: 1, x: 0, y: 0 }; applyZoom(mapBox, view); } }, "⟲")));
  enableMapGestures(mapBox, view);
  view.refit = () => applyZoom(mapBox, view); // call after attaching, only then does the map have a size

  const info = h("div", { class: "extract-info" });
  if (extract) {
    info.append(...[h("strong", {}, "Extract: " + extract.label),
      extract.required_by.length ? h("div", { class: "muted small" }, "Required by: " + extract.required_by.join(", ")) : null, // append(null) would print "null"
      h("ul", {}, (extract.conditions.length ? extract.conditions
        : ["No special condition in the data (flare requirements are not recorded there)"]).map((c) => h("li", {}, c)))].filter(Boolean));
  } else {
    info.append(h("span", { class: "muted" }, "Choose an extract to see its conditions here."));
  }

  // Stops and goals without a location, each with a checkbox (valid until the next log entry)
  const done = loadTicks("stops");
  const tickBox = (id) => h("input", { type: "checkbox", "aria-label": "Done", checked: done.has(id), onchange: (e) => {
    e.target.checked ? done.add(id) : done.delete(id);
    saveTicks("stops", done);
    if (coop.active()) coop.setTick(app.mapKey, id, e.target.checked);
    e.target.closest("li").classList.toggle("done", e.target.checked);
    if (app.onTick) app.onTick(done);
  } });
  const dropStop = (event, targetId) => {
    event.preventDefault();
    const ids = r.stops.map((s) => s.id).filter((id) => id !== app.dragId);
    const rect = event.currentTarget.getBoundingClientRect();
    const after = event.clientY > rect.top + rect.height / 2;
    ids.splice(ids.indexOf(targetId) + (after ? 1 : 0), 0, app.dragId);
    app.order = ids;
    loadRoute();
    coop.pushPlan();
  };
  const focusStop = (stop) => { // in route mode: zoom to the stop
    const vw = view.clientWidth, vh = view.clientHeight;
    app.zoom = { z: 3, x: vw / 2 - stop.visit.u * vw * 3, y: vh / 2 - stop.visit.v * vh * 3 };
    applyZoom(mapBox, view);
  };
  const list = h("ul", { class: "stops" }, r.stops.map((stop) => h("li", {
    draggable: "true", "data-id": stop.id, class: done.has(stop.id) ? "done" : "",
    ondragstart: (e) => { app.dragId = stop.id; e.dataTransfer.setData("text/plain", stop.id); e.dataTransfer.effectAllowed = "move"; },
    ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("dragover"); },
    ondragleave: (e) => e.currentTarget.classList.remove("dragover"),
    ondrop: (e) => dropStop(e, stop.id),
    onmouseenter: () => highlight(stop.id, true), onmouseleave: () => highlight(stop.id, false),
  },
  h("span", { class: "handle", title: "Drag to reorder" }, "⋮⋮"),
  h("span", { class: "num", style: `background:${PALETTE[stop.color]}`, title: large ? "Show on the map" : "",
    onclick: large ? () => focusStop(stop) : null }, stop.n),
  h("label", { class: "txt" }, stop.text + (stop.optional ? " (optional)" : ""), h("span", { class: "q" }, stop.quest_name)),
  tickBox(stop.id))));
  const unplaced = h("ul", { class: "stops" }, r.unplaced.map((goal) => h("li", { "data-id": goal.id, class: done.has(goal.id) ? "done" : "" },
    h("span", { class: "num", style: `background:${PALETTE[goal.color]};opacity:.55`,
      title: goal.btr ? "BTR: it drives around, the marker on the map shows roughly where" : "No location" }, goal.btr ? "B" : "–"),
    h("label", { class: "txt" }, goal.text + (goal.optional ? " (optional)" : ""), h("span", { class: "q" }, goal.quest_name)),
    tickBox(goal.id))));
  const summary = `${r.stops.length} stops · about ${r.length_m} m` + (app.order ? " · manual order" : " · automatic (optimised)");
  return { controls, view, info, list, unplaced, done, summary, hasUnplaced: r.unplaced.length > 0 };
}

function renderRoute() {
  if (app.mode === "route" && app.route && app.route.geo.available) renderRouteMode();
  else renderRouteCard();
}

// Preview in the planning view: small map, selection and list. "Start route" opens route mode.
function renderRouteCard() {
  const box = $("route");
  const r = app.route;
  if (!r.geo.available) {
    box.replaceChildren(h("div", { class: "card" }, h("h3", {}, "Map"),
      h("p", { class: "muted" }, "Map data is missing. It is loaded with \"Update data\" (once, about 1 MB)."),
      h("button", { class: "primary", onclick: updateData }, "Load map data")));
    return;
  }
  const p = routeParts(r, false);
  box.replaceChildren(h("div", { class: "card" },
    h("div", { class: "section-head" }, h("h3", {}, "Map & route"),
      h("span", { class: "head-actions" },
        h("button", { class: "small", onclick: exportHtml, title: "Standalone HTML file for a second monitor" }, "Export"),
        coop.startButton())),
    p.controls, p.view, p.info, h("div", { class: "muted small" }, p.summary),
    r.stops.length ? p.list : h("p", { class: "muted small" }, "None of the selected goals has a position on this map."),
    p.hasUnplaced ? h("div", { class: "need-title" }, "No fixed location (not in the route)") : null,
    p.hasUnplaced ? p.unplaced : null));
  p.view.refit();
  coop.updateStartButton();
}

// Route mode: large map, next to it the stops with checkboxes, extract info and the packing list.
async function startRoute() {
  if (!app.selected.size) return;
  if (!app.route) await loadRoute();
  if (!app.route || !app.route.geo.available) {
    alert("Map data is missing. Please run \"Update data\" first.");
    return;
  }
  app.mode = "route";
  app.zoom = { z: 1, x: 0, y: 0 };
  renderRoute();
}

function stopRoute() {
  app.mode = "plan";
  app.onTick = null;
  app.zoom = { z: 1, x: 0, y: 0 };
  $("routemode").hidden = true;
  document.body.classList.remove("noscroll");
  if (app.route) renderRouteCard();
  coop.syncMap(); // a teammate may have chosen another map while this player was in route mode
}

// "End route": the raid is over. Forget the whole plan (selection, spawn, extract, order, ticks, in a room for everyone) and read the log
// again, so quests finished in the raid show up as done and nothing stays selected.
async function endRoute() {
  const key = app.mapKey;
  stopRoute();
  app.selected = new Set();
  app.route = null; app.order = null; app.spawn = null; app.extract = null; app.plan = null;
  store.set("route:" + key, {});
  for (const kind of ["pack", "stops"]) store.set(`${kind}:${key}`, {});
  coop.clearTicks(key);
  coop.pushPlan(); // an empty selection removes the shared plan
  await loadMap(key);
}

// Route mode: the quests in this plan. A click opens its objectives and the guide images of the Tarkov wiki
// (map, "Spot 1" ...) as a visual help; a click on an image shows it large.
const wikiCache = new Map(); // quest id -> answer of /api/wiki (or {error})

// Route mode: the found-in-raid items of the hideout upgrades the player collects for. Folded by default, so it takes no space.
function hideoutPanel() {
  const plan = app.hideoutPlan;
  if (!plan || !plan.find.length) return null;
  return h("div", { class: "rm-quests" },
    folding("rm:hideout", h("summary", { class: "need-title" }, `Hideout: find in raid (${plan.find.length})`),
      h("ul", { class: "need-list" }, itemLines(plan.find)),
      h("p", { class: "muted small" }, "For: " + plan.upgrades.map((u) => `${u.name} level ${u.to}`).join(", "))));
}

function questsPanel() {
  if (!app.plan || !app.plan.quests.length) return null;
  const entries = app.plan.quests.map((q) => {
    const key = "qd:" + q.id;
    const detail = h("div", { class: "qdetail", hidden: !openKeys.has(key) });
    const toggle = () => {
      detail.hidden = !detail.hidden;
      detail.hidden ? openKeys.delete(key) : openKeys.add(key);
      if (!detail.hidden) fillQuestDetail(q, detail);
    };
    if (!detail.hidden) fillQuestDetail(q, detail);
    return h("li", { class: "qitem" },
      h("button", { class: "qrow", "aria-expanded": String(!detail.hidden), onclick: toggle },
        h("span", { class: "title" }, q.name), h("span", { class: "meta" }, q.trader)),
      detail);
  });
  return h("div", { class: "rm-quests" }, h("div", { class: "need-title" }, `Quests (${entries.length})`),
    h("p", { class: "muted small" }, "Click a quest for its objectives and the wiki guide images."), h("ul", { class: "qlist" }, entries));
}

async function fillQuestDetail(q, box) {
  const objectives = h("ul", { class: "objectives" }, q.objectives.map((o) =>
    h("li", { class: o.here ? "" : "elsewhere", title: o.here ? "" : "Other location" }, o.text + (o.optional ? " (optional)" : ""))));
  const gallery = h("div", { class: "gallery" });
  box.replaceChildren(...[objectives, q.wiki ? h("a", { href: q.wiki, target: "_blank", rel: "noopener noreferrer" }, "Open the wiki page") : null, gallery].filter(Boolean));
  let answer = wikiCache.get(q.id);
  if (!answer) {
    gallery.append(h("p", { class: "muted small" }, "Loading guide images from the wiki …"));
    try {
      answer = await api("/api/wiki", { quest: q.id });
    } catch (error) {
      answer = { error: error.message };
    }
    wikiCache.set(q.id, answer);
  }
  if (answer.error) gallery.replaceChildren(h("p", { class: "muted small" }, "No guide images: " + answer.error));
  else if (!answer.images.length) gallery.replaceChildren(h("p", { class: "muted small" }, "The wiki page has no guide images."));
  else gallery.replaceChildren(...answer.images.map((image) => h("figure", {},
    h("img", { src: image.url, alt: image.label, loading: "lazy", onclick: () => showLarge(image) }), h("figcaption", {}, image.label))));
}

function showLarge(image) {
  const dialog = h("dialog", { class: "lightbox", onclick: () => dialog.close(), onclose: () => dialog.remove() },
    h("img", { src: image.full, alt: image.label }), h("div", { class: "muted small" }, image.label + " · click to close"));
  document.body.append(dialog);
  dialog.showModal();
}

function renderRouteMode() {
  const root = $("routemode");
  const r = app.route;
  const p = routeParts(r, true);
  const total = r.stops.length + r.unplaced.length;
  const bar = h("i", {});
  const count = h("span", { class: "muted small" });
  const updateProgress = (done) => {
    const finished = [...r.stops, ...r.unplaced].filter((s) => done.has(s.id)).length;
    bar.style.width = total ? `${(finished / total) * 100}%` : "0%";
    count.textContent = `${finished} of ${total} done`;
  };
  app.onTick = updateProgress;
  updateProgress(p.done);

  const side = h("aside", { class: "rm-side" },
    h("div", { class: "rm-head" },
      h("button", { class: "ghost", onclick: stopRoute, title: "Back to planning (Esc)" }, "← Planning"),
      h("strong", {}, app.view.map.name), h("span", { class: "spacer" }),
      h("button", { class: "small", onclick: endRoute, title: "Raid finished: clear the plan and read the log again" }, "End route"),
      h("button", { class: "small", onclick: exportHtml, title: "Standalone HTML file for a second monitor" }, "Export")),
    h("div", { class: "rm-scroll" },
      h("div", { class: "progress" }, h("div", { class: "bar" }, bar), count),
      p.controls, p.info,
      h("div", { class: "muted small" }, p.summary),
      r.stops.length ? p.list : h("p", { class: "muted small" }, "None of the selected goals has a position on this map."),
      p.hasUnplaced ? h("div", { class: "need-title" }, "No fixed location (not in the route)") : null,
      p.hasUnplaced ? p.unplaced : null,
      hideoutPanel(),
      questsPanel()));
  const top = document.querySelector(".topbar").offsetHeight;
  root.style.setProperty("--top", top + "px");
  root.replaceChildren(h("div", { class: "rm-map" }, p.view), side);
  root.hidden = false;
  document.body.classList.add("noscroll");
  p.view.refit();
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && app.mode === "route" && !document.querySelector("dialog[open]")) stopRoute();
});

function highlight(stopId, on) {
  for (const el of document.querySelectorAll(`.pin[data-stop="${CSS.escape(stopId)}"]`)) el.classList.toggle("hl", on);
}

// Zoom with the mouse wheel, pan by dragging. The pins keep their size through --inv.
function applyZoom(box, view) {
  const { z } = app.zoom;
  const vw = view.clientWidth, vh = view.clientHeight;
  app.zoom.x = Math.min(0, Math.max(vw - vw * z, app.zoom.x));
  app.zoom.y = Math.min(0, Math.max(vh - vh * z, app.zoom.y));
  box.style.transform = `translate(${app.zoom.x}px, ${app.zoom.y}px) scale(${z})`;
  box.style.setProperty("--inv", String(1 / z));
}

function zoomBy(box, view, factor, cx = view.clientWidth / 2, cy = view.clientHeight / 2) {
  const z = Math.min(8, Math.max(1, app.zoom.z * factor));
  const ratio = z / app.zoom.z;
  app.zoom.x = cx - (cx - app.zoom.x) * ratio;
  app.zoom.y = cy - (cy - app.zoom.y) * ratio;
  app.zoom.z = z;
  applyZoom(box, view);
}

function enableMapGestures(box, view) {
  view.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = view.getBoundingClientRect();
    zoomBy(box, view, e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - rect.left, e.clientY - rect.top);
  }, { passive: false });
  let last = null;
  view.addEventListener("pointerdown", (e) => { if (e.target.closest(".map-tools")) return; last = { x: e.clientX, y: e.clientY }; view.setPointerCapture(e.pointerId); view.classList.add("dragging"); });
  view.addEventListener("pointermove", (e) => {
    if (!last) return;
    app.zoom.x += e.clientX - last.x; app.zoom.y += e.clientY - last.y;
    last = { x: e.clientX, y: e.clientY };
    applyZoom(box, view);
  });
  const stop = () => { last = null; view.classList.remove("dragging"); };
  view.addEventListener("pointerup", stop);
  view.addEventListener("pointercancel", stop);
}

async function exportHtml() {
  try {
    const result = await api("/api/export", routeBody());
    const link = h("a", { href: URL.createObjectURL(new Blob([result.html], { type: "text/html;charset=utf-8" })), download: result.filename });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  } catch (error) {
    alert("Export failed: " + error.message);
  }
}

// --- Daten & Einstellungen ----------------------------------------------------------------------------------

async function updateData() {
  const buttons = [$("btn-update"), ...document.querySelectorAll("#banner button")];
  buttons.forEach((b) => { b.disabled = true; });
  $("btn-update").textContent = "Loading …";
  try {
    const result = await api("/api/update-data", {});
    $("btn-update").textContent = `Updated (${result.quests} quests)`;
    const onHideout = app.page === "hideout";
    await refreshState();
    await loadMaps();
    if (app.mapKey) await loadMap(app.mapKey);
    if (onHideout) await openHideout(); // loadMap went back to the quests
    if (result.warning) alert("The game data was updated, but: " + result.warning);
  } catch (error) {
    alert("Update failed.\n\n" + error.message); // the server explains what went wrong and that existing data is kept
    $("btn-update").textContent = "Update data";
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
    setTimeout(() => { $("btn-update").textContent = "Update data"; }, 4000);
  }
}

function openSetup(firstRun) {
  const cfg = app.state.config;
  $("f-logdir").value = cfg.log_dir || app.state.detected_log_dir || "";
  $("f-level").value = cfg.pmc_level ?? "";
  $("f-mode").value = cfg.mode || "pve";
  $("f-autoupdate").checked = cfg.auto_update !== false;
  $("f-update-info").textContent = "";
  for (const radio of document.querySelectorAll("input[name=faction]")) radio.checked = radio.value === cfg.faction;
  $("setup-error").textContent = "";
  $("setup-cancel").hidden = firstRun;
  $("setup").addEventListener("cancel", (e) => { if (firstRun) e.preventDefault(); }, { once: true });
  renderLogCandidates();
  checkLogDir();
  $("setup").showModal();
}

const STEAM_HINT = "In Steam: right-click Escape from Tarkov > Manage > Browse local files, then paste that folder here "
  + "(the planner looks for the Logs folder inside it).";

// Log folders the planner found by itself, as buttons: one click fills the field
function renderLogCandidates() {
  const box = $("f-logdir-candidates");
  const found = app.state.detected_log_dirs || [];
  box.replaceChildren(...(found.length ? [h("div", { class: "muted small" }, "Found on this PC:")] : []),
    ...found.map((f) => h("button", { type: "button", class: "small candidate", onclick: () => { $("f-logdir").value = f.path; checkLogDir(); } },
      `${f.path}  ·  ${f.sessions} sessions` + (f.newest_text ? `, last used ${f.newest_text}` : ""))));
}

async function checkLogDir() {
  const info = $("f-logdir-info");
  const path = $("f-logdir").value.trim();
  if (!path) {
    info.textContent = app.state.detected_log_dir ? "Leave empty to use the folder found automatically."
      : "No log folder was found automatically. " + STEAM_HINT;
    return;
  }
  const result = await api("/api/check-log-dir", { path });
  if (result.ok) {
    info.textContent = `Found: ${result.sessions} log files with quest data` + (result.resolved && result.resolved !== path ? ` in ${result.resolved}.` : ".");
  } else if (result.exists) {
    info.textContent = "This folder exists but has no Tarkov log sessions (folders named log_...). " + STEAM_HINT;
  } else {
    info.textContent = "This folder does not exist.";
  }
}

async function saveSetup(event) {
  event.preventDefault();
  const faction = document.querySelector("input[name=faction]:checked");
  try {
    app.state = await api("/api/setup", {
      log_dir: $("f-logdir").value.trim(), pmc_level: $("f-level").value, faction: faction && faction.value, mode: $("f-mode").value,
      auto_update: $("f-autoupdate").checked,
    });
    $("setup").close();
    await refreshState();
    await loadMaps();
    if (app.mapKey) await loadMap(app.mapKey);
  } catch (error) {
    $("setup-error").textContent = error.message;
  }
}

init().catch((error) => {
  $("quests").replaceChildren(h("p", { class: "error" }, "Start failed: " + error.message));
});
