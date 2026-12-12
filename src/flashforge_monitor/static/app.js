"use strict";

const $ = (id) => document.getElementById(id);
const CIRC = 2 * Math.PI * 52;
const PHASE_LABEL = {
  printing: "Printing", heating: "Heating", paused: "Paused", idle: "Ready", done: "Finished", error: "Error",
  cancelling: "Cancelling", calibrating: "Calibrating", busy: "Busy", offline: "Offline", unknown: "…",
};
let state = {};
let canControl = false;
let camOn = false;

async function api(path, options = {}) {
  const init = { credentials: "same-origin", ...options };
  if (options.method === "POST") {
    init.headers = { "Content-Type": "application/json", "X-Requested-With": "ffm" };
    init.body = JSON.stringify(options.body || {});
  }
  const response = await fetch(path, init);
  if (response.status === 401) { location.href = "/auth/login?next=/"; throw new Error("signed out"); }
  const data = response.headers.get("content-type")?.includes("json") ? await response.json() : null;
  if (!response.ok) throw new Error((data && data.error) || `Request failed (${response.status})`);
  return data;
}

// ---- formatting ---------------------------------------------------------------------------
function duration(seconds) {
  if (seconds == null || !isFinite(seconds)) return "–";
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h} h ${String(m).padStart(2, "0")} min` : m ? `${m} min` : `${s} s`;
}
function clock(date) { return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); }
function temp(v) { return v == null ? "–" : `${Math.round(v)}°`; }
function prettyFile(name) { return (name || "").replace(/(\.gcode)?\.(gcode|gx|3mf)$/i, ""); }

// ---- rendering ----------------------------------------------------------------------------
function render(s) {
  const changed = state.phase !== undefined && state.phase !== s.phase;
  state = s;
  const phase = s.phase || "unknown";
  if (changed) loadHistory().catch(() => {});
  document.body.dataset.phase = phase;
  $("name").textContent = s.name || "Printer";
  document.title = s.progress != null && ["printing", "paused", "heating"].includes(phase)
    ? `${Math.round(s.progress)}% · ${s.name || "Printer"}` : (s.name || "Printer");
  $("dot").className = "dot " + (s.online ? "on" : "off");
  $("phase").textContent = PHASE_LABEL[phase] || phase;

  const active = ["printing", "paused", "heating"].includes(phase);
  const pct = s.progress != null && (active || phase === "done") ? s.progress : null;
  $("pct").textContent = pct != null ? `${Math.round(pct)}%` : "–";
  $("arc").style.strokeDashoffset = String(CIRC * (1 - (pct || 0) / 100));
  $("file").textContent = active || phase === "done" ? prettyFile(s.file) : "";
  $("remaining").textContent = active ? duration(s.remaining) : "–";
  $("eta").textContent = active && s.remaining != null ? clock(new Date(Date.now() + s.remaining * 1000)) : "–";
  $("elapsed").textContent = active || phase === "done" ? duration(s.elapsed) : "–";
  $("layer").textContent = (active || phase === "done") && s.layer_total ? `${s.layer ?? 0} / ${s.layer_total}` : "–";

  $("nozzle").textContent = temp(s.nozzle);
  $("bed").textContent = temp(s.bed);
  $("nozzle-t").textContent = s.nozzle_target ? `target ${Math.round(s.nozzle_target)}°` : "";
  $("bed-t").textContent = s.bed_target ? `target ${Math.round(s.bed_target)}°` : "";

  canControl = Boolean(s.control) && s.online;
  $("controls").hidden = !s.online;
  $("pause").hidden = !(canControl && (phase === "printing" || phase === "heating"));
  $("resume").hidden = !(canControl && phase === "paused");
  $("cancel").hidden = !(canControl && active);
  $("light").hidden = !canControl || s.light == null;
  $("light").setAttribute("aria-pressed", String(Boolean(s.light)));
  $("light").textContent = s.light ? "Light: on" : "Light: off";
  if (s.online && !s.control) showBanner(s.message || "View only: controls are off.");
  else showBanner(s.online ? "" : s.message || "The printer is not reachable.");
  $("updated").textContent = s.updated ? `Updated ${clock(new Date(s.updated * 1000))}` : "";
}

function showBanner(text) {
  const el = $("banner");
  el.hidden = !text;
  el.textContent = text;
}

// ---- chart --------------------------------------------------------------------------------
async function drawChart() {
  const data = await api("/api/temps");
  const canvas = $("chart");
  const ratio = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = Math.max(150, Math.round(w * 0.3));
  canvas.width = w * ratio; canvas.height = h * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.clearRect(0, 0, w, h);
  const css = getComputedStyle(document.documentElement);
  const muted = css.getPropertyValue("--muted").trim(), line = css.getPropertyValue("--line").trim();
  const samples = data.samples;
  ctx.font = "11px system-ui"; ctx.fillStyle = muted; ctx.strokeStyle = line; ctx.lineWidth = 1;
  if (samples.length < 2) { ctx.fillText("Collecting data…", 8, h / 2); return; }
  const now = Date.now() / 1000, span = 1800;
  const values = samples.flatMap((r) => [r[1], r[2], r[3], r[4]]).filter((v) => v != null);
  const max = Math.max(60, Math.ceil(Math.max(...values) / 50) * 50);
  const x = (t) => ((t - (now - span)) / span) * (w - 34) + 30;
  const y = (v) => h - 16 - (v / max) * (h - 24);
  for (let v = 0; v <= max; v += max / 4) {
    ctx.beginPath(); ctx.moveTo(30, y(v)); ctx.lineTo(w, y(v)); ctx.stroke();
    ctx.fillText(String(Math.round(v)), 2, y(v) + 4);
  }
  const series = [[1, css.getPropertyValue("--orange").trim(), false], [2, css.getPropertyValue("--blue").trim(), false],
    [3, css.getPropertyValue("--orange").trim(), true], [4, css.getPropertyValue("--blue").trim(), true]];
  for (const [index, color, dashed] of series) {
    ctx.strokeStyle = color; ctx.lineWidth = dashed ? 1 : 2; ctx.setLineDash(dashed ? [4, 4] : []);
    ctx.beginPath();
    let started = false;
    for (const row of samples) {
      if (row[index] == null) continue;
      if (dashed && !row[index]) continue;
      const px = x(row[0]), py = y(row[index]);
      if (started) ctx.lineTo(px, py); else { ctx.moveTo(px, py); started = true; }
    }
    ctx.stroke();
  }
  ctx.setLineDash([]);
}

// ---- history ------------------------------------------------------------------------------
async function loadHistory() {
  const jobs = await api("/api/history");
  const list = $("history");
  list.replaceChildren();
  if (!jobs.length) { const li = document.createElement("li"); li.className = "muted"; li.textContent = "Nothing yet."; list.append(li); return; }
  for (const job of jobs) {
    const li = document.createElement("li");
    const name = document.createElement("span"); name.className = "name"; name.textContent = prettyFile(job.file);
    const meta = document.createElement("span"); meta.className = "meta";
    const end = job.ended ? new Date(job.ended * 1000) : null;
    meta.textContent = `${new Date(job.started * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}` +
      (end ? ` · ${duration(job.ended - job.started)}` : "");
    const chip = document.createElement("span"); chip.className = `chip ${job.result}`;
    chip.textContent = { complete: "Done", cancelled: "Cancelled", error: "Error", running: "Running", unknown: "Unknown" }[job.result] || job.result;
    li.append(name, meta, chip);
    list.append(li);
  }
}

// ---- controls -----------------------------------------------------------------------------
async function command(button, path, body) {
  $("control-error").hidden = true;
  button.disabled = true;
  try { await api(path, { method: "POST", body }); }
  catch (error) { const el = $("control-error"); el.textContent = error.message; el.hidden = false; }
  finally { button.disabled = false; }
}
$("pause").onclick = (e) => command(e.currentTarget, "/api/job/pause");
$("resume").onclick = (e) => command(e.currentTarget, "/api/job/resume");
$("light").onclick = (e) => command(e.currentTarget, "/api/light", { on: !state.light });
$("cancel").onclick = () => $("confirm").showModal();
$("confirm").addEventListener("close", () => {
  if ($("confirm").returnValue === "yes") command($("cancel"), "/api/job/cancel", { confirm: true });
});

// ---- camera -------------------------------------------------------------------------------
function setCamera(on) {
  camOn = on;
  const img = $("cam");
  $("cam-error").hidden = true;
  if (on) { img.hidden = false; img.src = "/api/camera?t=" + Date.now(); }
  else { img.hidden = true; img.removeAttribute("src"); }
  $("cam-toggle").textContent = on ? "Hide camera" : "Show camera";
  $("cam-toggle").hidden = false;
  if (on) $("cam-toggle").hidden = true;
  img.onclick = () => setCamera(false);
}
$("cam-toggle").onclick = () => setCamera(true);
$("cam").onerror = () => {
  if (!camOn) return;
  setCamera(false);
  $("cam-error").textContent = "The camera is not available right now.";
  $("cam-error").hidden = false;
};
// Close the stream when the app is in the background so the printer isn't streaming to nobody.
document.addEventListener("visibilitychange", () => { if (document.hidden && camOn) setCamera(false); });

// ---- notifications ------------------------------------------------------------------------
function b64ToBytes(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}
async function pushSupported() { return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window; }
async function refreshBell() {
  const bell = $("bell");
  if (!(await pushSupported())) return;
  bell.hidden = false;
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  bell.textContent = sub ? "🔔" : "🔕";
  bell.title = sub ? "Notifications on (tap to turn off)" : "Turn on notifications";
}
$("bell").onclick = async () => {
  const reg = await navigator.serviceWorker.ready;
  const existing = await reg.pushManager.getSubscription();
  try {
    if (existing) {
      await api("/api/push/unsubscribe", { method: "POST", body: { endpoint: existing.endpoint } });
      await existing.unsubscribe();
    } else {
      if ((await Notification.requestPermission()) !== "granted") return;
      const { key } = await api("/api/push/key");
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
      await api("/api/push/subscribe", { method: "POST", body: sub.toJSON() });
    }
  } catch (error) { showBanner(error.message); }
  refreshBell();
};

// ---- live updates -------------------------------------------------------------------------
function connect() {
  const source = new EventSource("/api/events");
  source.onmessage = (event) => render(JSON.parse(event.data));
  source.onerror = () => {
    source.close();
    $("dot").className = "dot off";
    showBanner("Connection lost. Retrying…");
    setTimeout(connect, 3000);
  };
}

async function init() {
  const me = await api("/api/me");
  $("user").textContent = me.auth === "oidc" && me.user ? `Signed in as ${me.user} ·` : "";
  if (me.auth === "oidc") {
    $("logout").hidden = false; $("logout").textContent = "⎋";
    $("logout").onclick = async () => { await api("/auth/logout", { method: "POST" }); location.href = "/"; };
  }
  render(await api("/api/state"));
  connect();
  drawChart().catch(() => {}); loadHistory().catch(() => {});
  setInterval(() => drawChart().catch(() => {}), 15000);
  setInterval(() => loadHistory().catch(() => {}), 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { drawChart().catch(() => {}); loadHistory().catch(() => {}); } });
  if ("serviceWorker" in navigator) { await navigator.serviceWorker.register("/sw.js"); refreshBell(); }
}
init().catch((error) => { if (error.message !== "signed out") showBanner(error.message); });
