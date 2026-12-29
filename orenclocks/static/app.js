import { byId as $, element, jobPicker, entryRow } from "./ui.js";
import { management } from "./management.js";
import { pending, renderPending, saveAction, storagePrefix, uuid } from "./pending.js";
import { sessionControls } from "./session.js";
import { dial } from "./dial.js";

let session, currentEntry, clockTimer, displayZone;
let page = "clock";
let busy = false;
const admin = management({ get, request, write, reload, run, navigate });
const adminOnly = new Set(["jobs", "team", "setup"]);
const security = sessionControls({
  getSession: () => session, signIn, request, run, notice, announce: announceAuth, reload
});
const authChanges = typeof BroadcastChannel === "function" ? new BroadcastChannel("orenclocks-auth") : null;
const authEventKey = "orenclocks:auth-change";
// Every outstanding read, dialog and submission belongs to one signed-in
// browser session. A different tab can change its cookie at any time.
let authScope = new AbortController();
const tabs = Array.from($("tabs").children);
const requestedPage = () => tabs.find(tab => tab.pathname === location.pathname)?.dataset.page ?? "clock";
let navigationQueued = false;
const displayDeviceTime = dial($("device-dial"));
const displayTeamTime = dial($("org-dial"));
const deviceTime = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });

function tickDevice() {
  const now = new Date();
  displayDeviceTime(now);
  $("device-time").textContent = deviceTime.format(now);
}

// Treat transport errors and unrecognized responses as uncertain. Never auto-retry.
class ApiError extends Error {
  constructor(status, body) {
    super(body.message);
    this.status = status;
    this.code = body.error;
    this.choices = body.choices;
  }
}

const businessConflicts = new Set([
  "already_assigned", "already_clocked_in", "already_voided", "future_entry", "inactive_pair",
  "inactive_worker", "last_admin", "name_taken", "open_shift", "overlap", "self_lockout",
  "stale_settings", "stale_job_phases", "stale_entry", "stale_overtime", "timezone_changed", "unchanged_phase", "username_taken"
]);
const invalidRequests = new Set([
  "ambiguous_time", "empty_update", "invalid_active", "invalid_body", "invalid_display_name",
  "invalid_expected_end", "invalid_fold", "invalid_interval", "invalid_key", "invalid_name",
  "invalid_reason", "invalid_role", "invalid_time", "invalid_timezone", "missing_expected_end",
  "invalid_expected_settings", "missing_expected_settings", "nonexistent_time", "unchanged_entry"
]);

// A proxy can replace the reply even after the database commits. Discard a
// saved request only for a known result with the expected protocol markers.
function definitiveFailure(status, code, receipt) {
  if (status === 409 && code === "cancelled_key") return receipt === null;
  if (status === 409) return businessConflicts.has(code) && ["true", "false"].includes(receipt);
  if (receipt !== null) return false;
  if (status === 400) return invalidRequests.has(code);
  if (status === 404) return code === "not_found";
  if (status === 410) return code === "expired_key";
  return status === 422 && ["invalid_id", "invalid_pair", "invalid_username", "invalid_password", "invalid_email"].includes(code);
}

async function request(path, method = "GET", body, action, csrf = session?.csrf_token) {
  const headers = { Accept: "application/json" };
  if (body) headers["Content-Type"] = "application/json";
  if (csrf) headers["X-CSRF-Token"] = csrf;
  if (action) {
    headers["Idempotency-Key"] = action.key;
    // A legacy pending action has no generation. Never supply today's
    // generation for an earlier action, even if it has no surviving receipt.
    if (action.generation) headers["X-Orenclocks-Generation"] = action.generation;
  }
  const url = new URL("/api/" + path, location.origin);
  if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) throw new Error("Invalid path");
  const scope = authScope.signal;
  const timeout = AbortSignal.timeout(20000);
  const response = await fetch(url, {
    method, headers, credentials: "same-origin", cache: "no-store", redirect: "error",
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.any?.([scope, timeout]) ?? timeout
  });
  const data = response.status === 204 ? {} : await response.json();
  // This check also covers browsers without AbortSignal.any and a response
  // that finished downloading just as another tab changed the session.
  scope.throwIfAborted();
  const receipt = response.headers.get("Idempotency-Replayed");
  if (action && path !== "actions/reconcile" && response.ok && (![200, 201].includes(response.status) ||
      !["true", "false"].includes(receipt) || !data || typeof data !== "object" ||
      Array.isArray(data) || data.error || !Object.keys(data).length))
    throw new Error("Missing action receipt");
  const replay = receipt === "true";
  if (!response.ok) {
    if (typeof data?.message !== "string" || !data.message.trim() ||
        typeof data.error !== "string" || !data.error.trim()) throw new Error("Unexpected response");
    if (replay) data.message = "Original response · " + data.message;
    const error = new ApiError(response.status, data);
    const id = response.headers.get("X-Request-ID");
    error.support = response.status >= 500 && /^[0-9a-f]{32}$/.test(id) ? " Request ID " + id : "";
    error.message += error.support;
    error.definitive = definitiveFailure(response.status, data.error, receipt);
    throw error;
  }
  return { data, replay };
}

async function get(path) {
  return (await request(path)).data;
}

function notice(message = "", error = false) {
  $("notice").textContent = message;
  $("notice").classList.toggle("error", error);
  if (message) $("notice").scrollIntoView({ block: "nearest" });
}

function signIn() {
  authScope.abort();
  security.clear();
  authScope = new AbortController();
  navigationQueued = false;
  clearInterval(clockTimer);
  session = currentEntry = displayZone = null;
  page = "clock";
  document.title = "Sign in · Orenclocks";
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  for (const tab of tabs) $(tab.dataset.page).hidden = true;
  $("workspace").hidden = $("account").hidden = $("tabs").hidden = true;
  $("signin").hidden = false;
  tickDevice();
  clockTimer = setInterval(tickDevice, 1000);
  for (const form of document.forms) form.reset();
  admin.reset();
  for (const selector of document.querySelectorAll("select[name=job_id], select[name=phase_id], select[name=worker_id]"))
    selector.replaceChildren();
  for (const id of ["entries", "crew", "totals", "users", "pending",
                    "on-clock", "off-clock", "checked", "on-count", "off-count", "bounds",
                    "crew-person", "crew-shift", "current-job", "current-phase", "started",
                    "edit-job", "edit-zone", "correction-error", "user-heading", "person", "org", "zone"]) {
    $(id).replaceChildren();
  }
}

function reportError(error, fallback) {
  if (error.status === 401 || error.code === "csrf") signIn();
  notice(error instanceof ApiError ? error.message : fallback, true);
}

async function run(task) {
  if (busy) return;
  const scope = authScope.signal;
  busy = document.body.inert = true;
  notice();
  try {
    await task();
  } catch (error) {
    if (scope.aborted) return;
    reportError(error, "Could not reach Orenclocks. Check your connection and try again.");
  } finally {
    busy = document.body.inert = false;
    if (navigationQueued) {
      navigationQueued = false;
      reload();
    }
  }
}

function showPending() {
  renderPending({
    session, zone: displayZone, run, notice,
    retry: action => submit(action),
    resolve: async key => (await request("actions/reconcile", "POST", {}, { key })).data.state,
    refresh: async () => {
      showPending();
      await loadPage();
    }
  });
}

async function submit(action, original, onInvalid, onSaved) {
  const scope = authScope.signal;
  const storageKey = storagePrefix(session) + action.key;
  const body = { ...action.payload };
  if (action.secret) body[action.secret] = original;
  try {
    const result = await request(action.path, action.method, body, action);
    localStorage.removeItem(storageKey);
    if (onSaved && !scope.aborted) onSaved(result.data);
    notice(result.replay ? "Original response · " + action.label + " was already recorded."
                          : action.label + " saved.");
  } catch (error) {
    if (scope.aborted) return;
    // Keep the punch or reconciliation reference across uncertain responses.
    if (error.definitive) {
      localStorage.removeItem(storageKey);
      if (session && !navigationQueued && onInvalid &&
          ([400, 422].includes(error.status) || ["future_entry", "overlap"].includes(error.code))) {
        showPending();
        onInvalid(error);
        return;
      }
    }
    if (error.status === 409 && error.code === "generation_changed")
      notice("No matching receipt survived recovery. Check the records with an administrator before resolving this request.", true);
    else if (error.status === 409 && error.code === "key_mismatch")
      notice(error.message + " Check the original request. Your retry is still saved.", true);
    else if (!error.definitive && error.status !== 401 && error.status !== 403)
      notice("No confirmed response. This device saved a reference. Review the unconfirmed action below." + (error.support ?? ""), true);
    else reportError(error, "Review the unconfirmed action below.");
  }
  if (session) {
    showPending();
    await loadPage();
  }
}

function write(label, path, payload, method = "POST", onInvalid, onSaved) {
  return run(async () => {
    if (!session || !uuid.test(session.generation)) {
      notice("Refresh the page before submitting. Nothing was sent.", true);
      return;
    }
    if (!$("pending").hidden) {
      notice("Resolve the unconfirmed action above before starting another.", true);
      return;
    }
    const secret = Object.hasOwn(payload, "password") ? "password" :
      Object.hasOwn(payload, "reason") ? "reason" : null;
    const action = { label, path, payload: { ...payload }, method, secret, generation: session.generation,
                     key: crypto.randomUUID(), time: Date.now() };
    if (secret) delete action.payload[secret];
    try {
      if (pending(session).length) {
        showPending();
        return;
      }
      saveAction(session, action);
    } catch {
      notice("Could not save this request in browser storage. Nothing was sent.", true);
      return;
    }
    await submit(action, payload[secret], onInvalid, onSaved);
  });
}

function renderClock({ entry, server_time }, { jobs }, { entries }) {
  currentEntry = entry;
  const zone = displayZone;
  const fmt = new Intl.DateTimeFormat("en-US", { timeZone: zone, hour: "numeric", minute: "2-digit" });
  const offset = Date.parse(server_time) - performance.now();
  const cutoff = Date.parse(entry?.auto_close_at);
  const tick = () => {
    const now = new Date(offset + performance.now());
    displayTeamTime(now, zone);
    $("now").textContent = fmt.format(now);
    $("date").textContent = now.toLocaleDateString("en-US", { timeZone: zone, dateStyle: "full" });
    // A background request would renew an unattended user's session.
    // Only a server response can confirm whether the shift actually closed.
    if (now >= cutoff) {
      $("status").textContent = "Refresh to check clock-out";
      $("status").classList.remove("in");
    }
  };
  $("status").textContent = entry ? "Clocked in" : "Clocked out";
  $("status").classList.toggle("in", Boolean(entry));
  tick();
  clockTimer = setInterval(tick, 1000);
  $("active").hidden = !entry;
  $("start").hidden = Boolean(entry);
  $("cancel").hidden = !entry;
  $("clock-in").textContent = entry ? "Switch phase" : "Clock in";
  if (entry) {
    $("current-job").textContent = entry.job_name;
    $("current-phase").textContent = entry.phase_name;
    $("started").textContent = "Since " + new Date(entry.started_at).toLocaleString("en-US", {
      timeZone: zone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit"
    });
    if (entry.auto_close_at) $("started").textContent += " · Auto clock-out " +
      new Date(cutoff).toLocaleString("en-US", {
        timeZone: zone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short"
      });
  }
  const available = jobs.filter(job => job.phases.length);
  const choices = entry ? available.filter(job => job.id === entry.job_id) : available;
  $("change-phase").hidden = !choices.some(job => job.phases.some(p => p.id !== entry?.phase_id));
  $("empty-catalog").hidden = Boolean(choices.length);
  $("clock-in").disabled = !choices.length;
  jobPicker($("start"), choices, entry?.job_id, null, entry?.phase_id);
  $("entries").replaceChildren(...entries.map(row => entryRow(row, zone)));
  if (!entries.length) $("entries").append(element("li", "Your first shift will appear here.", "subtle"));
}

function supportedZone(timezone) {
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: timezone });
    return true;
  } catch {
    return false;
  }
}

async function loadPage(expected = session) {
  const locked = security.locked();
  if (locked) {
    signIn();
    if (locked === "pending") notice("Screen locked. Server sign-out is still unconfirmed. Sign in to replace the old session.", true);
    return;
  }
  const scope = authScope.signal;
  clearInterval(clockTimer);
  $("loading").hidden = false;
  for (const tab of $("tabs").children) $(tab.dataset.page).hidden = true;
  try {
    const next = await get("session");
    if (expected && (expected.user.org_id !== next.user.org_id || expected.user.id !== next.user.id ||
        expected.csrf_token !== next.csrf_token)) {
      signIn();
      notice("The account changed in another tab. Reload to check who is signed in.", true);
      return;
    }
    session = next;
    security.activity();
    $("security").hidden = true;
    $("password-form").reset();
    $("person").disabled = false;
    const user = session.user;
    const isAdmin = user.role === "admin";
    const canReview = isAdmin || user.role === "manager";
    page = requestedPage();
    if ((adminOnly.has(page) && !isAdmin) || (page !== "clock" && !canReview)) {
      page = "clock";
      history.replaceState(null, "", "/");
    }
    $("person").textContent = user.display_name;
    if (user.must_change_password) return security.showPassword();
    $("org").textContent = user.organization;
    const supported = supportedZone(user.timezone);
    displayZone = supported ? user.timezone : "UTC";
    $("zone").textContent = supported ? displayZone.replaceAll("_", " ") : "UTC · Organization zone unavailable";
    clearInterval(clockTimer);
    $("signin").hidden = true;
    $("workspace").hidden = $("account").hidden = false;
    $("tabs").hidden = !canReview;
    for (const tab of $("tabs").children) {
      const name = tab.dataset.page;
      tab.hidden = adminOnly.has(name) ? !isAdmin : name !== "clock" && !canReview;
      tab.removeAttribute("aria-current");
      if (name === page) {
        tab.setAttribute("aria-current", "page");
        $("title").textContent = tab.textContent;
        document.title = tab.textContent + " · Orenclocks";
      }
    }
    showPending();
    // Keep personal punches and admin recovery available on older installs.
    // Never silently display or edit a local report in the fallback zone.
    if (!supported) {
      const help = isAdmin ? "Choose another time zone in Settings." : "Ask an administrator to update the zone.";
      notice("This browser cannot display " + user.timezone + ". The personal clock uses UTC. " + help, true);
      if (["reports", "board", "audit"].includes(page)) return;
    }
    if (page === "clock") {
      renderClock(...await Promise.all([get("status"), get("catalog"), get("entries")]));
    } else {
      await admin[page](user);
    }
    if (!scope.aborted && !navigationQueued) $(page).hidden = false;
  } catch (error) {
    if (scope.aborted) return;
    const anonymous = !session;
    if (anonymous || error.status === 401) signIn();
    if (error.status !== 401 || !anonymous) {
      reportError(error, "Could not refresh the current records. Check your connection and refresh.");
    }
    if (["reports", "audit"].includes(page) && [400, 404].includes(error.status)) {
      admin.clearResults(page);
      $(page).hidden = false;
    }
  } finally {
    $("loading").hidden = true;
  }
}

function reload() {
  return run(loadPage);
}

function announceAuth(change) {
  if (authChanges) authChanges.postMessage(change);
  else {
    // Storage events also reach other tabs on browsers without BroadcastChannel.
    try { localStorage.setItem(authEventKey, change + Date.now()); } catch { /* Storage disabled. */ }
  }
}

function otherTabChanged() {
  // A first session read can be in flight before session has been populated.
  if (session || busy) {
    signIn();
    notice("Your session changed in another tab. Reload or sign in again.", true);
  }
}

$("login").onsubmit = event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target));
  event.target.elements.password.value = "";
  run(async () => {
    const result = await request("login", "POST", data);
    security.unlock();
    announceAuth("login");
    await loadPage(result.data);
  });
};
function navigate(name) {
  const tab = tabs.find(item => item.dataset.page === name);
  if (!tab || tab.hidden) return;
  if (location.pathname !== tab.pathname) history.pushState(null, "", tab.pathname);
  reload();
}
$("refresh").onclick = () => { if (admin.canLeave()) reload(); };
for (const tab of tabs) {
  tab.onclick = event => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (admin.canLeave()) navigate(tab.dataset.page);
  };
}
window.addEventListener("popstate", () => {
  if (!busy && !admin.canLeave()) {
    history.pushState(null, "", "/jobs");
    return;
  }
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  if (busy) navigationQueued = true;
  else reload();
});
$("change-phase").onclick = () => {
  $("active").hidden = true;
  $("start").hidden = false;
  $("start").elements.phase_id.focus();
};
$("cancel").onclick = () => {
  $("active").hidden = false;
  $("start").hidden = true;
};
$("start").onsubmit = event => {
  event.preventDefault();
  const { job_id, phase_id } = event.target.elements;
  const data = { job_id: Number(job_id.value), phase_id: Number(phase_id.value) };
  if (!data.job_id || !data.phase_id) return;
  if (currentEntry) write("Phase change", "switch", { ...data, entry_id: currentEntry.id });
  else write("Clock-in", "clock-in", data);
};
$("clock-out").onclick = () => write("Clock-out", "clock-out", { entry_id: currentEntry.id });
window.addEventListener("storage", event => {
  if (event.key === authEventKey) otherTabChanged();
  else if (session && event.key?.startsWith(storagePrefix(session))) showPending();
});
authChanges?.addEventListener("message", otherTabChanged);
reload();
