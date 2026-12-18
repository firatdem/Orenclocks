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

async function fixture(t, role = "worker", timezone = "America/New_York") {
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
    if (url.origin === origin) {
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
