import { byId as $, button, element, workerLabel, workerOptions } from "./ui.js";

const actions = new Map(Object.entries({
  "user.password_changed": "Password changed",
  "clock-in.open": "Clocked in", "clock-out.close": "Clocked out",
  "system.auto_close": "Automatic clock-out",
  "overtime.approve": "Overtime approved",
  "switch.close": "Phase ended", "switch.open": "Phase started",
  "entry.record": "Missed entry added", "entry.correct": "Entry corrected", "entry.void": "Entry voided",
  "organization.bootstrap": "Organization created", "organization.update": "Organization changed",
  "operator.password_reset": "Password reset", "user.create": "Account created", "user.update": "Account changed",
  "jobs.create": "Job created", "jobs.update": "Job changed",
  "phases.create": "Phase created", "phases.update": "Phase changed", "job_phase.set": "Allowed phases changed"
}));

function timestamp(value, zone) {
  return new Date(value).toLocaleString("en-US", {
    timeZone: zone, month: "short", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit", second: "2-digit", timeZoneName: "short"
  });
}

function description(data, type) {
  if (!data) return "";
  if (data.entry_ids && data.job_id) return (data.job_name ?? "Job") + " #" + data.job_id + " · All phases";
  if (data.job_id) {
    return (data.job_name ?? "Job") + " #" + data.job_id + " · " +
      (data.phase_name ?? "Phase") + " #" + data.phase_id;
  }
  const role = data.role === "manager" ? "Supervisor" : data.role;
  return [data.job_number, data.code, data.name, data.display_name, role, data.timezone,
    data.email_changed && "Email changed", data.address_changed && "Address changed",
    type === "user" && data.password_changed && "Password changed"].filter(Boolean).join(" · ");
}

function snapshot(label, data, type, zone) {
  const block = element("div");
  const title = data.id ? label + " · #" + data.id : label;
  block.append(element("strong", title, "eyebrow"), element("p", description(data, type)));
  if (data.started_at) {
    block.append(element("p", timestamp(data.started_at, zone), "subtle"),
      element("p", data.ended_at ? timestamp(data.ended_at, zone) : "Open", "subtle"));
  }
  if (data.voided_at) block.append(element("strong", "Voided " + timestamp(data.voided_at, zone)));
  if (typeof data.active === "boolean") block.append(element("p", data.active ? "Active" : "Inactive"));
  if (data.estimated_end) block.append(element("strong", "Estimated end"));
  if (data.day && data.overtime_hours != null) {
    block.append(element("p", [data.day, data.timezone, Number(data.overtime_hours).toFixed(2) + " h overtime"]
      .filter(Boolean).join(" · ")));
    if (data.entry_ids?.length) block.append(element("p", "Entries #" + data.entry_ids.join(", #"), "subtle"));
  }
  if (type === "job") {
    if ("auto_close_time" in data) block.append(element("p", "Daily cutoff · " + (data.auto_close_time ?? "Off")));
    if (typeof data.review_after_8h === "boolean")
      block.append(element("p", "Eight-hour review " + (data.review_after_8h ? "on" : "off")));
  }
  return block;
}

function eventRow(event, zone, timeline) {
  const { action, after, entity_type: type, entity_id: id } = event;
  const before = action === "overtime.approve" ? null : event.before;
  const row = element("li");
  const actor = event.actor_id ? event.actor_name + " · #" + event.actor_id :
    action === "system.auto_close" ? "Orenclocks" : "Host operator";
  const headline = actions.get(action.replace(/^crew\./, "")) ?? "Change recorded";
  const subject = event.worker_id ? workerLabel(event) :
    description(after ?? before, type) || (type === "user" ? "Account #" : "#") + id;
  const meta = element("div");
  const when = element("time", timestamp(event.occurred_at, zone), "subtle");
  when.dateTime = event.occurred_at;
  meta.append(when, element("p", "By " + actor, "subtle"));
  const info = element("div");
  info.append(element("strong", headline), element("p", subject));
  const assignment = after ?? before;
  if (event.worker_id && assignment?.job_id) {
    info.append(element("p", description(assignment, type), "subtle"));
  }
  if (event.reason) info.append(element("p", event.reason, "reason"));
  if (before || after) {
    const details = element("details");
    details.open = !timeline;
    details.append(element("summary", before && after ? "Before and after" : "Recorded details"));
    const pair = element("div", undefined, "snapshots");
    if (before) pair.append(snapshot("Before", before, type, zone));
    if (after) pair.append(snapshot(before ? "After" : "Recorded", after, type, zone));
    details.append(pair);
    info.append(details);
  }
  row.append(meta, info);
  if (timeline && event.worker_id) row.append(button("Entry history", () => timeline(id)));
  return row;
}

export function historyViewer({ get, run, filters }) {
  const dialog = $("timeline");
  const form = $("audit-period");
  const { worker_id: worker, kind } = form.elements;
  const older = $("older");

  function clearTimeline() {
    $("timeline-list").replaceChildren();
    $("timeline-scope").replaceChildren();
  }
  $("timeline-close").onclick = () => dialog.close();
  dialog.onclose = clearTimeline;

  function timeline(id) {
    run(async () => {
      const { events, timezone } = await get("entries/" + id + "/history");
      $("timeline-scope").textContent = "All versions · Oldest first · " + timezone.replaceAll("_", " ");
      $("timeline-list").replaceChildren(...events.map(event => eventRow(event, timezone)));
      if (!events.length) $("timeline-list").append(element("li", "No history recorded for this entry."));
      dialog.showModal();
      dialog.scrollTop = 0;
    });
  }

  function clear() {
    clearTimeline();
    $("audit-list").replaceChildren();
    $("audit-bounds").replaceChildren();
    older.hidden = true;
    older.onclick = null;
  }

  function render(result, bounds, append = false) {
    const { timezone, events, next_before } = result;
    const list = $("audit-list");
    const rows = events.map(event => eventRow(event, timezone, timeline));
    list.append(...rows);
    if (!list.childElementCount) list.append(element("li", "No changes match these filters.", "subtle"));
    if (append && rows.length) {
      rows[0].tabIndex = -1;
      rows[0].focus();
    }
    older.hidden = !next_before;
    older.onclick = !next_before ? null : () => run(async () => {
      const query = new URLSearchParams({ ...bounds, before: next_before });
      const page = await get("management/audit?" + query);
      if (timezone !== page.timezone) {
        clear();
        $("audit-bounds").textContent = "The time zone changed. Refresh to review this period.";
        return;
      }
      render(page, bounds, true);
    });
  }

  form.oninput = () => { older.hidden = true; };
  kind.onchange = () => {
    if (kind.value === "setup") worker.value = "";
    worker.disabled = kind.value === "setup" || worker.options.length < 2;
  };

  async function audit(user) {
    const admin = user.role === "admin";
    $("history-kind").hidden = kind.disabled = !admin;
    if (!admin) kind.value = "time";
    const bounds = await filters(form, user.timezone);
    const result = await get("management/audit?" + new URLSearchParams(bounds));
    clear();
    workerOptions(worker, result.workers, bounds.worker_id);
    kind.onchange();
    if (bounds.worker_id && worker.value !== bounds.worker_id) {
      worker.value = "";
      $("audit-bounds").textContent = "This worker is no longer available. Choose a filter and run the search again.";
      return;
    }
    const scope = bounds.worker_id ? worker.selectedOptions[0]?.textContent :
      admin ? kind.selectedOptions[0].textContent : "Worker time entries";
    $("audit-bounds").textContent = scope + " · " + bounds.start + " to " + bounds.end +
      " (exclusive). Dates refer to when a change was made. Newest first.";
    render(result, bounds);
  }

  function forWorker(id) {
    kind.value = "time";
    worker.disabled = false;
    worker.replaceChildren(new Option("#" + id, id));
  }
  return { audit, timeline, clear, forWorker };
}
