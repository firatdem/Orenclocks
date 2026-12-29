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
      if (["/", "/board", "/reports", "/audit", "/setup", "/jobs", "/team"].includes(p))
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

test("unsupported zones leave personal punches and Settings available", async t => {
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
  assert.equal(await page.getAttribute("#download", "href"), null);
  assert.equal(await page.locator("#crew li").count(), 0);
  assert.equal(await page.textContent("#report-summary"), "");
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
  { id: 2, username: "sam.west", display_name: "Sam", must_change_password: true, role: "worker", active: true },
  { id: 3, username: "sam.east", display_name: "Sam", must_change_password: true, role: "manager", active: true },
  { id: 4, username: "pat", display_name: "Pat", role: "worker", active: false }
];

function adminData(api) {
  const jobs = [
    { id: 7, name: "Birch Library", active: true, job_number: "BL-007", site_address: "14 Alder Street" },
    { id: 8, name: "Bridge House", active: true, job_number: "BH-022" },
    { id: 9, name: "River Workshop", active: false }
  ];
  const phases = ["Rough-in", "Finishing", "Wiring", "Cleanup", "Inspection", "Trim", "Survey"].map(
    (name, index) => ({ id: index + 10, name, active: index !== 6, code: "P-" + (100 + index) }));
  const pairs = [10, 12, 16].map(phase_id => ({ job_id: 7, phase_id, active: true }));
  pairs.push({ job_id: 8, phase_id: 16, active: true });
  const worker = { worker_id: 2, worker_name: "Sam West", active: true, can_audit: true };
  api["admin/jobs"] = { jobs };
  api["admin/phases"] = { phases };
  api["admin/job-phases"] = { job_phases: pairs };
  api["admin/users"] = { users: team.map(u => u.id === 2 ?
    { ...u, display_name: "Sam West", email: "west@example.org", open_shift: true } : u) };
  api.board = { crew: [{ ...worker, started_at: "2025-06-11T22:00:00Z", job_id: 7, job_name: jobs[0].name,
    entry_id: 23, phase_id: 10, phase_name: "Rough-in", can_clock: true }],
    on_clock: 1, off_clock: 0, server_time: now, timezone: api.session.user.timezone };
  const result = api["management/entries"];
  api["management/entries"] = route => {
    const who = new URL(route.request().url()).searchParams.get("worker_id");
    return route.fulfill({ json: { ...result, jobs, phases, workers: [worker],
      summary: { ...result.summary, worker: who ? worker : null } } });
  };
  api["management/audit"] = { workers: [worker], events: [], timezone: api.session.user.timezone };
  return { jobs, phases, pairs };
}

test("jobs keep selections across searches, warn on removal and reject a stale checklist in one write", async t => {
  const { page, api } = await fixture(t, "admin");
  const { pairs } = adminData(api);
  const requests = [];
  api["admin/jobs/7/phases"] = route => {
    requests.push([route.request().method(), route.request().postDataJSON()]);
    pairs.push({ job_id: 7, phase_id: 13, active: true });
    return route.fulfill({ status: 409, headers: { "Idempotency-Replayed": "false" },
      json: { error: "stale_job_phases", message: "Allowed phases changed. Review the list." } });
  };
  await page.goto(origin + "/jobs");
  await page.fill("#catalog-search", "alder");
  assert.equal(await page.locator("#catalog-list button").count(), 1);
  const detail = page.locator("#catalog-detail");
  assert.match(await detail.textContent(), /Sam West/);
  await detail.getByLabel(/Rough-in/).uncheck();
  await detail.getByLabel("Find a phase").fill("P-101");
  await detail.getByLabel(/Finishing/).check();
  let warning;
  page.once("dialog", async modal => { warning = modal.message(); await modal.accept(); });
  await detail.getByText("Save phases").click();
  await page.getByText("Allowed phases changed.", { exact: false }).waitFor();
  await idle(page);
  assert.match(warning, /1 open shift/);
  assert.deepEqual(requests, [["PUT", { expected_phase_ids: [10, 12], phase_ids: [11, 12] }]]);
  assert.ok(await detail.getByLabel(/Cleanup/).isChecked());
  assert.equal(await page.isVisible("#pending"), false);
  await page.selectOption("#catalog-status", "empty");
  await page.fill("#catalog-search", "");
  assert.match(await detail.textContent(), /Bridge House.*needed for clock-in/);
  await page.click("#show-phases");
  await page.selectOption("#catalog-status", "inactive");
  assert.match(await detail.textContent(), /Linked jobs.*Birch Library.*Bridge House/);
  page.once("dialog", async modal => { warning = modal.message(); await modal.dismiss(); });
  await detail.getByText("Restore", { exact: true }).click();
  assert.match(warning, /2 active jobs/);
});

test("job import requires a preview of this file and saves no CSV text on an uncertain reply", async t => {
  const { page, api } = await fixture(t, "admin");
  adminData(api);
  const csv = 'name,job_number,site_address\r\nEast Mill,E-12,"7 Park Rd, Unit 5"';
  const file = text => ({ name: "jobs.csv", mimeType: "text/csv", buffer: Buffer.from(text) });
  let previews = 0, writes = 0;
  api["admin/jobs/import/preview"] = route => {
    ++previews;
    assert.equal(route.request().postDataJSON().csv, csv);
    assert.ok(route.request().headers()["x-csrf-token"]);
    assert.equal(route.request().headers()["idempotency-key"], undefined);
    return route.fulfill({ json: { jobs: [{ name: "East Mill", job_number: "E-12", site_address: "7 Park Rd, Unit 5" }] } });
  };
  api["admin/jobs/import"] = route => {
    ++writes;
    assert.ok(route.request().headers()["idempotency-key"]);
    assert.equal(route.request().postDataJSON().csv, csv);
    return route.abort();
  };
  await page.setViewportSize({ width: 320, height: 850 });
  await page.goto(origin + "/jobs");
  await page.click("#import-open");
  await page.setInputFiles("#import-file", file(csv));
  await page.click("#import-submit");
  await page.waitForSelector("#import-rows li");
  assert.match(await page.textContent("#import-rows"), /East Mill.*7 Park Rd/);
  assert.ok(await page.locator("#import-dialog").evaluate(el => el.scrollWidth <= el.clientWidth));
  assert.equal(writes, 0);
  await page.setInputFiles("#import-file", file([0xff, 0xfe, 0xef]));
  assert.equal(await page.textContent("#import-rows"), "");
  await page.click("#import-submit");
  await page.getByText(/Could not read the file/).waitFor();
  await page.setInputFiles("#import-file", file(csv));
  await page.click("#import-submit");
  await page.getByText("Import 1 job", { exact: true }).click();
  await page.waitForSelector("#pending");
  assert.equal(previews, 2);
  assert.equal(writes, 1);
  assert.doesNotMatch(await page.evaluate(() => JSON.stringify(localStorage)), /East Mill|Park Rd|E-12/);
  assert.equal(await page.textContent("#import-rows"), "");
});

test("job rules are opt-in and can be disabled independently on a phone", async t => {
  const { page, api } = await fixture(t, "admin");
  const { jobs } = adminData(api);
  await page.setViewportSize({ width: 360, height: 760 });
  const requests = [];
  api["admin/jobs/7"] = route => {
    const patch = route.request().postDataJSON();
    requests.push(patch);
    Object.assign(jobs[0], patch);
    return route.fulfill({ json: jobs[0], headers: { "Idempotency-Replayed": "false" } });
  };
  await page.goto(origin + "/jobs");
  const open = () => page.locator("#catalog-detail").getByRole("button", { name: "Edit", exact: true }).click();
  await open();
  const review = page.locator("#job-rules [name=review_after_8h]");
  const midnight = page.locator("#job-rules [name=auto_close_enabled]");
  const time = page.locator("#job-rules [name=auto_close_time]");
  assert.equal(await review.isChecked(), false);
  assert.equal(await midnight.isChecked(), false);
  await review.check();
  await midnight.check();
  assert.equal(await time.inputValue(), "00:00");
  await page.click("#item-submit");
  await idle(page);
  await open();
  assert.equal(await review.isChecked(), true);
  assert.equal(await midnight.isChecked(), true);
  await midnight.uncheck();
  await page.click("#item-submit");
  await idle(page);
  assert.deepEqual(requests, [
    { review_after_8h: true, auto_close_time: "00:00", expected_auto_close_time: null },
    { auto_close_time: null, expected_auto_close_time: "00:00" }
  ]);
});

test("a supervisor sets a recurring job cutoff from Crew and catches a concurrent change", async t => {
  const { page, api } = await fixture(t, "manager");
  await page.setViewportSize({ width: 360, height: 740 });
  adminData(api);
  const setting = { job_id: 7, auto_close_time: null };
  api.board.cutoffs = [setting];
  const writes = [];
  api["management/jobs/7/cutoff"] = route => {
    const { auto_close_time, expected_auto_close_time } = route.request().postDataJSON();
    writes.push([route.request().method(), auto_close_time, expected_auto_close_time]);
    const headers = { "Idempotency-Replayed": "false" };
    if (expected_auto_close_time !== setting.auto_close_time)
      return route.fulfill({ status: 409, headers, json: { error: "stale_settings", message: "Cutoff changed." } });
    setting.auto_close_time = auto_close_time;
    return route.fulfill({ headers, json: setting });
  };
  await page.goto(origin + "/board");
  await page.waitForSelector("#quick-jobs button");
  assert.equal(await page.isVisible("#crew-cutoff"), false);
  await page.click("#quick-jobs [data-job='7']");
  await page.click("#crew-cutoff");
  assert.match(await page.textContent("#crew-cutoff-job"), /Birch Library/);
  await page.check("#crew-cutoff-form [name=auto_close_enabled]");
  const time = page.locator("#crew-cutoff-form [name=auto_close_time]");
  assert.equal(await time.inputValue(), "00:00");
  await time.fill("18:00");
  await page.click("#cutoff-save");
  await page.waitForSelector("#crew-cutoff:text('18:00')");
  await page.click("#crew-cutoff");
  assert.equal(await time.inputValue(), "18:00");
  setting.auto_close_time = "17:00";
  await time.fill("19:00");
  await page.click("#cutoff-save");
  await page.waitForSelector("#crew-cutoff:text('17:00')");
  assert.deepEqual(writes, [["PATCH", "18:00", null], ["PATCH", "19:00", "18:00"]]);
  assert.equal(await page.isVisible("#pending"), false);
  await page.click("#all-jobs");
  assert.equal(await page.isVisible("#crew-cutoff"), false);
});

test("the clock shows the saved cutoff and marks an estimated end in personal history", async t => {
  const { page, api } = await fixture(t);
  const entry = { job_id: 7, phase_id: 9, job_name: "Library", phase_name: "Wiring",
    id: 43, started_at: now, ended_at: null, auto_close_at: "2025-06-12T22:00:00Z" };
  api.status.entry = entry;
  api.entries.entries = [{ ...entry, id: 42, started_at: "2025-06-11T12:00:00Z",
    ended_at: "2025-06-11T22:00:00Z", estimated_end: true }];
  await page.goto(origin);
  await page.waitForSelector("#active");
  assert.match(await page.textContent("#started"), /Auto clock-out .*6:00 PM/);
  assert.match(await page.textContent("#entries"), /Estimated clock-out/);
  assert.equal(await page.isVisible("#crew-cutoff"), false);
});

function longDay(api) {
  const report = api["management/entries"];
  adminData(api);
  const entry = {
    worker_name: "Sam West", worker_id: 2, job_id: 7, job_name: "Birch Library",
    phase_id: 10, phase_name: "Rough-in", id: 42, can_revise: true,
    started_at: "2025-06-11T12:00:00Z", ended_at: "2025-06-11T22:00:00Z",
    local_times: { started_at: { local: "2025-06-11T08:00" }, ended_at: { local: "2025-06-11T18:00" } }
  };
  const day = {
    worker_id: 2, worker_name: entry.worker_name, job_id: 7, job_name: entry.job_name, day: "2025-06-11",
    total_hours: 10, overtime_hours: 2, entry_ids: [42], can_approve: true, open_count: 0, estimated_count: 0
  };
  report.overtime = [day];
  report.entries = [entry];
  report.summary.total_hours = 10;
  report.summary.entry_count = 1;
  return { day, entry, report };
}

test("supervisor checks a custom end in local time then approves the remaining OT on mobile", async t => {
  const { page, api } = await fixture(t, "manager");
  await page.setViewportSize({ width: 360, height: 740 });
  const { day, entry, report } = longDay(api);
  entry.estimated_end = true;
  entry.ended_at = "2025-06-12T04:00:00Z";
  entry.local_times.ended_at.local = "2025-06-12T00:00";
  report.summary.estimated_count = day.estimated_count = 1;
  report.summary.total_hours = day.total_hours = 16;
  day.overtime_hours = 8;
  day.can_approve = false;
  let corrected, approved;
  const headers = { "Idempotency-Replayed": "false" };
  api["entries/42/correct"] = route => {
    corrected = route.request().postDataJSON();
    Object.assign(entry, { id: 43, ended_at: "2025-06-11T22:00:00Z", estimated_end: false });
    entry.local_times.ended_at.local = "2025-06-11T18:00";
    report.summary.estimated_count = day.estimated_count = 0;
    report.summary.total_hours = day.total_hours = 10;
    Object.assign(day, { overtime_hours: 2, can_approve: true, entry_ids: [43] });
    return route.fulfill({ status: 201, headers, json: entry });
  };
  api["management/overtime/approve"] = route => {
    approved = route.request().postDataJSON();
    Object.assign(day, { approved_by: 1, approved_by_name: "Lee", approved_at: now, can_approve: false });
    return route.fulfill({ status: 201, headers, json: day });
  };
  const approve = page.getByRole("button", { name: "Approve OT" });
  await page.goto(origin + "/reports");
  await page.waitForSelector("#overtime");
  assert.equal(await approve.count(), 0);
  assert.match(await page.textContent("#report-summary"), /Estimated ends to check/);
  await page.getByText("Check end", { exact: true }).click();
  assert.match(await page.textContent("#edit-zone"), /New York/);
  assert.equal(await page.inputValue("#correction [name=end_time]"), "00:00");
  await page.fill("#correction [name=end_date]", "2025-06-11");
  await page.fill("#correction [name=end_time]", "18:00");
  await page.fill("#correction [name=reason]", "Verified finish with crew");
  await page.click("#save-entry");
  await approve.waitFor();
  assert.deepEqual(corrected, { expected_ended_at: "2025-06-12T04:00:00Z", ended_at: "2025-06-11T18:00",
    timezone: "America/New_York", reason: "Verified finish with crew" });
  assert.match(await page.textContent("#overtime"), /8.00 standard \+ 2.00 to review/);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  page.once("dialog", dialog => dialog.dismiss());
  await approve.click();
  assert.equal(approved, undefined);
  page.once("dialog", dialog => dialog.accept());
  await approve.click();
  await page.getByText(/1 approved/).waitFor();
  assert.deepEqual(approved, { worker_id: 2, job_id: 7, day: day.day, timezone: "America/New_York", entry_ids: [43] });
  assert.match(await page.textContent("#report-summary"), /10.00 h/);
  assert.match(await page.textContent("#overtime"), /Approved by Lee/);
  assert.equal(await approve.count(), 0);
});

test("phase filtering requires the full day and a stale approval refreshes without a pending action", async t => {
  const { page, api } = await fixture(t, "manager");
  const { day } = longDay(api);
  day.entry_ids = [40, 42];
  api["management/overtime/approve"] = route => {
    Object.assign(day, { entry_ids: [40, 46], total_hours: 9, overtime_hours: 1 });
    return route.fulfill({ status: 409, headers: { "Idempotency-Replayed": "false" },
      json: { error: "stale_overtime", message: "Review the day again." } });
  };
  await page.goto(origin + "/reports");
  await page.waitForSelector("#overtime");
  await page.selectOption("#period [name=phase_id]", "10");
  assert.equal(await page.isVisible("#overtime"), false);
  await page.click("#period button");
  await page.waitForSelector("#overtime");
  const approve = page.getByRole("button", { name: "Approve OT" });
  assert.equal(await approve.count(), 0);
  await page.getByText("Review day", { exact: true }).click();
  await approve.waitFor();
  assert.equal(await page.inputValue("#period [name=phase_id]"), "");
  assert.equal(await page.inputValue("#period [name=worker_id]"), "2");
  assert.equal(await page.inputValue("#period [name=job_id]"), "7");
  assert.equal(await page.inputValue("#period [name=end]"), "2025-06-12");
  page.once("dialog", dialog => dialog.accept());
  await approve.click();
  await page.getByText(/1.00 to review/).waitFor();
  assert.equal(await page.isVisible("#pending"), false);
});

test("a verified cutoff needs no fake time edit and a reviewer cannot approve their own time", async t => {
  const { page, api } = await fixture(t, "admin");
  const { entry, day } = longDay(api);
  entry.estimated_end = true;
  day.estimated_count = 1;
  day.can_approve = false;
  day.worker_id = entry.worker_id = 1;
  day.worker_name = entry.worker_name = "Lee";
  let body;
  api["entries/42/correct"] = route => {
    body = route.request().postDataJSON();
    entry.estimated_end = false;
    day.estimated_count = 0;
    return route.fulfill({ status: 201, headers: { "Idempotency-Replayed": "false" }, json: entry });
  };
  await page.goto(origin + "/reports");
  await page.click("#crew button:text('Check end')");
  await page.fill("#correction [name=reason]", "Confirmed the scheduled end");
  await page.click("#save-entry");
  await page.getByText("Another authorized reviewer is required.").waitFor();
  assert.equal(await page.getByRole("button", { name: "Approve OT" }).count(), 0);
  assert.deepEqual(body, {
    ended_at: "2025-06-11T18:00", expected_ended_at: entry.ended_at, timezone: "America/New_York",
    reason: "Confirmed the scheduled end"
  });
});

test("daily attendance uses report filters, shows open time and clears on changing dates", async t => {
  const { page, api } = await fixture(t, "manager");
  adminData(api);
  const rows = Array.from({ length: 51 }, (_, index) => ({
    day: "2025-06-11", worker_id: index + 1, worker_name: "Crew member", entry_count: 2,
    first_in: "2025-06-11T15:00:00Z", last_out: index ? "2025-06-12T06:00:00Z" : null, total_hours: 5
  }));
  api["management/attendance"] = route => {
    Object.assign(rows[0], { standard_hours: 2, approved_hours: 1, review_hours: 2, estimated_count: 1 });
    assert.equal(new URL(route.request().url()).searchParams.get("job_id"), "7");
    return route.fulfill({ json: { timezone: api.session.user.timezone, rows } });
  };
  await page.goto(origin + "/reports");
  await page.selectOption("#period [name=job_id]", "7");
  await page.click("#period button");
  await page.click("#show-days");
  await page.waitForSelector("#days-rows tr");
  assert.equal(await page.locator("#days-rows tr").count(), 50);
  assert.match(await page.locator("#days-rows tr").first().textContent(), /11:00 AM.*Open.*5.00/);
  assert.match(await page.locator("#days-rows tr").first().textContent(),
    /1 estimated.*2.00 standard.*2.00 to review.*1.00 approved OT/);
  assert.match(await page.locator("#days-rows tr").nth(1).textContent(), /2025-06-12 · 2:00 AM/);
  assert.match(await page.getAttribute("#days-csv", "href"), /attendance.csv\?.*job_id=7/);
  await page.click("#days-next");
  assert.equal(await page.locator("#days-rows tr").count(), 1);
  await page.fill("#period [name=start]", "2025-05-01");
  assert.equal(await page.isVisible("#attendance"), false);
  assert.equal(await page.getAttribute("#days-csv", "href"), null);
  assert.equal(await page.textContent("#days-rows"), "");
});

test("duplicate uses a fresh job number and address and selects the new job after saving", async t => {
  const { page, api } = await fixture(t, "admin");
  const { jobs, pairs } = adminData(api);
  let payload;
  api["admin/jobs/7/duplicate"] = route => {
    payload = route.request().postDataJSON();
    const job = { id: 14, active: true, ...payload };
    jobs.push(job);
    for (const phase_id of [10, 12]) pairs.push({ job_id: 14, phase_id, active: true });
    return route.fulfill({ status: 201, headers: { "Idempotency-Replayed": "false" },
      json: { job, phase_ids: [10, 12] } });
  };
  await page.goto(origin + "/jobs");
  await page.getByText("Duplicate", { exact: true }).click();
  for (const field of ["name", "site_address", "job_number"])
    assert.equal(await page.inputValue("#item-editor [name=" + field + "]"), "");
  await page.fill("#item-editor [name=name]", "Field Office");
  await page.fill("#item-editor [name=job_number]", "FO-2");
  await page.click("#item-submit");
  await page.locator("#catalog-detail h2").filter({ hasText: "Field Office" }).waitFor();
  assert.deepEqual(payload, { name: "Field Office", job_number: "FO-2" });
  assert.equal(await page.locator(".phase-choices input:checked").count(), 2);
  assert.match(await page.textContent(".catalog-summary"), /0 on the clock/);
});

test("Crew review opens a long shift on its local start day even across month boundaries", async t => {
  const { page, api } = await fixture(t, "manager");
  adminData(api);
  api.board.crew[0].started_at = "2025-06-01T01:30:00Z";
  await page.goto(origin + "/board");
  await page.getByText("Review hours", { exact: true }).click();
  await page.waitForSelector("#itemized");
  assert.equal(await page.inputValue("#period [name=start]"), "2025-05-31");
  assert.equal(await page.inputValue("#period [name=end]"), "2025-06-01");
  assert.equal(await page.inputValue("#period [name=worker_id]"), "2");
});

test("an unstaffed job stays selected and uses its current name in Crew", async t => {
  const { page, api } = await fixture(t, "admin");
  const { jobs } = adminData(api);
  api["management/phase-options"] = { jobs };
  await page.goto(origin + "/jobs");
  await page.getByText("Bridge House", { exact: true }).click();
  await page.getByText("View crew", { exact: true }).click();
  await page.waitForSelector("#crew-report");
  assert.match(await page.textContent("#on-title"), /Bridge House/);
  jobs[1].name = "Bridge Annex";
  await page.click("#refresh");
  await idle(page);
  assert.match(await page.textContent("#on-title"), /Bridge Annex/);
  assert.equal(await page.textContent("#on-count"), "0");
});

test("job, Crew and Team shortcuts scope reports, CSV links and time history without URL data", async t => {
  const { page, api } = await fixture(t, "admin");
  adminData(api);
  await page.goto(origin + "/jobs");
  await page.getByText("View crew", { exact: true }).click();
  await page.waitForSelector("#crew-review");
  assert.match(await page.textContent("#on-title"), /Birch Library/);
  await page.click("#crew-report");
  await page.waitForSelector("#itemized");
  assert.equal(await page.inputValue("#period [name=job_id]"), "7");
  await page.click("#missed");
  assert.equal(await page.inputValue("#correction [name=job_id]"), "7");
  await page.click("#close");
  await page.selectOption("#period [name=phase_id]", "16");
  assert.equal(await page.getAttribute("#itemized", "href"), null);
  await page.click("#period button");
  await page.waitForSelector("#itemized");
  for (const selector of ["#itemized", "#download"]) {
    const url = new URL(await page.getAttribute(selector, "href"), origin);
    assert.equal(url.searchParams.get("job_id"), "7");
    assert.equal(url.searchParams.get("phase_id"), "16");
  }
  await page.click("[data-page=team]");
  await page.fill("#team-search", "west@");
  await page.selectOption("#team-status", "open");
  assert.equal(await page.locator("#users li").count(), 1);
  await page.getByText("Details", { exact: true }).click();
  assert.ok(await page.getByText("Disable", { exact: true }).isDisabled());
  await page.getByText("Individual report", { exact: true }).click();
  await page.waitForSelector("#itemized");
  assert.equal(page.url(), origin + "/reports");
  assert.match(await page.getAttribute("#itemized", "href"), /worker_id=2/);
  assert.doesNotMatch(await page.getAttribute("#download", "href"), /job_id|phase_id/);
  await page.click("[data-page=team]");
  await page.getByText("Time history", { exact: true }).click();
  await page.waitForSelector("#audit");
  assert.equal(await page.inputValue("#audit-period [name=worker_id]"), "2");
  await page.click("#logout");
  await page.waitForSelector("#signin");
  assert.equal(await page.textContent("#catalog-detail"), "");
  assert.equal(await page.textContent("#users"), "");
  assert.equal(await page.inputValue("#team-search"), "");
});

test("restricted accounts cannot navigate to Jobs or Team and admin pages fit narrow screens", async t => {
  for (const role of ["worker", "manager", "admin"]) {
    const { page, api } = await fixture(t, role);
    adminData(api);
    await page.setViewportSize({ width: 320, height: 840 });
    for (const name of ["team", "jobs"]) {
      await page.goto(origin + "/" + name);
      await page.waitForSelector(role === "admin" ? "#" + name : "#clock");
      assert.equal(await page.isVisible("[data-page=" + name + "]"), role === "admin");
      assert.equal(page.url(), origin + (role === "admin" ? "/" + name : "/"));
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
  }
});

test("admin copies only the selected username and public sign-in URL, with no password or delivery", async t => {
  const site = "https://clock.example.org:8443";
  const { page, api } = await fixture(t, "admin", "UTC", site);
  api["admin/users"] = { users: team };
  await page.goto(site + "/team?filter=private#draft");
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
      "I'll share your temporary password separately. Change it at your next sign-in, then sign back in."
    ].join("\n"));
  }
  assert.equal(messages.length, 2);
  assert.deepEqual(requests, []);
});

test("blocked copy offers selectable text on a phone, warns about localhost and clears on sign-out", async t => {
  const { page, api } = await fixture(t, "admin");
  api["admin/users"] = { users: team };
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(origin + "/team");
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
  assert.ok(!message.includes(secret) && !message.includes("/team"));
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
  await page.goto(origin + "/team");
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
