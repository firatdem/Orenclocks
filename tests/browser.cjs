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
    "management/entries": { rows: [], entries: [], timezone, as_of: now }
  };
  // No fallthrough to a network service, including for unexpected requests.
  await context.route("**/*", route => {
    const url = new URL(route.request().url());
    const p = url.pathname;
    if (url.origin === origin) {
      if (["/", "/board", "/reports", "/setup"].includes(p))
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
  api.board = { server_time: now, crew: [
    { worker_id: 1, worker_name: "Lee", can_clock: false },
    { worker_id: 2, worker_name: "Sam", can_clock: true },
    { worker_id: 3, worker_name: "Sam", can_clock: true },
    { worker_id: 4, worker_name: "Owner", can_clock: false }
  ] };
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
