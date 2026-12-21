// Run with node --test tests/browser.cjs and Playwright. No server or database needed.
const { before, after, test } = require("node:test");
const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const path = require("node:path");
const { chromium } = require("playwright");

const root = path.join(__dirname, "..", "orenclocks");
const origin = "http://localhost";
const now = "2025-06-12T12:00:00Z";
let browser;
before(async () => {
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined });
});
after(async () => browser?.close());

async function fixture(t, role = "worker", timezone = "America/New_York", site = origin) {
  const context = await browser.newContext({ serviceWorkers: "block" });
  context.setDefaultTimeout(5000);
  const errors = [];
  t.after(async () => {
    await context.close();
    assert.deepEqual(errors, []);
  });
  context.on("page", page => page.on("pageerror", error => errors.push(error.message)));
  const session = {
    user: { id: 1, org_id: 1, organization: "Workshop", display_name: "Lee", role, timezone },
    csrf_token: randomUUID(), generation: randomUUID()
  };
  const api = {
    session, logout: { signed_out: true },
    status: { entry: null, server_time: now }, entries: { entries: [] },
    catalog: { jobs: [{ id: 7, name: "Library", phases: [{ id: 9, name: "Wiring" }] }] },
    "admin/jobs": { jobs: [] }, "admin/phases": { phases: [] },
    "admin/users": { users: [] }, "admin/job-phases": { job_phases: [] },
    "management/entries": {
      rows: [], entries: [], workers: [], timezone, as_of: now,
      summary: { worker: null, total_hours: 0, entry_count: 0, distinct_workers: 0, open_count: 0 }
    }
  };
  // No fallthrough to a network service, including for unexpected requests.
  await context.route("**/*", route => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (url.origin === site) {
      if (["/", "/board", "/reports", "/audit", "/setup"].includes(p))
        return route.fulfill({ path: path.join(root, "templates", "index.html") });
      if (/^\/static\/(fonts\/)?[\w-]+\.(js|css|svg|woff2)$/.test(p))
        return route.fulfill({ path: path.join(root, p.slice(1)) });
      const key = p.slice(5);
      if (p.startsWith("/api/") && Object.hasOwn(api, key)) {
        const handler = api[key];
        return typeof handler === "function" ? handler(route) : route.fulfill({ json: handler });
      }
    }
    errors.push("Unexpected request " + p);
    return route.abort();
  });
  return { page: await context.newPage(), api, session };
}

const idle = page => page.waitForFunction(() => !document.body.inert && document.querySelector("#loading").hidden);

test("a delayed session read cannot reopen a signed-out tab", async t => {
  const { page, session } = await fixture(t);
  const other = await page.context().newPage();
  for (const tab of [page, other]) {
    await tab.goto(origin);
    await tab.waitForSelector("#clock");
  }
  let release;
  const hold = new Promise(resolve => { release = resolve; });
  await page.route("**/api/session", async route => {
    await hold;
    await route.fulfill({ json: session });
  });
  const inFlight = page.waitForRequest("**/api/session");
  await page.click("#refresh");
  await inFlight;
  try {
    await other.click("#logout");
    await page.waitForSelector("#signin");
  } finally {
    release();
  }
  await idle(page);
  assert.equal(await page.isVisible("#workspace"), false);
  assert.equal(await page.textContent("#person"), "");
});

test("unknown conflicts preserve the exact action and its original generation", async t => {
  const { page, api, session } = await fixture(t);
  const attempts = [];
  const generation = session.generation;
  api["clock-in"] = route => {
    const request = route.request();
    const h = request.headers();
    attempts.push([h["idempotency-key"], h["x-orenclocks-generation"], request.postDataJSON()]);
    if (attempts.length === 1)
      return route.fulfill({ status: 409, json: { error: "proxy", message: "Unknown outcome" } });
    if (attempts.length === 2)
      return route.fulfill({ status: 409, json: { error: "generation_changed", message: "Check history" } });
    return route.fulfill({ status: 201, headers: { "Idempotency-Replayed": "true" }, json: { entry: { id: 8 } } });
  };
  await page.goto(origin);
  await page.selectOption("#start [name=job_id]", "7");
  await page.selectOption("#start [name=phase_id]", "9");
  await page.click("#clock-in");
  await idle(page);
  session.generation = randomUUID();
  await page.reload();
  await page.click("#pending button.primary");
  await idle(page);
  assert.match(await page.textContent("#notice"), /administrator/);
  await page.click("#pending button.primary");
  await idle(page);
  assert.ok(attempts[0][0]);
  assert.equal(attempts[0][1], generation);
  assert.deepEqual(attempts, [attempts[0], attempts[0], attempts[0]]);
  assert.equal(await page.isVisible("#pending"), false);
});

test("supervisors see distinct worker IDs and only eligible adjustment targets", async t => {
  const { page, api } = await fixture(t, "manager");
  api["management/entries"].workers = [
    { worker_id: 1, worker_name: "Lee", active: true, can_audit: false },
    { worker_id: 2, worker_name: "Sam", active: true, can_audit: true },
    { worker_id: 3, worker_name: "Sam", active: true, can_audit: true },
    { worker_id: 4, worker_name: "Owner", active: true, can_audit: false }
  ];
  await page.goto(origin + "/reports");
  await page.click("#missed");
  const labels = await page.locator("#worker-label option:not([value=''])").allTextContents();
  assert.deepEqual(labels, ["#2 · Sam", "#3 · Sam"]);
});

test("unsupported zones leave personal punches and Setup available", async t => {
  const { page } = await fixture(t, "admin", "Unsupported/Zone");
  await page.goto(origin);
  await page.waitForSelector("#clock-in");
  assert.match(await page.textContent("#zone"), /UTC/);
  await page.click("[data-page=setup]");
  await page.waitForSelector("#organization");
  assert.equal(await page.inputValue("#organization [name=timezone]"), "Unsupported/Zone");
});

test("one worker controls totals, downloads, missed time and the history link", async t => {
  const { page, api } = await fixture(t, "manager");
  const worker = { worker_id: 9, worker_name: "Sam", active: true, can_audit: true };
  const entry = { ...worker, id: 43, started_at: now, ended_at: "2025-06-12T15:00:00Z",
    job_name: "Library", phase_name: "Wiring", can_revise: true };
  const data = api["management/entries"];
  api["management/entries"] = route => {
    const id = new URL(route.request().url()).searchParams.get("worker_id");
    assert.ok(id === null || id === "9");
    return route.fulfill({ json: { ...data, workers: [worker], entries: [entry],
      summary: { ...data.summary, worker: id ? worker : null, total_hours: 3, entry_count: 1 } } });
  };
  api["entries/43/history"] = { timezone: data.timezone, events: [{
    ...worker, entity_id: "42", entity_type: "time_entry", action: "entry.correct",
    occurred_at: now, actor_id: 1, actor_name: "Lee", reason: "Confirmed by <crew>",
    before: { ...entry, id: 42, ended_at: null }, after: entry
  }] };
  await page.goto(origin + "/reports");
  await page.waitForSelector("#download");
  assert.equal(await page.isVisible("#itemized"), false);
  await page.selectOption("#period [name=worker_id]", "9");
  assert.equal(await page.isVisible("#download"), false);
  await page.click("#period button");
  await page.waitForSelector("#itemized");
  assert.match(await page.textContent("#report-summary"), /Sam · #9.*3.00 h/);
  for (const id of ["#download", "#itemized"])
    assert.match(await page.getAttribute(id, "href"), /worker_id=9/);
  await page.click("#missed");
  assert.equal(await page.inputValue("#correction [name=worker_id]"), "9");
  await page.click("#close");
  await page.click("#crew button:text('History')");
  await page.waitForSelector("#timeline[open]");
  assert.match(await page.textContent("#timeline"), /Confirmed by <crew>.*Before · #42.*After · #43/);
  assert.equal(await page.locator("#timeline crew").count(), 0);
  await page.click("#timeline-close");
  await page.click("#logout");
  await page.waitForSelector("#signin");
  for (const selector of ["#timeline-list", "#report-summary", "#period select"])
    assert.equal(await page.textContent(selector), "");
  assert.equal(await page.getAttribute("#itemized", "href"), null);
});

test("history keeps its filters across pages and clears sensitive notes on logout", async t => {
  const { page, api } = await fixture(t, "manager");
  const worker = { worker_id: 7, worker_name: "Riley", active: false };
  api["management/audit"] = route => {
    const params = new URL(route.request().url()).searchParams;
    assert.equal(params.get("kind"), null);
    const older = params.has("before");
    if (older) {
      assert.equal(params.get("worker_id"), "7");
      assert.equal(params.get("before"), "52");
    }
    return route.fulfill({ json: { workers: [worker], timezone: "America/New_York",
      next_before: older ? null : 52, events: [{ ...worker, entity_id: "44",
        entity_type: "time_entry", action: older ? "clock-in.open" : "entry.void",
        actor_id: 1, actor_name: "Lee", reason: "Crew confirmation", occurred_at: now }] } });
  };
  await page.goto(origin + "/audit");
  await page.waitForSelector("#older");
  assert.equal(await page.isVisible("#history-kind"), false);
  assert.match(await page.textContent("#audit-period [name=worker_id]"), /Inactive/);
  await page.selectOption("#audit-period [name=worker_id]", "7");
  await page.click("#audit-period button");
  await page.click("#older");
  await idle(page);
  assert.match(await page.textContent("#audit-list"), /Entry voided.*Clocked in/);
  assert.equal(await page.isVisible("#older"), false);
  api["management/audit"] = { events: [], workers: [], timezone: "America/New_York" };
  await page.click("#refresh");
  await idle(page);
  assert.match(await page.textContent("#audit-bounds"), /no longer available/);
  assert.equal(await page.inputValue("#audit-period [name=worker_id]"), "");
  assert.equal(await page.textContent("#audit-list"), "");
  await page.click("#logout");
  await page.waitForSelector("#signin");
  assert.equal(await page.textContent("#audit-list"), "");
  assert.equal(await page.textContent("#audit-bounds"), "");
});

test("worker cannot open History and server errors show a support ID", async t => {
  const { page, api } = await fixture(t);
  await page.goto(origin + "/audit");
  await page.waitForSelector("#clock");
  assert.equal(await page.isVisible("[data-page=audit]"), false);
  const id = randomUUID().replaceAll("-", "");
  api.status = route => route.fulfill({ status: 503, headers: { "X-Request-ID": id },
    json: { error: "database_unavailable", message: "Try again." } });
  await page.click("#refresh");
  await idle(page);
  assert.equal(await page.textContent("#notice"), "Try again. Request ID " + id);
});

test("lost sign-out reply immediately conceals history and reload cannot reuse the old session", async t => {
  const { page, api } = await fixture(t, "manager");
  api["management/audit"] = { events: [{ id: 1, action: "entry.record", entity_id: "1", actor_id: 1,
    actor_name: "Lee", worker_id: 2, worker_name: "Pat", reason: "Fictional note", occurred_at: now }],
    workers: [], timezone: "America/New_York" };
  let fail;
  const wait = new Promise(resolve => { fail = resolve; });
  api.logout = async route => { await wait; return route.abort("failed"); };
  await page.goto(origin + "/audit");
  await page.waitForSelector("#audit-list .reason");
  await page.click("#logout");
  try {
    await page.waitForSelector("#signin");
    assert.equal(await page.textContent("#audit-list"), "");
  } finally { fail(); }
  await idle(page);
  assert.match(await page.textContent("#notice"), /unconfirmed/);
  await page.reload();
  await page.waitForSelector("#signin");
  assert.equal(await page.isVisible("#workspace"), false);
});

test("an expired idle screen locks and a suspended tab rechecks authorization", async t => {
  const { page, api } = await fixture(t);
  await page.clock.install({ time: new Date(now) });
  await page.goto(origin);
  await page.waitForSelector("#clock");
  await page.clock.fastForward(15 * 60 * 1000 + 1000);
  await page.waitForSelector("#signin");
  assert.match(await page.textContent("#notice"), /inactivity/);
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForSelector("#clock");
  api.session = route => route.fulfill({ status: 401, json: { error: "unauthorized", message: "Signed out" } });
  await page.evaluate(() => {
    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
  });
  await page.waitForSelector("#signin");
  assert.equal(await page.textContent("#person"), "");
});

test("a damaged record can be resolved without losing a valid personal punch", async t => {
  const { page, api, session } = await fixture(t);
  const broken = randomUUID(), valid = randomUUID();
  await page.goto(origin);
  await page.waitForSelector("#clock");
  await page.evaluate(({ broken, valid, generation }) => {
    const prefix = "orenclocks:v1:1:1:";
    localStorage.setItem(prefix + broken, "{");
    localStorage.setItem(prefix + valid, JSON.stringify({ key: valid, time: Date.now(), label: "Morning",
      generation, path: "clock-in", method: "POST", payload: { job_id: 7, phase_id: 9 } }));
  }, { broken, valid, generation: session.generation });
  let reconciled;
  api["actions/reconcile"] = route => {
    reconciled = route.request().headers()["idempotency-key"];
    return route.fulfill({ json: { state: "cancelled" } });
  };
  let replayed;
  api["clock-in"] = route => {
    replayed = route.request().headers()["idempotency-key"];
    return route.fulfill({ status: 201, headers: { "Idempotency-Replayed": "true" }, json: { id: 3 } });
  };
  await page.reload();
  await page.getByText("Damaged saved request").waitFor();
  page.once("dialog", dialog => dialog.accept());
  await page.locator("#pending > div").filter({ hasText: "Damaged" }).getByRole("button").click();
  await idle(page);
  assert.equal(reconciled, broken);
  assert.match(await page.textContent("#pending"), /Morning/);
  assert.equal(replayed, undefined);
  await page.getByText("Retry same request").click();
  await idle(page);
  assert.equal(replayed, valid);
  assert.equal(await page.isVisible("#pending"), false);
});

test("a name-only settings edit preserves an intervening time zone change", async t => {
  const { page, api, session } = await fixture(t, "admin");
  let changed;
  api["admin/organization"] = route => {
    changed = route.request().postDataJSON();
    return route.fulfill({ status: 200, headers: { "Idempotency-Replayed": "false" }, json: changed });
  };
  await page.goto(origin + "/setup");
  await page.waitForSelector("#organization");
  session.user.timezone = "America/Los_Angeles";
  await page.fill("#organization [name=name]", "Workshop East");
  await page.click("#organization button");
  await idle(page);
  assert.deepEqual(changed, { name: "Workshop East", expected: { name: "Workshop" } });
  assert.equal(await page.inputValue("#organization [name=timezone]"), session.user.timezone);
});

const team = [
  { id: 1, username: "lee.admin", display_name: "Lee", role: "admin", active: true },
  { id: 2, username: "sam.west", display_name: "Sam", role: "worker", active: true },
  { id: 3, username: "sam.east", display_name: "Sam", role: "manager", active: true },
  { id: 4, username: "pat", display_name: "Pat", role: "worker", active: false }
];

test("admin copies only the selected username and public sign-in URL, with no password or delivery", async t => {
  const site = "https://clock.example.org:8443";
  const { page, api } = await fixture(t, "admin", "UTC", site);
  api["admin/users"] = { users: team };
  await page.goto(site + "/setup?filter=private#draft");
  await page.waitForSelector("#users li");
  assert.equal(await page.isVisible("#local-invitation"), false);
  const buttons = page.getByRole("button", { name: "Copy invitation" });
  assert.equal(await buttons.count(), 2);
  // Intercept the browser boundary so the tests never replace the operator's clipboard.
  const messages = [];
  await page.exposeFunction("captureInvitation", text => messages.push(text));
  await page.evaluate(() => { navigator.clipboard.writeText = window.captureInvitation; });
  await page.fill("#user [name=password]", randomUUID());
  const requests = [];
  page.on("request", request => requests.push(request.method()));
  for (const username of ["sam.east", "sam.west"]) {
    const row = page.locator("#users li").filter({ hasText: username });
    await row.getByRole("button", { name: "Copy invitation" }).click();
    await row.getByRole("status").filter({ hasText: "Invitation copied for " + username }).waitFor();
    assert.equal(await page.locator("#users [role=status]").count(), 1);
    assert.equal(messages.at(-1), [
      "Welcome to the team!",
      "Time clock: " + site + "/",
      "Username: " + username,
      "",
      "I'll share your temporary password separately. Change it at first sign-in, then sign back in."
    ].join("\n"));
  }
  assert.equal(messages.length, 2);
  assert.deepEqual(requests, []);
});

test("blocked copy offers selectable text on a phone, warns about localhost and clears on sign-out", async t => {
  const { page, api } = await fixture(t, "admin");
  api["admin/users"] = { users: team };
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(origin + "/setup");
  await page.waitForSelector("#local-invitation");
  await page.evaluate(() => {
    navigator.clipboard.writeText = async () => { throw new DOMException("Denied", "NotAllowedError"); };
  });
  const secret = randomUUID();
  await page.fill("#user [name=password]", secret);
  await page.getByRole("button", { name: "Copy invitation" }).first().click();
  const field = page.getByRole("textbox", { name: "Invitation for sam.west" });
  const message = await field.inputValue();
  assert.ok(message.includes(origin + "/") && message.includes("Username: sam.west"));
  assert.ok(!message.includes(secret) && !message.includes("/setup"));
  assert.ok(await field.evaluate(el => el.readOnly && el.selectionStart === 0 && el.selectionEnd === el.value.length));
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.click("#logout");
  await page.waitForSelector("#signin");
  assert.equal(await page.locator("#users").innerHTML(), "");
});

test("an undelivered user form can only reconcile its key, with no saved personal fields", async t => {
  const { page, api } = await fixture(t, "admin");
  const attempts = [];
  api["admin/users"] = route => {
    if (route.request().method() === "GET") return route.fulfill({ json: { users: [] } });
    attempts.push(route.request().headers()["idempotency-key"]);
    return route.abort();
  };
  let resolution;
  api["actions/reconcile"] = route => {
    resolution = [route.request().headers()["idempotency-key"], route.request().postDataJSON()];
    return route.fulfill({ json: { state: "cancelled" } });
  };
  const secret = randomUUID();
  await page.goto(origin + "/setup");
  await page.fill("#user [name=username]", "fixture");
  await page.fill("#user [name=display_name]", "Example User");
  await page.fill("#user [name=password]", secret);
  await page.click("#user button");
  await page.waitForSelector("#pending button");
  await page.reload();
  await page.waitForSelector("#pending button");
  const saved = await page.evaluate(() => JSON.stringify(localStorage));
  for (const field of [secret, "fixture", "Example User"]) assert.ok(!saved.includes(field));
  assert.equal(await page.locator("#pending input").count(), 0);
  page.once("dialog", dialog => dialog.accept());
  await page.click("#pending button");
  await idle(page);
  assert.equal(attempts.length, 1);
  assert.deepEqual(resolution, [attempts[0], {}]);
  assert.match(await page.textContent("#notice"), /cancelled/);
});

test("temporary password gates every workspace until password change and fresh login", async t => {
  const { page, api, session } = await fixture(t, "admin");
  session.user.must_change_password = true;
  api["change-password"] = { signed_out: true };
  await page.goto(origin + "/setup");
  await page.waitForSelector("#security");
  assert.equal(await page.isVisible("#workspace"), false);
  assert.equal(await page.isVisible("#cancel-password"), false);
  const value = randomUUID();
  await page.fill("#security [name=current_password]", randomUUID());
  await page.fill("#security [name=new_password]", value);
  await page.fill("#security [name=confirm_password]", randomUUID());
  await page.click("#security .primary");
  assert.match(await page.textContent("#notice"), /do not match/);
  await page.fill("#security [name=confirm_password]", value);
  await page.click("#security .primary");
  await page.waitForSelector("#signin");
  assert.equal(await page.inputValue("#security [name=new_password]"), "");
  assert.ok(!(await page.evaluate(() => JSON.stringify(localStorage))).includes(value));
});

test("report navigation replaces detail pages and keeps period totals and exports", async t => {
  const { page, api } = await fixture(t, "admin");
  const data = api["management/entries"];
  api["management/entries"] = route => {
    const second = new URL(route.request().url()).searchParams.get("before") === "9";
    const entry = { worker_id: 1, worker_name: second ? "Second" : "First", started_at: now,
      ended_at: null, job_name: "Library", phase_name: "Wiring", can_revise: true };
    return route.fulfill({ json: { ...data, entries: [entry], next_before: second ? null : 9,
      summary: { ...data.summary, total_hours: 10 } } });
  };
  await page.goto(origin + "/reports");
  await page.click("#next-entries");
  await idle(page);
  assert.match(await page.textContent("#crew"), /Second/);
  assert.match(await page.textContent("#report-summary"), /10.00 h/);
  assert.doesNotMatch(await page.getAttribute("#download", "href"), /before/);
  await page.click("#previous-entries");
  await idle(page);
  assert.match(await page.textContent("#crew"), /First/);
});

test("readable but full browser storage cannot restore an old session on reload", async t => {
  const { page } = await fixture(t);
  await page.addInitScript(() => {
    const set = Storage.prototype.setItem;
    Storage.prototype.setItem = function (...args) {
      if (this === localStorage) throw new DOMException("Full", "QuotaExceededError");
      return set.apply(this, args);
    };
  });
  await page.goto(origin);
  await page.waitForSelector("#signin");
  await page.reload();
  await page.waitForSelector("#signin");
  assert.equal(await page.isVisible("#workspace"), false);
});

test("report pagination stops if another administrator changed the period's time zone", async t => {
  const { page, api } = await fixture(t, "manager");
  const data = api["management/entries"];
  api["management/entries"] = route => {
    const second = new URL(route.request().url()).searchParams.has("before");
    return route.fulfill({ json: { ...data, timezone: second ? "America/Denver" : data.timezone,
      next_before: second ? null : 7 } });
  };
  await page.goto(origin + "/reports");
  await page.click("#next-entries");
  await idle(page);
  assert.match(await page.textContent("#bounds"), /time zone changed/);
  assert.equal(await page.isVisible("#download"), false);
  assert.equal(await page.isVisible("#report-pages"), false);
});
