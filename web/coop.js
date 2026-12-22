"use strict";

// Co-op: connects this planner to a room on a co-op server (see docs/protocol.md).
// What leaves this PC: the player name, the status of the player's quests (started/done/failed, from the log) and the
// shared plan (selected quests, spawn, extract, stop order, ticked stops). Log lines are never sent.
// The page only reaches the one server saved in the settings (Content-Security-Policy of the local server).

const FATAL_CLOSE = { 4404: "This room does not exist (any more).", 4409: "The room is full (5 players).",
  4410: "The room expired after 24 hours without activity.", 4400: "The server did not accept the connection." };
const QUEST_LABELS = { started: "active", done: "done", failed: "failed" };

const coop = {
  ws: null, code: null, me: null, loadedUrl: null,
  status: "off", // off | connecting | online | reconnecting
  members: new Map(), // member id -> { id, name, quests }
  shared: {}, // key -> value, mirror of the room (plan:<map>, tick:<map>:<stop id>)
  retry: 0, timer: null, lastQuests: "", message: "",

  active() { return this.status === "online" || this.status === "reconnecting"; },
  roomLink() { return app.state.coop.url + "/r/" + this.code; },

  // --- Start and stop -----------------------------------------------------------------------------------------

  async init() {
    this.loadedUrl = app.state.coop.url;
    $("btn-coop").addEventListener("click", () => this.openPanel());
    this.renderButton();
    setInterval(() => this.pushQuests(), 30000); // picks up quests finished in the game meanwhile (the log sync is incremental)
    let pending = null;
    try {
      pending = JSON.parse(sessionStorage.getItem("coop:pending"));
      sessionStorage.removeItem("coop:pending");
    } catch { /* no storage */ }
    if (pending) {
      try { await this.run(pending.action, pending.code); } catch (error) { this.message = error.message; this.openPanel(); }
    } else {
      const saved = store.get("coop:room", null);
      if (saved && saved.url === this.loadedUrl) this.connect(saved.code);
    }
  },

  // The room link carries the server. A new server needs a page reload first, because the Content-Security-Policy of the
  // local server only allows the saved one; the wanted action is remembered across that reload.
  async start(action, serverText, codeText, name) {
    let server = serverText, code = (codeText || "").trim();
    const link = code.match(/^(https?:\/\/[^/?#\s]+)\/r\/([A-Za-z0-9_-]+)/i);
    if (link) { server = link[1]; code = link[2]; }
    if (action === "join" && !/^[A-Za-z0-9_-]{16,64}$/.test(code)) throw new Error("That is not a room link or code.");
    const saved = await api("/api/coop/config", { url: server || app.state.coop.url || "", name });
    if (!saved.url) throw new Error("Please enter the server address, e.g. https://coop.example.com");
    app.state.coop = saved;
    if (saved.url !== this.loadedUrl) {
      try { sessionStorage.setItem("coop:pending", JSON.stringify({ action, code })); } catch { /* no storage */ }
      location.reload();
      return;
    }
    await this.run(action, code);
  },

  async run(action, code) {
    if (action === "create") {
      let response;
      try {
        response = await fetch(app.state.coop.url + "/api/rooms", { method: "POST" });
      } catch {
        throw new Error("Cannot reach the server " + app.state.coop.url);
      }
      const data = await response.json().catch(() => ({}));
      if (response.status === 429) throw new Error("Too many rooms created from your address. Try again later.");
      if (!response.ok) throw new Error("The server refused to create a room (" + (data.error || response.status) + ").");
      code = data.code;
    }
    this.message = "";
    this.connect(code);
  },

  connect(code) {
    this.drop();
    this.code = code;
    this.status = "connecting";
    store.set("coop:room", { url: app.state.coop.url, code });
    this.open();
    this.refresh();
  },

  open() {
    const ws = new WebSocket("ws" + app.state.coop.url.slice(4) + "/ws/" + encodeURIComponent(this.code));
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "hello", name: app.state.coop.name || "Player" }));
    ws.onmessage = (event) => {
      let message;
      try { message = JSON.parse(event.data); } catch { return; }
      this.handle(message);
    };
    ws.onclose = (event) => {
      if (this.ws !== ws) return; // we closed it ourselves
      this.ws = null;
      if (FATAL_CLOSE[event.code]) {
        this.message = FATAL_CLOSE[event.code];
        this.forget();
      } else {
        this.status = "reconnecting";
        this.timer = setTimeout(() => this.open(), Math.min(30000, 1000 * 2 ** this.retry++));
        this.refresh();
      }
    };
  },

  drop() { // closes the connection without any message
    clearTimeout(this.timer);
    const ws = this.ws;
    this.ws = null;
    if (ws) ws.close();
  },

  forget() { // back to the local planner
    this.drop();
    this.status = "off";
    this.code = this.me = null;
    this.members = new Map();
    this.shared = {};
    this.lastQuests = "";
    this.retry = 0;
    store.set("coop:room", null);
    this.refresh();
    if (app.route) renderRoute();
  },

  send(message) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(message));
  },

  // --- Messages from the server -------------------------------------------------------------------------------

  handle(m) {
    if (m.type === "welcome") {
      this.me = m.you;
      this.members = new Map(m.members.map((x) => [x.id, { ...x, quests: m.quests[x.id] || {} }]));
      this.shared = m.shared || {};
      this.status = "online";
      this.retry = 0;
      this.lastQuests = "";
      this.pushQuests();
      this.afterJoin();
    } else if (m.type === "joined") {
      this.members.set(m.member.id, { ...m.member, quests: {} });
    } else if (m.type === "left") {
      this.members.delete(m.member);
    } else if (m.type === "quests") {
      const member = this.members.get(m.member);
      if (member) member.quests = m.states;
      if (m.member !== this.me) this.questsChanged();
    } else if (m.type === "set") {
      if (m.value === null) delete this.shared[m.key]; else this.shared[m.key] = m.value;
      if (m.by !== this.me) this.remoteSet(m.key);
    } else if (m.type === "error") {
      this.message = "The server refused the last change (" + m.code + ").";
    }
    this.refresh();
  },

  afterJoin() { // joined or reconnected: take over the room's plan for the map on screen, or publish ours
    if (!app.view) return;
    if (("plan:" + app.mapKey) in this.shared) this.applyPlan(app.mapKey);
    else if (app.selected.size) this.pushPlan();
    else this.questsChanged();
  },

  remoteSet(key) {
    const [kind, map, ...rest] = key.split(":");
    if (!app.view || map !== app.mapKey) return;
    if (kind === "plan") this.applyPlan(map);
    else if (kind === "tick") this.tickChanged(rest.join(":"));
  },

  // --- Own quest status ---------------------------------------------------------------------------------------

  async pushQuests() { // called after every log sync; only sends when something changed
    if (this.status !== "online") return;
    let states;
    try { states = await api("/api/coop/quests"); } catch { return; }
    const text = JSON.stringify(states);
    if (text === this.lastQuests) return;
    this.lastQuests = text;
    this.send({ type: "quests", states });
  },

  // Teammates' status of one quest, as small badges
  badges(questId) {
    const out = [];
    for (const member of this.members.values()) {
      const state = member.id !== this.me && member.quests[questId];
      if (state) out.push(h("span", { class: "badge coop", title: `${member.name}: ${QUEST_LABELS[state]}` }, `${member.name}: ${QUEST_LABELS[state]}`));
    }
    return out;
  },

  questsChanged() {
    if (!app.view) return;
    renderQuests();
    if (app.plan) renderPlan();
  },

  // --- Shared plan and ticks ----------------------------------------------------------------------------------

  setShared(key, value) {
    if (value === null) delete this.shared[key]; else this.shared[key] = value;
    this.send({ type: "set", key, value });
  },

  pushPlan() { // after every change of selection, spawn, extract or order by this player
    if (!this.active() || !app.mapKey) return;
    this.setShared("plan:" + app.mapKey, app.selected.size
      ? { sel: [...app.selected], spawn: app.spawn, extract: app.extract, order: app.order } : null);
  },

  hasPlan(map) { return this.active() && ("plan:" + map) in this.shared; },

  async applyPlan(map) {
    const plan = this.shared["plan:" + map] || { sel: [] };
    app.selected = new Set(plan.sel);
    app.spawn = plan.spawn || null;
    app.extract = plan.extract ?? null;
    app.order = plan.order || null;
    renderQuests();
    await Promise.all([loadPlan(), loadRoute()]);
  },

  ticks(map) {
    const prefix = `tick:${map}:`;
    return new Set(Object.keys(this.shared).filter((k) => k.startsWith(prefix) && this.shared[k]).map((k) => k.slice(prefix.length)));
  },

  setTick(map, id, checked) { this.setShared(`tick:${map}:${id}`, checked ? true : null); },

  tickChanged(id) { // a tick of someone else: update the lists on screen without redrawing them
    const checked = this.ticks(app.mapKey).has(id);
    for (const li of document.querySelectorAll(`li[data-id="${CSS.escape(id)}"]`)) {
      li.classList.toggle("done", checked);
      const box = li.querySelector("input[type=checkbox]");
      if (box) box.checked = checked;
    }
    if (app.onTick) app.onTick(this.ticks(app.mapKey));
  },

  clearTicks(map) {
    const ids = [...this.ticks(map)];
    for (const id of ids) this.setTick(map, id, false);
    for (const id of ids) this.tickChanged(id);
  },

  // --- Panel --------------------------------------------------------------------------------------------------

  refresh() {
    this.renderButton();
    if ($("coop").open) this.renderPanel();
  },

  renderButton() {
    const button = $("btn-coop");
    const online = this.status === "online";
    button.textContent = online ? `Co-op · ${this.members.size}` : this.status === "off" ? "Co-op" : "Co-op …";
    button.classList.toggle("on", online);
    button.title = online ? "Connected to a room" : this.status === "off" ? "Plan together with friends" : "Connecting …";
  },

  openPanel() {
    this.renderPanel();
    if (!$("coop").open) $("coop").showModal();
  },

  renderPanel() {
    const box = $("coop-body");
    const close = h("button", { type: "button", class: "ghost", onclick: () => $("coop").close() }, "Close");
    const message = this.message ? h("p", { class: "error", role: "alert" }, this.message) : null;
    if (this.status === "off") {
      const name = h("input", { type: "text", maxlength: "24", value: app.state.coop.name || "", placeholder: "Player", autocomplete: "off" });
      const server = h("input", { type: "text", value: app.state.coop.url || "", placeholder: "https://coop.example.com", autocomplete: "off" });
      const room = h("input", { type: "text", placeholder: "https://coop.example.com/r/…  (or just the code)", autocomplete: "off" });
      const go = (action) => async () => {
        this.message = "";
        try {
          await this.start(action, server.value.trim(), room.value, name.value.trim());
        } catch (error) {
          this.message = error.message;
        }
        this.renderPanel();
      };
      box.replaceChildren(...[
        h("h2", {}, "Co-op"),
        h("p", { class: "muted small" }, "Plan raids together. Everyone sees the shared selection, route and ticked stops live, and which quests the others have. "
          + "Only your quest status leaves your PC, never log files."),
        h("label", {}, "Your name", name),
        h("label", {}, "Server address (only to create a room)", server),
        h("label", {}, "Room link or code (to join)", room),
        message,
        h("div", { class: "actions" }, close,
          h("button", { type: "button", onclick: go("join") }, "Join"),
          h("button", { type: "button", class: "primary", onclick: go("create") }, "Create room"))].filter(Boolean)); // replaceChildren would print "null"
      return;
    }
    const link = h("input", { type: "text", readonly: true, value: this.roomLink(), "aria-label": "Room link" });
    const rows = [...this.members.values()].map((member) => {
      const counts = Object.values(member.quests);
      const mine = [...app.selected].map((id) => member.quests[id]);
      return h("li", {}, h("strong", {}, member.name), member.id === this.me ? h("span", { class: "muted" }, " (you)") : null,
        h("span", { class: "muted small" }, ` · ${counts.filter((s) => s === "started").length} active, ${counts.filter((s) => s === "done").length} done`
          + (app.selected.size ? ` · of the selection: ${mine.filter((s) => s === "started").length} active, ${mine.filter((s) => s === "done").length} done` : "")));
    });
    box.replaceChildren(...[
      h("h2", {}, "Co-op"),
      this.status === "online" ? h("p", { class: "muted small" }, "Connected. Send this link to your friends (max. 5 players):")
        : h("p", { class: "muted small" }, "Connection lost, trying again …"),
      h("div", { class: "linkrow" }, link, h("button", { type: "button", onclick: () => { link.select(); if (navigator.clipboard) navigator.clipboard.writeText(link.value); } }, "Copy")),
      h("ul", { class: "members" }, rows),
      h("p", { class: "muted small" }, "Selection, route and ticked stops are shared per map, and the last change wins. Your packing list stays your own."),
      message,
      h("div", { class: "actions" },
        h("button", { type: "button", disabled: !app.mapKey, title: "Untick all stops of the map on screen for everyone", onclick: () => { this.clearTicks(app.mapKey); } }, "Clear ticks of this map"),
        h("button", { type: "button", onclick: () => this.forget() }, "Leave room"),
        close)].filter(Boolean));
  },
};
