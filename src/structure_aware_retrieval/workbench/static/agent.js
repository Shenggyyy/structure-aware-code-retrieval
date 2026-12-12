"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const i18n = window.WorkbenchI18n;
  const t = (key, values) => i18n.t("agent." + key, values);
  const state = { sessions: [], repositories: [], plan: null, token: null, detail: null,
    turn: null, loading: true, submitting: false, timer: null, epoch: 0 };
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
  function el(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }
  function source(item) {
    const details = document.createElement("details");
    details.append(el("summary", item.path + ":" + item.start_line + "–" + item.end_line),
      el("pre", item.text));
    return details;
  }
  function status(key) {
    for (const prefix of ["agent.", "app.status_"]) {
      if (Object.hasOwn(i18n.catalogs.en, prefix + key)) return i18n.t(prefix + key);
    }
    return key;
  }
  function controls() {
    const busy = state.turn && ["queued", "running"].includes(state.turn.status);
    const paid = $("mode").value === "openai";
    $("approval").hidden = !paid;
    $("cancel").hidden = !busy;
    $("submit").disabled = !state.token || state.loading || state.submitting || busy ||
      !$("repo").value || (paid && !$("confirm").checked);
    for (const id of ["repo", "sid", "turns", "mode"]) $(id).disabled = state.submitting;
    if (state.plan) $("plan").textContent = t("plan", { model: state.plan.model,
      calls: state.plan.max_calls, cost: state.plan.estimated_usd.toFixed(6) });
    $("snapshot").textContent = state.detail ? t("snap") + " · " + state.detail.snapshot_id :
      $("repo").value ? "" : t("empty");
  }
  function render() {
    const r = state.turn;
    $("result").hidden = !r;
    controls();
    if (!r) return;
    $("asked").textContent = r.question;
    $("status").textContent = status(r.status) + " · " + t(r.mode === "openai" ? "live" : "offline");
    $("answer").replaceChildren();
    if (r.answer?.message) $("answer").append(el("p", r.answer.message));
    for (const claim of r.answer?.claims || []) {
      $("answer").append(el("p", claim.text));
      for (const id of claim.citations) {
        const item = r.answer.sources?.[id] || r.events.find(e => e.result?.evidence?.id === id)?.result.evidence;
        if (item) $("answer").append(source(item));
      }
    }
    $("events").replaceChildren();
    for (const event of r.events) {
      const row = document.createElement("details");
      const result = event.result;
      const summary = result?.error || (result?.evidence ? result.evidence.path + ":" +
        result.evidence.start_line : result?.items ? t("hits", {n:result.items.length}) : "");
      row.append(el("summary", [event.name, status(event.status), summary,
        event.elapsed_ms == null ? "" : event.elapsed_ms + " ms"].filter(Boolean).join(" · ")),
        el("pre", JSON.stringify({ arguments:event.arguments, result }, null, 2)));
      $("events").append(row);
    }
    const u = r.usage;
    $("usage").textContent = t("metric", { calls:r.api_calls, input:u.tokens.input_tokens ?? t("unknown"),
      output:u.tokens.output_tokens ?? t("unknown"), cost:u.cost_usd_at_frozen_uncached_rates?.toFixed(6) ?? t("unknown") });
    $("requests").textContent = JSON.stringify(r.requests, null, 2);
  }
  function reset() {
    clearTimeout(state.timer);
    state.turn = null;
    state.loading = true;
    $("confirm").checked = false;
    state.epoch += 1;
    notice();
    render();
    return state.epoch;
  }
  function sessionOptions(selected) {
    $("sid").replaceChildren(new Option(t("fresh"), ""));
    for (const s of state.sessions.filter(s => s.repository_id === $("repo").value)) {
      $("sid").add(new Option(s.created_at + " · " + s.session_id.slice(0,8), s.session_id));
    }
    $("sid").value = selected || "";
  }
  function turnOptions(selected) {
    const turns = state.detail?.turns || [];
    $("turns").replaceChildren();
    for (const r of turns) $("turns").add(new Option(r.question, r.turn_id));
    if (!turns.length) $("turns").add(new Option(t("none"), ""));
    $("turns").value = selected || turns.at(-1)?.turn_id || "";
  }
  async function loadTurn(sid, tid, epoch) {
    if (!tid) return;
    const r = await api("/api/agent/sessions/" + sid + "/" + tid);
    if (epoch !== state.epoch) return;
    state.turn = r;
    render();
    if (["queued","running"].includes(r.status)) {
      state.timer = setTimeout(() => loadTurn(sid, tid, epoch).catch(e => notice(e.message)), 600);
    }
  }
  async function selectSession(tid) {
    const sid = $("sid").value;
    const epoch = reset();
    state.detail = null;
    const detail = sid ? await api("/api/agent/sessions/" + sid) : null;
    if (epoch !== state.epoch) return;
    state.detail = detail;
    turnOptions(tid);
    const selected = $("turns").value;
    history.replaceState(null, "", sid ? "#"+sid+(selected ? "/"+selected : "") : "/agent");
    try { await loadTurn(sid, selected, epoch); }
    finally { if (epoch === state.epoch) { state.loading = false; render(); } }
  }
  async function send(event) {
    event.preventDefault();
    if ($("submit").disabled) return;
    state.submitting = true;
    const repo = $("repo").value;
    let sid = $("sid").value;
    const mode = $("mode").value;
    const question = $("question").value;
    controls();
    try {
      if (!sid) {
        const s = await api("/api/agent/session", {repository_id:repo});
        state.sessions.unshift(s);
        sid = s.session_id;
        sessionOptions(sid);
      }
      const tid = crypto.randomUUID().replaceAll("-", "");
      const payload = {repository_id:repo, session_id:sid, turn_id:tid, question, mode};
      if (mode === "openai") Object.assign(payload, { confirm:$("confirm").checked,
        confirmed_model:state.plan.model, budget_usd:state.plan.estimated_usd });
      $("confirm").checked = false;
      history.replaceState(null,"","#"+sid+"/"+tid);
      await api("/api/agent/turn", payload);
      $("question").value = "";
      await selectSession(tid);
    } catch (error) {
      // A lost POST response may already have consumed the turn. Reconcile with GET only.
      try { await selectSession(); } catch { /* Keep the submission error visible. */ }
      notice(error.message);
    } finally { state.submitting = false; controls(); }
  }
  const guarded = fn => (...args) => Promise.resolve(fn(...args)).catch(e => notice(e.message));
  $("ask").addEventListener("submit", send);
  $("repo").onchange = guarded(() => { sessionOptions(""); return selectSession(); });
  $("sid").onchange = guarded(() => selectSession());
  $("turns").onchange = guarded(() => selectSession($("turns").value));
  $("mode").onchange = () => { $("confirm").checked = false; controls(); };
  $("confirm").onchange = controls;
  $("cancel").onclick = guarded(async () => {
    await api("/api/agent/cancel", {session_id:state.turn.session_id, turn_id:state.turn.turn_id});
    $("cancel").disabled = true;
    setTimeout(() => { $("cancel").disabled = false; }, 700);
  });
  window.addEventListener("workbench-language-change", () => {
    sessionOptions($("sid").value); turnOptions($("turns").value); render();
  });
  async function init() {
    const [session, repos, sessions, plan] = await Promise.all([
      api("/api/session"),api("/api/repositories"),api("/api/agent/sessions"),api("/api/agent/plan")]);
    Object.assign(state,{token:session.csrf_token,sessions,plan});
    const [sid,tid] = location.hash.slice(1).split("/");
    const saved = sessions.find(s => s.session_id === sid);
    for (const r of repos.filter(r => ["ready","reused"].includes(r.stages?.graph?.status))) {
      $("repo").add(new Option(r.source.location+" · "+r.repository_id.slice(0,8),r.repository_id));
    }
    if (saved) $("repo").value = saved.repository_id;
    sessionOptions(saved?.session_id);
    await selectSession(tid);
  }
  guarded(init)();
})();
