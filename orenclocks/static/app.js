import { byId as $, element, button, jobPicker, entryRow } from "./ui.js";
import { management } from "./management.js";
import { dial } from "./dial.js";

let session, currentEntry, clockTimer;
let page = "clock";
let busy = false;
const admin = management({ get, write, reload, run });
const authChanges = typeof BroadcastChannel === "function" ? new BroadcastChannel("orenclocks-auth") : null;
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

async function request(path, method = "GET", body, key) {
  const headers = { Accept: "application/json" };
  if (body) headers["Content-Type"] = "application/json";
  if (body && session) headers["X-CSRF-Token"] = session.csrf_token;
  if (key) headers["Idempotency-Key"] = key;
  const url = new URL("/api/" + path, location.origin);
  if (url.origin !== location.origin || !url.pathname.startsWith("/api/")) throw new Error("Invalid path");
  const response = await fetch(url, {
    method, headers, credentials: "same-origin", cache: "no-store", redirect: "error",
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(20000)
  });
  const data = response.status === 204 ? {} : await response.json();
  const receipt = response.headers.get("Idempotency-Replayed");
  if (key && response.ok && (![200, 201].includes(response.status) || !["true", "false"].includes(receipt)))
    throw new Error("Missing action receipt");
  const replay = receipt === "true";
  if (!response.ok) {
    if (!data.message || !data.error) throw new Error("Unexpected response");
    if (replay) data.message = "Original response · " + data.message;
    throw new ApiError(response.status, data);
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
  clearInterval(clockTimer);
  session = currentEntry = null;
  page = "clock";
  document.title = "Sign in · Orenclocks";
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  for (const tab of tabs) $(tab.dataset.page).hidden = true;
  $("workspace").hidden = $("account").hidden = $("tabs").hidden = true;
  $("signin").hidden = false;
  tickDevice();
  clockTimer = setInterval(tickDevice, 1000);
  for (const form of document.forms) form.reset();
  admin.board.reset();
  for (const selector of document.querySelectorAll("select[name=job_id], select[name=phase_id], select[name=worker_id]"))
    selector.replaceChildren();
  for (const id of ["entries", "crew", "totals", "users", "jobs", "phases", "pairs", "pending",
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
  busy = document.body.inert = true;
  notice();
  try {
    await task();
  } catch (error) {
    reportError(error, "Could not reach Orenclocks. Check your connection and try again.");
  } finally {
    busy = document.body.inert = false;
    if (navigationQueued) {
      navigationQueued = false;
      reload();
    }
  }
}

// Separate records per key avoid clobbering work from another tab. Never store
// credentials, CSRF tokens, or free-text correction notes in browser storage.
function prefix() {
  return "orenclocks:v1:" + session.user.org_id + ":" + session.user.id + ":";
}

// Browser storage is untrusted. Only reconstruct the operations this client
// can create. Reject path traversal, query strings, URL escapes and bad keys.
function validAction({ method, path, key, secret, payload }) {
  if (typeof path !== "string" || !payload || typeof payload !== "object" ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(key)) return false;
  if (method === "POST") {
    if (path === "admin/users") return secret === "password";
    if (["management/entries", "management/clock-in", "management/clock-out"].includes(path)
        || /^entries\/[1-9]\d*\/(correct|void)$/.test(path))
      return secret === "reason";
    return !secret && ["clock-in", "clock-out", "switch", "admin/jobs", "admin/phases",
      "management/job-phases"].includes(path);
  }
  if (method === "PATCH") {
    if (/^admin\/users\/[1-9]\d*$/.test(path)) return !secret || secret === "password";
    return !secret && (path === "admin/organization" || /^admin\/(jobs|phases)\/[1-9]\d*$/.test(path));
  }
  return !secret && method === "PUT" && path === "admin/job-phases";
}

function pending() {
  return Object.keys(localStorage)
    .filter(key => key.startsWith(prefix()))
    .map(key => {
      const action = JSON.parse(localStorage.getItem(key));
      if (key !== prefix() + action.key || !validAction(action)) throw new Error("Invalid pending action");
      return action;
    });
}

function showPending() {
  const box = $("pending");
  box.replaceChildren();
  box.hidden = false;
  if (!crypto.randomUUID) {
    box.textContent = "Use HTTPS or localhost to submit actions safely.";
    return;
  }
  let actions;
  try {
    actions = pending();
  } catch {
    box.textContent = "Browser storage is unavailable. Enable site storage to submit an action safely.";
    return;
  }
  box.hidden = !actions.length;
  for (const action of actions) {
    const form = element("form", undefined, "stack");
    form.method = "post";
    const when = new Date(action.time).toLocaleString("en-US", { timeZone: session.user.timezone });
    form.append(element("strong", "Unconfirmed · " + action.label + " · " + when),
      element("p", "Check the current records first. If the request never arrived, retrying will apply it now."));
    if (action.secret) {
      const label = element("label", action.secret === "password"
        ? "Re-enter the original password" : "Re-enter the original reason");
      const input = element("input");
      if (action.secret === "password") input.type = "password";
      input.autocomplete = "off";
      input.required = true;
      input.name = "original";
      label.append(input);
      form.append(label);
    }
    const controls = element("div", undefined, "line");
    controls.append(element("button", "Retry same request", "primary"), button("Discard retry", () => {
      if (confirm("Remove the saved retry? This cannot cancel a change already made on the server.")) {
        localStorage.removeItem(prefix() + action.key);
        showPending();
      }
    }));
    form.append(controls);
    form.onsubmit = event => {
      event.preventDefault();
      run(() => submit(action, form.elements.original?.value, true));
    };
    box.append(form);
  }
}

async function submit(action, original, retry = false, onInvalid) {
  if (!validAction(action)) throw new Error("Invalid pending action");
  const storageKey = prefix() + action.key;
  const body = { ...action.payload };
  if (action.secret) body[action.secret] = original;
  try {
    const result = await request(action.path, action.method, body, action.key);
    localStorage.removeItem(storageKey);
    notice(result.replay ? "Original response · " + action.label + " was already recorded."
                          : action.label + " saved.");
  } catch (error) {
    // Authentication may be restored later. Retain the exact action across a
    // login, timeout or server error. An invalid or expired key cannot be reused.
    // Re-entering the reason cannot repair a skipped or repeated minute.
    // A confirmed time validation failure requires a newly reviewed action.
    const invalidTime = error.status === 400 &&
      ["nonexistent_time", "ambiguous_time", "invalid_fold", "invalid_time", "invalid_interval"].includes(error.code);
    const retryInput = retry && action.secret && !invalidTime && [400, 422].includes(error.status);
    if (!retryInput && [400, 404, 409, 410, 422].includes(error.status) && error.code !== "key_mismatch") {
      localStorage.removeItem(storageKey);
      if (session && !navigationQueued && onInvalid &&
          ([400, 422].includes(error.status) || ["future_entry", "overlap"].includes(error.code))) {
        showPending();
        onInvalid(error);
        return;
      }
    }
    if (retry && invalidTime)
      notice("Time was not saved. Reopen the form in Reports. " + error.message, true);
    else reportError(error, "No confirmed response. The original request is saved on this device.");
  }
  if (session) {
    showPending();
    await loadPage();
  }
}

function write(label, path, payload, method = "POST", onInvalid) {
  return run(async () => {
    if (!$("pending").hidden) {
      notice("Resolve the unconfirmed action above before starting another.", true);
      return;
    }
    const secret = Object.hasOwn(payload, "password") ? "password" :
      Object.hasOwn(payload, "reason") ? "reason" : null;
    const action = { label, path, payload: { ...payload }, method, secret,
                     key: crypto.randomUUID(), time: Date.now() };
    if (secret) delete action.payload[secret];
    try {
      if (pending().length) {
        showPending();
        return;
      }
      localStorage.setItem(prefix() + action.key, JSON.stringify(action));
    } catch {
      notice("Could not save this request in browser storage. Nothing was sent.", true);
      return;
    }
    await submit(action, payload[secret], false, onInvalid);
  });
}

function renderClock({ entry, server_time }, { jobs }, { entries }) {
  currentEntry = entry;
  const zone = session.user.timezone;
  const fmt = new Intl.DateTimeFormat("en-US", { timeZone: zone, hour: "numeric", minute: "2-digit" });
  const offset = Date.parse(server_time) - performance.now();
  const tick = () => {
    const now = new Date(offset + performance.now());
    displayTeamTime(now, zone);
    $("now").textContent = fmt.format(now);
    $("date").textContent = now.toLocaleDateString("en-US", { timeZone: zone, dateStyle: "full" });
  };
  tick();
  clockTimer = setInterval(tick, 1000);
  $("status").textContent = entry ? "Clocked in" : "Clocked out";
  $("status").classList.toggle("in", Boolean(entry));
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

async function loadPage() {
  clearInterval(clockTimer);
  $("loading").hidden = false;
  for (const tab of $("tabs").children) $(tab.dataset.page).hidden = true;
  try {
    const next = await get("session");
    if (session && (session.user.org_id !== next.user.org_id || session.user.id !== next.user.id)) {
      signIn();
      notice("The account changed in another tab. Reload to check who is signed in.", true);
      return;
    }
    session = next;
    const user = session.user;
    const isAdmin = user.role === "admin";
    const canReview = isAdmin || user.role === "manager";
    page = requestedPage();
    if ((page === "setup" && !isAdmin) || (page !== "clock" && !canReview)) {
      page = "clock";
      history.replaceState(null, "", "/");
    }
    $("person").textContent = user.display_name;
    $("org").textContent = user.organization;
    $("zone").textContent = user.timezone.replaceAll("_", " ");
    clearInterval(clockTimer);
    $("signin").hidden = true;
    $("workspace").hidden = $("account").hidden = false;
    $("tabs").hidden = !canReview;
    for (const tab of $("tabs").children) {
      const name = tab.dataset.page;
      tab.hidden = name === "setup" ? !isAdmin : name !== "clock" && !canReview;
      tab.removeAttribute("aria-current");
      if (name === page) {
        tab.setAttribute("aria-current", "page");
        $("title").textContent = tab.textContent;
        document.title = tab.textContent + " · Orenclocks";
      }
    }
    showPending();
    if (page === "clock") {
      renderClock(...await Promise.all([get("status"), get("catalog"), get("entries")]));
    } else {
      await admin[page](user);
    }
    $(page).hidden = false;
  } catch (error) {
    const anonymous = !session;
    if (anonymous || error.status === 401) signIn();
    if (error.status !== 401 || !anonymous) {
      reportError(error, "Could not refresh the current records. Check your connection and refresh.");
    }
    if (page === "reports" && error.status === 400) {
      $("reports").hidden = false;
      $("download").hidden = $("missed").hidden = true;
      $("bounds").textContent = "";
      $("crew").replaceChildren();
      $("totals").replaceChildren();
    }
  } finally {
    $("loading").hidden = true;
  }
}

function reload() {
  return run(loadPage);
}

$("login").onsubmit = event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target));
  event.target.elements.password.value = "";
  run(async () => {
    await request("login", "POST", data);
    authChanges?.postMessage("login");
    await loadPage();
  });
};
$("logout").onclick = () => run(async () => {
  await request("logout", "POST", {});
  authChanges?.postMessage("logout");
  signIn();
});
$("refresh").onclick = reload;
for (const tab of tabs) {
  tab.onclick = event => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (location.pathname !== tab.pathname) history.pushState(null, "", tab.pathname);
    reload();
  };
}
window.addEventListener("popstate", () => {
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
window.addEventListener("storage", () => { if (session) showPending(); });
authChanges?.addEventListener("message", () => {
  if (session) {
    signIn();
    notice("Your session changed in another tab. Reload or sign in again.", true);
  }
});
window.addEventListener("pageshow", event => { if (event.persisted) reload(); });
reload();
