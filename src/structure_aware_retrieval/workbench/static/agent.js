"use strict";

// Chat-style view over the existing agent session API. Repository text, questions and
// answers are rendered with textContent only; no model output becomes markup.
(() => {
  const $ = id => document.getElementById(id);
  const i18n = window.WorkbenchI18n;
  const t = (key, values) => i18n.t("agent." + key, values);
  const BUSY = ["queued", "running"];
  const state = { token: null, sessions: [], plan: null, sid: "", detail: null, turns: [],
    titles: {}, loading: true, submitting: false, timer: null, epoch: 0,
    models: [], keys: {}, folders: { folders: [], assignments: {} }, collapsed: new Set() };
  const LIVE = "live:";
  const selectedModel = () => $("mode").value.startsWith(LIVE) ? $("mode").value.slice(LIVE.length) : "";

  function notice(message = "") {
    $("notice").textContent = message;
    $("notice").hidden = !message;
  }
  async function api(path, body) {
    const options = { cache: "no-store", signal: AbortSignal.timeout(20000) };
    if (body !== undefined) Object.assign(options, { method: "POST",
      headers: { "Content-Type": "application/json", "X-Workbench-Token": state.token },
      body: JSON.stringify(body) });
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || String(response.status));
    return data;
  }
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function status(key) {
    for (const prefix of ["agent.", "app.status_"]) {
      if (Object.hasOwn(i18n.catalogs.en, prefix + key)) return i18n.t(prefix + key);
    }
    return key;
  }
  // Render `inline code` spans as text nodes inside <code>; everything stays textContent.
  function prose(className, text) {
    const p = el("p", className);
    String(text).split("`").forEach((part, i) => { if (part) p.append(i % 2 ? el("code", "", part) : part); });
    return p;
  }
  const busyTurn = () => state.turns.find(r => BUSY.includes(r.status));

  // ---- Sidebar -------------------------------------------------------------
  function dayGroup(stamp) {
    const day = new Date(stamp);
    if (Number.isNaN(day.getTime())) return "earlier";
    const start = new Date(); start.setHours(0, 0, 0, 0);
    if (day >= start) return "today";
    start.setDate(start.getDate() - 1);
    return day >= start ? "yesterday" : "earlier";
  }
  function conversationItem(s) {
    const row = el("div", "chat-item-row" + (s.session_id === state.sid ? " active" : ""));
    const item = el("button", "chat-item", state.titles[s.session_id] || t("untitled"));
    item.type = "button";
    item.title = item.textContent;
    item.onclick = guarded(async () => {
      if ($("repo").value !== s.repository_id) $("repo").value = s.repository_id;
      await openSession(s.session_id);
    });
    const menu = el("details", "chat-menu");
    const summary = el("summary", "chat-menu-toggle", "⋯");
    summary.title = t("more");
    summary.setAttribute("aria-label", t("more"));
    const panel = el("div", "chat-menu-panel");
    panel.append(el("p", "chat-menu-label", t("move_to")));
    const current = state.folders.assignments[s.session_id] || null;
    for (const f of [{ id: null, name: t("unfiled") }, ...state.folders.folders]) {
      const b = el("button", "chat-menu-item" + (f.id === current ? " active" : ""), f.name);
      b.type = "button";
      b.onclick = guarded(async () => {
        state.folders = await api("/api/agent/folders", { op: "assign", session_id: s.session_id, folder_id: f.id });
        renderConversations();
      });
      panel.append(b);
    }
    const del = el("button", "chat-menu-item danger", t("delete"));
    del.type = "button";
    del.onclick = guarded(async () => {
      if (!confirm(t("delete_confirm", { title: item.textContent }))) return;
      await api("/api/agent/session/delete", { session_id: s.session_id });
      state.sessions = state.sessions.filter(x => x.session_id !== s.session_id);
      delete state.folders.assignments[s.session_id];
      if (state.sid === s.session_id) await openSession("");
      else renderConversations();
    });
    panel.append(el("hr"), del);
    menu.append(summary, panel);
    row.append(item, menu);
    return row;
  }
  function folderBlock(folder, rows) {
    const block = el("section", "chat-folder");
    const head = el("div", "chat-folder-head");
    const open = !state.collapsed.has(folder.id);
    const toggle = el("button", "chat-folder-toggle", (open ? "▾ " : "▸ ") + folder.name + " (" + rows.length + ")");
    toggle.type = "button";
    toggle.onclick = () => { open ? state.collapsed.add(folder.id) : state.collapsed.delete(folder.id); renderConversations(); };
    const rename = el("button", "chat-icon-button", "✎");
    rename.type = "button"; rename.title = t("rename"); rename.setAttribute("aria-label", t("rename"));
    rename.onclick = guarded(async () => {
      const name = prompt(t("folder_name"), folder.name);
      if (!name?.trim()) return;
      state.folders = await api("/api/agent/folders", { op: "rename", folder_id: folder.id, name: name.trim() });
      renderConversations();
    });
    const remove = el("button", "chat-icon-button", "×");
    remove.type = "button"; remove.title = t("delete_folder"); remove.setAttribute("aria-label", t("delete_folder"));
    remove.onclick = guarded(async () => {
      if (!confirm(t("delete_folder_confirm", { name: folder.name }))) return;
      state.folders = await api("/api/agent/folders", { op: "delete", folder_id: folder.id });
      renderConversations();
    });
    head.append(toggle, rename, remove);
    block.append(head);
    if (open) {
      rows.forEach(s => block.append(conversationItem(s)));
      if (!rows.length) block.append(el("p", "chat-folder-empty", t("folder_empty")));
    }
    return block;
  }
  // Every repository is a top-level folder holding its own conversations.
  function repoGroup(option) {
    const rid = option.value;
    const current = rid === $("repo").value;
    const rows = state.sessions.filter(s => s.repository_id === rid);
    const key = "repo:" + rid;
    const open = current || !state.collapsed.has(key);
    const block = el("section", "chat-repo-group" + (current ? " current" : ""));
    const head = el("div", "chat-repo-head");
    const toggle = el("button", "chat-repo-toggle", (open ? "▾ " : "▸ ") + option.textContent + " (" + rows.length + ")");
    toggle.type = "button";
    toggle.title = option.textContent;
    toggle.onclick = guarded(async () => {
      if (!current) {
        state.collapsed.delete(key);
        $("repo").value = rid;
        await openSession("");
        await loadTitles();
        return;
      }
      open ? state.collapsed.add(key) : state.collapsed.delete(key);
      renderConversations();
    });
    const remove = el("button", "chat-icon-button", "×");
    remove.type = "button"; remove.title = t("delete_repo"); remove.setAttribute("aria-label", t("delete_repo"));
    remove.onclick = guarded(async () => {
      if (!confirm(t("delete_repo_confirm", { name: option.textContent, n: rows.length }))) return;
      await api("/api/repositories/delete", { repository_id: rid });
      state.sessions = state.sessions.filter(s => s.repository_id !== rid);
      const wasCurrent = $("repo").value === rid;
      option.remove();
      if (wasCurrent) await openSession("");
      await loadTitles();
      controls();
    });
    head.append(toggle, remove);
    block.append(head);
    if (!open || (current && state.collapsed.has(key))) return block;
    const body = el("div", "chat-repo-body");
    const assigned = state.folders.assignments;
    for (const folder of state.folders.folders) {
      const inside = rows.filter(s => assigned[s.session_id] === folder.id);
      if (inside.length || current) body.append(folderBlock(folder, inside));
    }
    let group = null;
    for (const s of rows.filter(s => !assigned[s.session_id])) {
      const g = dayGroup(s.created_at);
      if (g !== group) { body.append(el("p", "chat-group", t(g))); group = g; }
      body.append(conversationItem(s));
    }
    if (!rows.length) body.append(el("p", "chat-folder-empty", t("none")));
    block.append(body);
    return block;
  }
  function renderConversations() {
    const list = $("conversations");
    list.replaceChildren();
    for (const option of $("repo").options) list.append(repoGroup(option));
  }
  async function loadTitles() {
    const rows = state.sessions.filter(s => !(s.session_id in state.titles)).slice(0, 80);
    await Promise.all(rows.map(async s => {
      try {
        const detail = await api("/api/agent/sessions/" + s.session_id);
        state.titles[s.session_id] = detail.turns[0]?.question || "";
      } catch { state.titles[s.session_id] = ""; }
    }));
    renderConversations();
  }

  // ---- Thread ----------------------------------------------------------------
  function stepText(event) {
    const a = event.arguments || {};
    const r = event.result;
    if (event.name === "search_code") {
      const head = t("step_search", { query: a.query ?? "" });
      return r?.items ? head + " · " + t("hits", { n: r.items.length }) : head;
    }
    if (event.name === "read_code") {
      const e = r?.evidence;
      return e ? t("step_read", { path: e.path, start: e.start_line, end: e.end_line })
        : t("step_read_pending");
    }
    if (event.name === "related_symbols") {
      return t("step_related") + (r?.items ? " · " + t("hits", { n: r.items.length }) : "");
    }
    return event.name;
  }
  const ICONS = { search_code: "🔍", read_code: "📖", related_symbols: "🔗" };
  function steps(turn) {
    const box = el("details", "chat-steps");
    const running = BUSY.includes(turn.status);
    box.open = running;
    box.append(el("summary", "", running ? t("thinking") : t("steps", { n: turn.events.length })));
    const list = el("ol", "chat-step-list");
    for (const event of turn.events) {
      const row = el("li", "chat-step" + (event.status === "error" ? " error" : ""));
      row.append(el("span", "chat-step-icon", ICONS[event.name] || "•"));
      const body = el("div", "chat-step-body");
      body.append(el("span", "", stepText(event)));
      if (event.result?.error) body.append(el("span", "chat-step-error", t("step_error", { error: event.result.error })));
      if (event.elapsed_ms != null) body.append(el("span", "chat-step-time", event.elapsed_ms + " ms"));
      const raw = el("details", "chat-raw");
      raw.append(el("summary", "", t("raw")),
        el("pre", "", JSON.stringify({ arguments: event.arguments, result: event.result }, null, 2)));
      body.append(raw);
      row.append(body);
      list.append(row);
    }
    if (running) list.append(el("li", "chat-step pending", t("step_running")));
    box.append(list);
    return box;
  }
  function answer(turn, container) {
    const a = turn.answer;
    if (a?.message) container.append(prose("chat-text", a.message));
    const numbers = new Map();
    const sources = el("div", "chat-sources");
    const sourceNode = {};
    for (const claim of a?.claims || []) {
      const p = prose("chat-text", claim.text);
      for (const id of claim.citations) {
        const item = a.sources?.[id] || turn.events.find(e => e.result?.evidence?.id === id)?.result.evidence;
        if (!item) continue;
        if (!numbers.has(id)) {
          numbers.set(id, numbers.size + 1);
          const card = el("details", "chat-source");
          const head = el("summary");
          head.append(el("span", "chat-cite-num", String(numbers.get(id))),
            el("span", "chat-source-path", item.path + ":" + item.start_line + "–" + item.end_line),
            el("span", "chat-source-name", item.name || ""));
          card.append(head, el("pre", "", item.text));
          sources.append(card);
          sourceNode[id] = card;
        }
        const chip = el("button", "chat-cite", String(numbers.get(id)));
        chip.type = "button";
        chip.title = item.path + ":" + item.start_line + "–" + item.end_line;
        chip.onclick = () => { const card = sourceNode[id]; card.open = true; card.scrollIntoView({ block: "nearest", behavior: "smooth" }); };
        p.append(chip);
      }
      container.append(p);
    }
    if (numbers.size) {
      container.append(el("p", "chat-sources-title", t("evidence")), sources);
    }
  }
  function meta(turn) {
    const live = turn.mode !== "offline_fixture";
    const parts = [live ? turn.plan?.model || t("live_short") : t("offline_short")];
    if (live && turn.plan?.effort) parts.push(t("effort") + " " + t("effort_" + turn.plan.effort));
    if (turn.elapsed_ms != null) parts.push((turn.elapsed_ms / 1000).toFixed(1) + " s");
    if (live && turn.usage) {
      const u = turn.usage;
      parts.push(t("metric", { calls: turn.api_calls, input: u.tokens?.input_tokens ?? t("unknown"),
        output: u.tokens?.output_tokens ?? t("unknown"),
        cost: u.cost_usd_at_frozen_uncached_rates?.toFixed(6) ?? t("unknown") }));
    }
    const line = el("div", "chat-meta", parts.join(" · "));
    if (turn.requests?.length) {
      const raw = el("details", "chat-raw");
      raw.append(el("summary", "", t("record")), el("pre", "", JSON.stringify(turn.requests, null, 2)));
      line.append(raw);
    }
    return line;
  }
  function message(turn) {
    const wrap = el("article", "chat-turn");
    wrap.id = "turn-" + turn.turn_id;
    const user = el("div", "chat-user");
    user.append(el("div", "chat-bubble", turn.question));
    const bot = el("div", "chat-bot");
    bot.append(el("div", "chat-avatar"));
    const body = el("div", "chat-bot-body");
    if (turn.events?.length || BUSY.includes(turn.status)) body.append(steps(turn));
    if (!BUSY.includes(turn.status)) {
      if (turn.status !== "answered") body.append(el("p", "chat-status " + turn.status, status(turn.status)));
      if (turn.error) body.append(el("p", "chat-step-error", turn.error));
      answer(turn, body);
      body.append(meta(turn));
    }
    bot.append(body);
    wrap.append(user, bot);
    return wrap;
  }
  function renderThread(scroll) {
    const list = $("messages");
    const thread = $("thread");
    const nearBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 120;
    // Keep open/closed state of expandable panels across poll repaints.
    const open = new Set([...list.querySelectorAll("details[open]")].map(d => d.dataset.key));
    list.replaceChildren(...state.turns.map(message));
    list.querySelectorAll("details").forEach((d, i) => {
      d.dataset.key = d.closest(".chat-turn").id + ":" + i;
      if (open.has(d.dataset.key)) d.open = true;
    });
    $("welcome").hidden = state.turns.length > 0;
    if (scroll || nearBottom) thread.scrollTop = thread.scrollHeight;
  }
  function controls() {
    const busy = Boolean(busyTurn());
    const paid = Boolean(selectedModel());
    $("approval").hidden = !paid;
    if (!paid) $("plan").textContent = "";
    $("cancel").hidden = !busy;
    $("submit").hidden = busy;
    $("submit").disabled = !state.token || state.loading || state.submitting || busy ||
      !$("repo").value || !$("question").value.trim() || !paid || !$("confirm").checked;
    $("repo").disabled = state.submitting;
    if (paid && state.plan) {
      const entry = state.models.find(m => m.id === state.plan.model);
      const ready = entry && state.keys[entry.provider]?.configured;
      $("plan").textContent = !ready ? t("needs_key", { provider: state.keys[entry?.provider]?.label || "" })
        : state.plan.estimated_usd == null ? t("plan_unknown", { model: state.plan.model, calls: state.plan.max_calls })
        : t("plan", { model: state.plan.model, calls: state.plan.max_calls, cost: state.plan.estimated_usd.toFixed(6) });
      $("confirm").disabled = !ready;
      if (!ready) $("confirm").checked = false;
    }
    $("empty").hidden = Boolean($("repo").value);
    document.querySelectorAll(".chat-suggestion").forEach(b => { b.hidden = !$("repo").value; });
    $("snapshot").textContent = state.detail ? t("snap") + " · " + state.detail.snapshot_id.slice(0, 12) :
      $("repo").selectedOptions[0]?.textContent || "";
  }
  function render(scroll) {
    renderThread(scroll);
    renderConversations();
    controls();
  }

  // ---- Loading ---------------------------------------------------------------
  async function poll(epoch) {
    const turn = busyTurn();
    if (!turn) return;
    const fresh = await api("/api/agent/sessions/" + state.sid + "/" + turn.turn_id);
    if (epoch !== state.epoch) return;
    state.turns = state.turns.map(r => r.turn_id === fresh.turn_id ? fresh : r);
    render();
    if (BUSY.includes(fresh.status)) state.timer = setTimeout(() => poll(epoch).catch(e => notice(e.message)), 600);
  }
  async function openSession(sid, focusTurn) {
    clearTimeout(state.timer);
    const epoch = ++state.epoch;
    state.sid = sid || "";
    state.loading = true;
    state.detail = null;
    state.turns = [];
    $("confirm").checked = false;
    notice();
    render();
    history.replaceState(null, "", sid ? "#" + sid : "/agent");
    try {
      if (!sid) return;
      const detail = await api("/api/agent/sessions/" + sid);
      const turns = await Promise.all(detail.turns.map(r => api("/api/agent/sessions/" + sid + "/" + r.turn_id)));
      if (epoch !== state.epoch) return;
      state.detail = detail;
      state.turns = turns;
      state.titles[sid] = detail.turns[0]?.question || "";
      render(true);
      if (focusTurn) $("turn-" + focusTurn)?.scrollIntoView({ block: "start" });
      await poll(epoch);
    } finally {
      if (epoch === state.epoch) { state.loading = false; controls(); }
    }
  }
  async function send(event) {
    event.preventDefault();
    if ($("submit").disabled) return;
    state.submitting = true;
    const repo = $("repo").value;
    let sid = state.sid;
    const model = selectedModel();
    const mode = model ? "live" : "offline_fixture";
    const question = $("question").value.trim();
    controls();
    try {
      if (!sid) {
        const s = await api("/api/agent/session", { repository_id: repo });
        state.sessions.unshift(s);
        sid = s.session_id;
        state.titles[sid] = question;
      }
      const tid = crypto.randomUUID().replaceAll("-", "");
      const payload = { repository_id: repo, session_id: sid, turn_id: tid, question, mode };
      if (model) {
        if (state.plan?.model !== model) throw new Error(t("plan_stale"));
        // Unpriced models still need an explicit positive cap; it is recorded, not enforced by the provider.
        Object.assign(payload, { model, effort: $("effort").value || null,
          confirm: $("confirm").checked, confirmed_model: model,
          budget_usd: state.plan.estimated_usd ?? 0.01 });
      }
      $("confirm").checked = false;
      await api("/api/agent/turn", payload);
      $("question").value = "";
      grow();
      await openSession(sid);
    } catch (error) {
      // A lost POST response may already have consumed the turn. Reconcile with GET only.
      try { if (sid) await openSession(sid); } catch { /* Keep the submission error visible. */ }
      notice(error.message);
    } finally { state.submitting = false; controls(); }
  }
  function grow() {
    const box = $("question");
    box.style.height = "auto";
    box.style.height = Math.min(box.scrollHeight, 220) + "px";
  }

  const guarded = fn => (...args) => Promise.resolve(fn(...args)).catch(e => notice(e.message));
  $("ask").addEventListener("submit", send);
  $("question").addEventListener("input", () => { grow(); controls(); });
  $("question").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("ask").requestSubmit(); }
  });
  $("new-chat").onclick = guarded(() => { openSession(""); $("question").focus(); });
  $("repo").onchange = guarded(async () => { await openSession(""); await loadTitles(); });
  // Reasoning effort: "auto" keeps each model's own cheapest supported setting.
  function renderEffort() {
    const model = selectedModel();
    const entry = state.models.find(m => m.id === model);
    const options = entry?.efforts || [];
    const select = $("effort");
    const saved = localStorage.getItem("sacr-agent-effort:" + model) || "";
    select.replaceChildren(new Option(t("effort_auto"), ""));
    for (const level of options) select.add(new Option(t("effort_" + level), level));
    select.value = options.includes(saved) ? saved : "";
    select.hidden = $("effort-label").hidden = !options.length;
  }
  $("effort").onchange = () => {
    localStorage.setItem("sacr-agent-effort:" + selectedModel(), $("effort").value);
  };
  $("mode").onchange = guarded(async () => {
    $("confirm").checked = false;
    const model = selectedModel();
    localStorage.setItem("sacr-agent-model", $("mode").value);
    renderEffort();
    if (model) state.plan = await api("/api/agent/plan", { model });
    controls();
  });

  // ---- Models and keys -------------------------------------------------------
  function renderModels() {
    const select = $("mode");
    const previous = select.value || localStorage.getItem("sacr-agent-model") || "";
    select.replaceChildren();
    for (const provider of ["anthropic", "openai"]) {
      const key = state.keys[provider];
      const group = document.createElement("optgroup");
      group.label = (key?.label || provider) + (key?.configured ? "" : " · " + t("no_key"));
      for (const m of state.models.filter(m => m.provider === provider)) {
        const option = new Option(m.label + (m.label !== m.id ? " (" + m.id + ")" : ""), LIVE + m.id);
        option.disabled = !key?.configured;
        group.append(option);
      }
      select.append(group);
    }
    const usable = [...select.options].filter(o => !o.disabled);
    if (!usable.length) {
      const none = new Option(t("no_models"), "");
      select.prepend(none);
      select.value = "";
    } else {
      select.value = usable.some(o => o.value === previous) ? previous : usable[0].value;
    }
    renderEffort();
    for (const provider of ["openai", "anthropic"]) {
      const k = state.keys[provider];
      $("status-" + provider).textContent = !k?.configured ? t("key_missing")
        : t(k.source === "browser" ? "key_browser" : "key_env", { hint: k.hint });
    }
  }
  function applyModels(data) {
    // The key dialog exists only when the server was started with --allow-browser-keys.
    if ("browser_keys" in data) $("open-keys").hidden = !data.browser_keys;
    state.models = data.models;
    state.keys = data.keys;
    renderModels();
    const errors = Object.entries(data.errors || {}).map(([p, e]) => (data.keys[p]?.label || p) + ": " + e);
    $("keys-error").textContent = errors.join("\n");
    $("keys-error").hidden = !errors.length;
  }
  async function refreshPlan() {
    const model = selectedModel();
    if (model) state.plan = await api("/api/agent/plan", { model });
    controls();
  }
  // Errors from the key dialog stay inside the dialog instead of behind it.
  const inDialog = fn => async () => {
    $("keys-error").hidden = true;
    try { await fn(); } catch (error) { $("keys-error").textContent = error.message; $("keys-error").hidden = false; }
  };
  $("open-keys").onclick = () => { $("keys-error").hidden = true; $("keys").showModal(); };
  $("save-keys").onclick = inDialog(async () => {
    $("save-keys").disabled = true;
    try {
      for (const provider of ["openai", "anthropic"]) {
        const input = $("key-" + provider);
        const value = input.value.trim();
        if (!value) continue;
        applyModels(await api("/api/agent/keys", { provider, api_key: value }));
        input.value = "";
      }
      await refreshPlan();
    } finally { $("save-keys").disabled = false; }
  });
  document.querySelectorAll(".chat-key-clear").forEach(button => {
    button.onclick = inDialog(async () => {
      applyModels(await api("/api/agent/keys", { provider: button.dataset.provider, api_key: "" }));
      await refreshPlan();
    });
  });
  $("refresh-models").onclick = inDialog(async () => {
    $("refresh-models").disabled = true;
    try { applyModels(await api("/api/agent/models/refresh", {})); await refreshPlan(); }
    finally { $("refresh-models").disabled = false; }
  });
  $("new-folder").onclick = guarded(async () => {
    const name = prompt(t("folder_name"), t("folder_default"));
    if (!name?.trim()) return;
    state.folders = await api("/api/agent/folders", { op: "create", name: name.trim() });
    renderConversations();
  });
  $("confirm").onchange = controls;
  document.querySelectorAll(".chat-suggestion").forEach(button => {
    button.onclick = () => { $("question").value = button.textContent; grow(); controls(); $("question").focus(); };
  });
  $("cancel").onclick = guarded(async () => {
    const turn = busyTurn();
    if (!turn) return;
    await api("/api/agent/cancel", { session_id: turn.session_id, turn_id: turn.turn_id });
    $("cancel").disabled = true;
    setTimeout(() => { $("cancel").disabled = false; }, 700);
  });
  window.addEventListener("hashchange", guarded(() => {
    const [sid, tid] = location.hash.slice(1).split("/");
    const saved = state.sessions.find(s => s.session_id === sid);
    if (!saved || sid === state.sid) return;
    $("repo").value = saved.repository_id;
    return openSession(sid, tid);
  }));
  window.addEventListener("workbench-language-change", () => {
    document.title = t("title") + " · SACR";
    renderModels();
    render();
  });
  function repoLabel(r) {
    if (r.display_name) return r.display_name;
    const name = r.source.location.replace(/\/+$/, "").split(/[\\/]/).pop() || r.source.location;
    return name + " · " + r.repository_id.slice(0, 8);
  }
  $("rename-repo").onclick = guarded(async () => {
    const option = $("repo").selectedOptions[0];
    if (!option) return;
    const name = prompt(t("repo_name"), option.textContent);
    if (name === null) return;
    const saved = await api("/api/repositories/name", { repository_id: option.value, name: name.trim() });
    const repos = await api("/api/repositories");
    const row = repos.find(r => r.repository_id === saved.repository_id);
    if (row) option.textContent = repoLabel(row);
    controls();
  });
  // ---- Import a repository from the chat page --------------------------------
  function addRepos(repos) {
    const select = $("repo");
    const current = select.value;
    select.replaceChildren();
    for (const r of repos.filter(r => ["ready", "reused"].includes(r.stages?.graph?.status))) {
      select.add(new Option(repoLabel(r), r.repository_id));
    }
    if ([...select.options].some(o => o.value === current)) select.value = current;
  }
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  async function runImport() {
    const source = $("import-source").value.trim();
    if (!source || state.importing) return;
    state.importing = true;
    $("start-import").disabled = true;
    $("import-error").hidden = true;
    const started = Date.now();
    try {
      let job = await api("/api/import", { source, ref: $("import-ref").value.trim() || "HEAD" });
      while (!["completed", "failed", "cancelled", "interrupted"].includes(job.status)) {
        const seconds = Math.round((Date.now() - started) / 1000);
        const time = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
        const phase = job.progress?.phase === "prepare" ? "import_indexing" : "import_reading";
        $("import-status").textContent = t(phase, { time });
        await sleep(1000);
        job = await api("/api/jobs/" + job.job_id);
      }
      if (job.status !== "completed" || !job.result?.repository_id) {
        throw new Error(job.error || job.progress?.detail?.error || job.status);
      }
      addRepos(await api("/api/repositories"));
      const id = job.result.repository_id;
      if ([...$("repo").options].some(o => o.value === id)) {
        $("repo").value = id;
        await openSession("");
        await loadTitles();
        $("import").close();
        $("import-source").value = "";
      } else {
        throw new Error(t("import_not_ready"));
      }
    } catch (error) {
      $("import-error").textContent = error.message;
      $("import-error").hidden = false;
    } finally {
      state.importing = false;
      $("start-import").disabled = false;
      $("import-status").textContent = "";
      controls();
    }
  }
  $("open-import").onclick = () => { $("import-error").hidden = true; $("import").showModal(); $("import-source").focus(); };
  $("start-import").onclick = () => { runImport(); };
  $("import-source").onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); runImport(); } };

  async function init() {
    document.title = t("title") + " · SACR";
    const [session, repos, sessions, plan, models, folders] = await Promise.all([
      api("/api/session"), api("/api/repositories"), api("/api/agent/sessions"), api("/api/agent/plan"),
      api("/api/agent/models"), api("/api/agent/folders")]);
    Object.assign(state, { token: session.csrf_token, sessions, plan, folders });
    applyModels(models);
    await refreshPlan();
    const [sid, tid] = location.hash.slice(1).split("/");
    const saved = sessions.find(s => s.session_id === sid);
    addRepos(repos);
    if (saved) $("repo").value = saved.repository_id;
    await openSession(saved?.session_id || "", tid);
    await loadTitles();
  }
  guarded(init)();
})();
