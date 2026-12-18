import { byId as $, button, element, entryRow, jobPicker, options } from "./ui.js";

const values = form => Object.fromEntries(new FormData(form));

function onSubmit(id, fn) {
  $(id).onsubmit = event => {
    event.preventDefault();
    fn(values(event.target));
  };
}

function item(label, control) {
  const li = element("li", undefined, "row");
  li.append(element("span", label));
  if (control) li.append(control);
  return li;
}

function initialDates(timezone, serverTime) {
  // Derive today's calendar date in the organization zone, then work with
  // calendar labels only. The server turns each boundary into a UTC instant.
  const today = new Date(serverTime).toLocaleDateString("sv-SE", { timeZone: timezone });
  const tomorrow = new Date(today + "T00:00:00Z");
  tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
  $("period").elements.start.value = today.slice(0, 8) + "01";
  $("period").elements.end.value = tomorrow.toISOString().slice(0, 10);
}

// A local time alone is ambiguous during the autumn clock change. Keep the
// offset visible for edits and preserve PostgreSQL's fractional seconds.
function localInstant(instant, zone) {
  if (!instant) return "";
  const fmt = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone, timeZoneName: "longOffset", year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
  });
  const parts = Object.fromEntries(fmt.formatToParts(new Date(instant)).map(p => [p.type, p.value]));
  const fraction = instant.match(/\.\d+/)?.[0] ?? "";
  const offset = parts.timeZoneName.replace("GMT", "") || "Z";
  return [parts.year, parts.month, parts.day].join("-") + "T" +
    [parts.hour, parts.minute, parts.second].join(":") + fraction + offset;
}

function totals(rows) {
  const body = $("totals");
  body.replaceChildren();
  for (const row of rows) {
    const tr = element("tr");
    for (const value of [row.job_name, row.phase_name, row.entry_count, row.distinct_workers,
                         row.total_hours.toFixed(2)]) {
      tr.append(element("td", value));
    }
    body.append(tr);
  }
  if (!rows.length) {
    const td = element("td", "No completed entries for these dates.");
    td.colSpan = 5;
    body.insertRow().append(td);
  }
}

export function management({ get, write, reload, run }) {
  onSubmit("period", reload);
  onSubmit("organization", data => write("Organization", "admin/organization", data, "PATCH"));
  onSubmit("job", data => write("Job", "admin/jobs", data));
  onSubmit("phase", data => write("Phase", "admin/phases", data));
  onSubmit("user", data => {
    $("user").elements.password.value = "";
    write("Account", "admin/users", data);
  });
  onSubmit("allow", data => {
    if (data.job_id && data.phase_id) write("Allowed phase", "admin/job-phases",
      { job_id: Number(data.job_id), phase_id: Number(data.phase_id), active: true }, "PUT");
  });

  // Load choices only when needed. Closing an open shift must still work
  // after its original job or phase has been disabled.
  function crewDialog(path, open) {
    return run(async () => {
      const choices = path ? await get(path) : null;
      if (!$("board").hidden && location.pathname === "/board") open(choices);
    });
  }

  $("add-phase").onclick = () => crewDialog("management/phase-options", addPhase);
  $("phase-cancel").onclick = () => $("crew-phase").close();
  $("crew-cancel").onclick = () => $("crew-punch").close();
  $("crew-punch").onclose = () => $("crew-punch-form").reset();

  function addPhase({ jobs, phases, job_phases }) {
    const dialog = $("crew-phase");
    const form = $("crew-phase-form");
    form.reset();
    const { job_id: job, phase_id: phase, name } = form.elements;
    options(job, jobs, "Choose a job");
    $("phase-help").textContent = jobs.length
      ? "Choose an existing phase or create one for this job."
      : "Ask an administrator to add or enable a job first.";
    function selectPhase() {
      $("phase-name").hidden = name.disabled = phase.value !== "new";
      $("phase-confirm").disabled = !job.value || !phase.value;
    }
    job.onchange = () => {
      const allowed = new Set(job_phases.filter(p => p.job_id === Number(job.value)).map(p => p.phase_id));
      const choices = job.value ? phases.filter(p => !allowed.has(p.id)) : [];
      if (job.value) choices.push({ id: "new", name: "Create new phase" });
      options(phase, choices, "Choose a phase", choices.length === 1 ? "new" : "");
      name.value = "";
      selectPhase();
    };
    phase.onchange = selectPhase;
    job.onchange();
    onSubmit("crew-phase-form", data => {
      if (!data.job_id || !data.phase_id) return;
      const payload = { job_id: Number(data.job_id) };
      if (data.phase_id === "new") payload.name = data.name.trim();
      else payload.phase_id = Number(data.phase_id);
      dialog.close();
      write("Job phase", "management/job-phases", payload);
    });
    dialog.showModal();
  }

  function punchButton(worker, format) {
    const closing = worker.entry_id != null;
    const action = closing ? "Clock out" : "Clock in";
    const control = button(action, () => crewDialog(closing ? null : "catalog", open));
    control.className = "outline crew-action";
    control.setAttribute("aria-label", action + " " + worker.worker_name + " #" + worker.worker_id);
    control.setAttribute("aria-haspopup", "dialog");
    return control;

    function open(catalog) {
      const form = $("crew-punch-form");
      const dialog = $("crew-punch");
      form.reset();
      $("crew-person").textContent = worker.worker_name + " · #" + worker.worker_id;
      $("crew-punch-title").textContent = action;
      $("crew-confirm").textContent = action + " now";
      $("crew-choices").hidden = closing;
      if (closing) {
        form.elements.job_id.disabled = form.elements.phase_id.disabled = true;
        $("crew-shift").textContent = worker.job_name + " · " + worker.phase_name +
          " · Since " + format.format(new Date(worker.started_at));
      } else {
        jobPicker(form, catalog.jobs);
        $("crew-shift").textContent = catalog.jobs.length ? "" : "Add a phase to an active job first.";
      }
      $("crew-shift").hidden = !$("crew-shift").textContent;
      $("crew-confirm").disabled = !closing && !catalog.jobs.length;
      onSubmit("crew-punch-form", data => {
        const payload = { worker_id: worker.worker_id, reason: data.reason };
        if (closing) payload.entry_id = worker.entry_id;
        else {
          if (!data.job_id || !data.phase_id) return;
          payload.job_id = Number(data.job_id);
          payload.phase_id = Number(data.phase_id);
        }
        dialog.close();
        const path = closing ? "management/clock-out" : "management/clock-in";
        write(action + " · #" + worker.worker_id, path, payload);
      });
      dialog.showModal();
    }
  }

  async function board() {
    const { crew, on_clock, off_clock, server_time, timezone } = await get("board");
    const asOf = new Date(server_time);
    const format = new Intl.DateTimeFormat("en-US", {
      timeZone: timezone, month: "short", day: "numeric", hour: "numeric",
      minute: "2-digit", timeZoneName: "short"
    });
    $("checked").textContent = "Last checked " + format.format(asOf) + ". Select Refresh for changes.";
    $("on-count").textContent = on_clock;
    $("off-count").textContent = off_clock;
    $("on-clock").replaceChildren();
    $("off-clock").replaceChildren();
    for (const worker of crew) {
      const control = worker.can_clock ? punchButton(worker, format) : null;
      if (!worker.started_at) {
        $("off-clock").append(item(worker.worker_name, control));
        continue;
      }
      const start = new Date(worker.started_at);
      const minutes = Math.max(0, Math.floor((asOf - start) / 60000));
      const duration = minutes ? Math.floor(minutes / 60) + "h " + (minutes % 60) + "m" : "<1m";
      const row = element("li", undefined, "row");
      const details = element("div");
      details.append(element("strong", worker.worker_name),
        element("p", worker.job_name + " · " + worker.phase_name),
        element("p", "Since " + format.format(start), "subtle"));
      const meta = element("div", duration, "meta");
      if (control) meta.append(control);
      row.append(details, meta);
      $("on-clock").append(row);
    }
    if (!on_clock) $("on-clock").append(element("li", "No open shifts.", "subtle"));
    if (!off_clock) $("off-clock").append(element("li", "Everyone is clocked in.", "subtle"));
  }

  function openEntryForm(missed) {
    const form = $("correction");
    form.reset();
    $("edit-name").textContent = missed ? "Add missed entry" : "Correct entry";
    $("worker-label").hidden = form.elements.worker_id.disabled = !missed;
    $("void").hidden = missed;
    $("save-entry").textContent = missed ? "Add entry" : "Save correction";
    $("audit-note").textContent = missed ? "The reason is recorded in the audit history."
      : "The original record stays in the audit history.";
    $("close").onclick = () => $("edit").close();
    return form;
  }

  function addEntry({ crew, timezone, server_time }, jobs) {
    const form = openEntryForm(true);
    const workers = crew.map(person => ({ id: person.worker_id, name: person.worker_name }));
    options(form.elements.worker_id, workers, "Choose a worker");
    jobPicker(form, jobs);
    const example = localInstant(server_time, timezone).replace(/\.\d+/, "");
    form.elements.started_at.placeholder = form.elements.ended_at.placeholder = example;
    $("edit-job").textContent = "Enter a completed shift in " + timezone + ".";
    onSubmit("correction", data => {
      for (const key of ["worker_id", "job_id", "phase_id"]) data[key] = Number(data[key]);
      if (!data.worker_id || !data.job_id || !data.phase_id) return;
      $("edit").close();
      write("Missed entry", "management/entries", data);
    });
    $("edit").showModal();
  }

  function edit(entry, jobs, timezone) {
    const form = openEntryForm(false);
    const fields = form.elements;
    const path = "entries/" + entry.id;
    $("edit-job").textContent = entry.worker_name + " · " + entry.job_name + " · " + entry.phase_name + " · " + timezone;
    fields.started_at.placeholder = fields.ended_at.placeholder = "";
    const initial = { ...entry, started_at: localInstant(entry.started_at, timezone),
                      ended_at: localInstant(entry.ended_at, timezone) };
    fields.started_at.value = initial.started_at;
    fields.ended_at.value = initial.ended_at;
    // Historical entries may belong to a disabled pair. Preserve the original
    // assignment for time-only corrections without offering it on other jobs.
    const choices = structuredClone(jobs);
    let original = choices.find(job => job.id === entry.job_id);
    if (!original) {
      original = { id: entry.job_id, name: entry.job_name, phases: [] };
      choices.push(original);
    }
    if (!original.phases.some(phase => phase.id === entry.phase_id))
      original.phases.push({ id: entry.phase_id, name: entry.phase_name });
    jobPicker(form, choices, entry.job_id, entry.phase_id);
    onSubmit("correction", data => {
      const changes = { reason: data.reason };
      for (const field of ["started_at", "ended_at", "job_id", "phase_id"]) {
        const value = field.endsWith("_id") ? Number(data[field]) : data[field];
        if (value !== initial[field]) changes[field] = value;
      }
      if (Object.keys(changes).length === 1) {
        alert("Change a time, job or phase before saving.");
        return;
      }
      $("edit").close();
      write("Correction", path + "/correct", changes);
    });
    $("void").onclick = () => {
      if (fields.reason.reportValidity() && confirm("Void this entry and exclude it from reports?")) {
        $("edit").close();
        write("Voided entry", path + "/void", { reason: fields.reason.value });
      }
    };
    $("edit").showModal();
  }

  async function reports(user) {
    if (!$("period").elements.start.value || !$("period").elements.end.value)
      initialDates(user.timezone, (await get("status")).server_time);
    const bounds = values($("period"));
    const query = "?" + new URLSearchParams(bounds);
    const [{ rows }, { entries }, { jobs }, roster] = await Promise.all([
      get("reports" + query), get("management/entries" + query), get("catalog"), get("board")
    ]);
    $("bounds").textContent = "Showing " + bounds.start + " to " + bounds.end + " (exclusive).";
    $("download").href = "/api/reports.csv" + query;
    $("download").hidden = $("missed").hidden = false;
    $("missed").disabled = !roster.crew.length || !jobs.length;
    $("missed").onclick = () => addEntry(roster, jobs);
    totals(rows);
    $("crew").replaceChildren(...entries.map(entry =>
      entryRow(entry, user.timezone, row => edit(row, jobs, user.timezone), entry.can_revise)));
    if (!entries.length) $("crew").append(element("li", "No entries for these dates.", "subtle"));
  }

  function editUser(account, self) {
    const dialog = $("edit-user");
    const form = $("account-settings");
    form.reset();
    $("user-heading").textContent = "Edit " + account.username;
    form.elements.display_name.value = account.display_name;
    form.elements.role.value = account.role;
    form.elements.role.disabled = self;
    onSubmit("account-settings", data => {
      const changes = {};
      if (data.display_name !== account.display_name) changes.display_name = data.display_name;
      if (!self && data.role !== account.role) changes.role = data.role;
      if (data.password) changes.password = data.password;
      dialog.close();
      if (Object.keys(changes).length)
        write("Account", "admin/users/" + account.id, changes, "PATCH");
    });
    dialog.onclose = () => form.reset();
    $("cancel-user").onclick = () => dialog.close();
    dialog.showModal();
  }

  async function setup(user) {
    const [{ jobs }, { phases }, { users }, { job_phases }] = await Promise.all(
      ["jobs", "phases", "users", "job-phases"].map(kind => get("admin/" + kind)));
    for (const form of $("setup").querySelectorAll("form")) form.reset();
    $("organization").elements.name.value = user.organization;
    $("organization").elements.timezone.value = user.timezone;
    for (const [kind, records] of Object.entries({ jobs, phases, users })) {
      $(kind).replaceChildren(...records.map(row => {
        const role = row.role === "manager" ? "Supervisor" : row.role;
        const name = kind === "users" ? row.display_name + " (" + row.username + ") · " + role : row.name;
        const self = kind === "users" && user.id === row.id;
        const action = row.active ? "Disable" : "Enable";
        const controls = element("div", undefined, "actions");
        if (kind === "users") {
          controls.append(button("Edit", () => editUser(row, self)));
        } else {
          controls.append(button("Rename", () => {
            const name = prompt("New name", row.name)?.trim();
            if (name && name !== row.name)
              write("Name", "admin/" + kind + "/" + row.id, { name }, "PATCH");
          }));
        }
        if (!self) controls.append(button(action, () => {
          if (confirm(action + " " + name + "?"))
            write("Status", "admin/" + kind + "/" + row.id, { active: !row.active }, "PATCH");
        }));
        return item(name + (row.active ? "" : " · Inactive"), controls);
      }));
    }
    const fields = $("allow").elements;
    options(fields.job_id, jobs.filter(row => row.active), "Choose a job");
    options(fields.phase_id, phases.filter(row => row.active), "Choose a phase");
    $("allow").querySelector("button").disabled = fields.job_id.disabled || fields.phase_id.disabled;
    $("pairs").replaceChildren(...job_phases.filter(pair => pair.active).map(pair => {
      const job = jobs.find(row => row.id === pair.job_id);
      const phase = phases.find(row => row.id === pair.phase_id);
      return item(job.name + " · " + phase.name + (job.active && phase.active ? "" : " · Inactive"),
        button("Remove", () => write("Phase permission", "admin/job-phases",
          { job_id: job.id, phase_id: phase.id, active: false }, "PUT")));
    }));
  }
  return { setup, reports, board };
}
