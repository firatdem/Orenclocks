import { crewBoard } from "./crew.js";
import { byId as $, button, element, entryRow, jobPicker, options, workerLabel } from "./ui.js";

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

// Advance a calendar label independently of either the device or organization
// offset. Only the server resolves the date and time of a shift.
function nextDate(date) {
  const tomorrow = new Date(date + "T00:00:00Z");
  tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
  return tomorrow.toISOString().slice(0, 10);
}

function initialDates(timezone, serverTime) {
  const today = new Date(serverTime).toLocaleDateString("sv-SE", { timeZone: timezone });
  $("period").elements.start.value = today.slice(0, 8) + "01";
  $("period").elements.end.value = nextDate(today);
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
  const zone = $("organization").elements.timezone;
  zone.oninput = () => zone.setCustomValidity("");
  onSubmit("organization", data => {
    data.timezone = data.timezone.trim();
    try {
      new Intl.DateTimeFormat("en-US", { timeZone: data.timezone });
    } catch {
      zone.setCustomValidity("Choose a supported time zone, such as America/New_York or UTC.");
      zone.reportValidity();
      return;
    }
    write("Organization", "admin/organization", data, "PATCH");
  });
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

  const board = crewBoard({ get, write, run, onSubmit });

  function entryForm(jobs, timezone, { date = "", entry = null, crew = [] }) {
    const dialog = $("edit");
    const form = $("correction");
    const fields = form.elements;
    const error = $("correction-error");
    const initial = entry?.local_times;
    const missed = !entry;
    form.reset();
    error.hidden = true;
    form.oninput = () => { error.hidden = true; };
    $("edit-name").textContent = missed ? "Add missed entry" : "Correct entry";
    $("edit-job").textContent = entry ? workerLabel(entry) : "";
    $("edit-zone").textContent = "Organization time · " + timezone.replaceAll("_", " ");
    $("worker-label").hidden = fields.worker_id.disabled = !missed;
    $("void").hidden = missed;
    $("save-entry").textContent = missed ? "Add entry" : "Save correction";
    $("audit-note").textContent = missed ? "The reason is recorded in the audit history."
      : "The original record stays in the audit history.";
    $("close").onclick = () => dialog.close();
    if (missed) {
      const workers = crew.map(person => ({ id: person.worker_id, name: "#" + person.worker_id + " · " + person.worker_name }));
      options(fields.worker_id, workers, "Choose a worker");
      jobPicker(form, jobs);
    } else {
      jobPicker(form, withOriginalPair(jobs, entry), entry.job_id, entry.phase_id);
      $("void").onclick = () => {
        if (fields.reason.reportValidity() && confirm("Void this entry and exclude it from reports?")) {
          dialog.close();
          write("Voided entry", "entries/" + entry.id + "/void",
            { reason: fields.reason.value, expected_ended_at: entry.ended_at });
        }
      };
    }

    // The picker supplies plain date and time strings. Only the server maps
    // them to instants, so the supervisor's own device zone never participates.
    const endpoints = [
      { key: "start", field: "started_at", fold: "started_fold" },
      { key: "end", field: "ended_at", fold: "ended_fold" }
    ];
    function local(key) {
      return fields[key + "_date"].value + "T" + fields[key + "_time"].value;
    }
    function occurrence(fold, choices, selected) {
      const select = fields[fold];
      select.parentElement.hidden = !choices;
      options(select, (choices ?? []).map(c => ({ id: c.fold, name: c.label })),
        "Choose an occurrence", selected ?? "");
    }
    let followStart = !initial?.ended_at;
    for (const { key, field, fold } of endpoints) {
      const original = initial?.[field];
      const day = fields[key + "_date"];
      const time = fields[key + "_time"];
      day.value = original?.local.slice(0, 10) ?? (key === "end" ? fields.start_date.value : date);
      time.value = original?.local.slice(11) ?? "";
      function setOccurrence() {
        const same = local(key) === original?.local;
        occurrence(fold, same ? original.choices : null, same ? original.fold : null);
      }
      setOccurrence();
      time.oninput = setOccurrence;
      day.oninput = () => {
        setOccurrence();
        if (key === "end") followStart = false;
        if (followStart) {
          fields.end_date.value = day.value;
          occurrence("ended_fold");
        }
      };
    }

    function invalid({ message, choices }) {
      for (const { field, fold } of endpoints) {
        if (choices?.[field]) occurrence(fold, choices[field]);
      }
      error.textContent = message;
      error.hidden = false;
      if (!dialog.open) dialog.showModal();
      error.focus();
    }

    onSubmit("correction", data => {
      const changes = { reason: data.reason };
      if (missed) changes.worker_id = Number(data.worker_id);
      for (const field of ["job_id", "phase_id"]) {
        if (!data[field]) return;
        if (Number(data[field]) !== entry?.[field]) changes[field] = Number(data[field]);
      }
      for (const { key, field, fold } of endpoints) {
        const value = local(key);
        // Omit untouched endpoints to retain the original seconds and fractions.
        const selected = data[fold] === undefined ? undefined : Number(data[fold]);
        if (value === initial?.[field]?.local && initial[field].fold === selected) continue;
        changes.timezone = timezone;
        changes[field] = value;
        if (selected !== undefined) changes[fold] = selected;
      }
      if (Object.keys(changes).length === 1)
        return invalid({ message: "Change a time, job or phase before saving." });
      if (!missed) changes.expected_ended_at = entry.ended_at;
      dialog.close();
      const path = missed ? "management/entries" : "entries/" + entry.id + "/correct";
      write(missed ? "Missed entry" : "Correction", path, changes, "POST", invalid);
    });
    dialog.showModal();
  }

  function withOriginalPair(jobs, entry) {
    // A time-only edit can retain an archived assignment.
    const choices = structuredClone(jobs);
    let original = choices.find(job => job.id === entry.job_id);
    if (!original) {
      original = { id: entry.job_id, name: entry.job_name, phases: [] };
      choices.push(original);
    }
    if (!original.phases.some(phase => phase.id === entry.phase_id))
      original.phases.push({ id: entry.phase_id, name: entry.phase_name });
    return choices;
  }

  async function reports(user) {
    if (!$("period").elements.start.value || !$("period").elements.end.value)
      initialDates(user.timezone, (await get("status")).server_time);
    const bounds = values($("period"));
    const query = "?" + new URLSearchParams(bounds);
    const [{ rows, entries, timezone, as_of }, { jobs }, roster] = await Promise.all([
      get("management/entries" + query), get("catalog"), get("board")
    ]);
    const checked = new Date(as_of).toLocaleString("en-US", {
      timeZone: timezone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short"
    });
    $("bounds").textContent = bounds.start + " to " + bounds.end + " (exclusive) · Checked " + checked;
    $("download").href = "/api/reports.csv" + query;
    $("download").hidden = $("missed").hidden = false;
    const crew = roster.crew.filter(person => user.role === "admin" || person.can_clock);
    $("missed").disabled = !crew.length || !jobs.length;
    const today = new Date(roster.server_time).toLocaleDateString("sv-SE", { timeZone: timezone });
    const date = nextDate(bounds.start) === bounds.end ? bounds.start :
      bounds.start <= today && today < bounds.end ? today : "";
    $("missed").onclick = () => entryForm(jobs, timezone, { date, crew });
    totals(rows);
    $("crew").replaceChildren(...entries.map(entry =>
      entryRow(entry, timezone, row => entryForm(jobs, timezone, { entry: row }), entry.can_revise)));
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
    zone.setCustomValidity("");
    $("organization").elements.timezone.value = user.timezone;
    for (const [kind, records] of Object.entries({ jobs, phases, users })) {
      $(kind).replaceChildren(...records.map(row => {
        const role = row.role === "manager" ? "Supervisor" : row.role;
        const name = kind === "users" ? row.display_name + " · #" + row.id + " (" + row.username + ") · " + role : row.name;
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
