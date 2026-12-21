import { crewBoard } from "./crew.js";
import { historyViewer } from "./history.js";
import { byId as $, button, element, entryRow, jobPicker, options, workerLabel, workerOptions } from "./ui.js";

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

function invitationButton(username) {
  const copy = button("Copy invitation", async () => {
    // Keep form values and the current page's path, query and fragment out of the invitation.
    const message = [
      "Welcome to the team!",
      "Time clock: " + location.origin + "/",
      "Username: " + username,
      "",
      "I'll share your temporary password separately. Change it at first sign-in, then sign back in."
    ].join("\n");
    const users = $("users");
    users.querySelector(".invitation")?.remove();
    const result = element("div", undefined, "invitation subtle");
    result.setAttribute("role", "status");
    copy.closest("li").append(result);

    // Only one clipboard write can be pending for the team list at a time.
    const buttons = users.querySelectorAll(".copy-invitation");
    for (const control of buttons) control.disabled = true;
    try {
      await navigator.clipboard.writeText(message);
      result.textContent = "Invitation copied for " + username + ". Share the temporary password separately.";
    } catch {
      if (!result.isConnected || $("setup").hidden) return;
      const field = element("textarea");
      field.readOnly = true;
      field.rows = 8;
      field.setAttribute("aria-label", "Invitation for " + username);
      field.value = message;
      result.append("Automatic copy failed. Copy this invitation manually for " + username + ".", field);
      field.focus();
      field.select();
    } finally {
      for (const control of buttons) control.disabled = false;
    }
  });
  copy.classList.add("copy-invitation");
  copy.setAttribute("aria-description", "For " + username);
  return copy;
}

// Advance a calendar label independently of either the device or organization
// offset. Only the server resolves the date and time of a shift.
function nextDate(date) {
  const tomorrow = new Date(date + "T00:00:00Z");
  tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
  return tomorrow.toISOString().slice(0, 10);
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
  async function filters(form, timezone) {
    const { start, end } = form.elements;
    if (!start.value || !end.value) {
      const { server_time } = await get("status");
      const today = new Date(server_time).toLocaleDateString("sv-SE", { timeZone: timezone });
      start.value = today.slice(0, 8) + "01";
      end.value = nextDate(today);
    }
    const bounds = values(form);
    if (!bounds.worker_id) delete bounds.worker_id;
    return bounds;
  }

  const viewer = historyViewer({ get, run, filters });
  onSubmit("audit-period", reload);
  onSubmit("period", reload);
  $("period").oninput = () => {
    $("report-pages").hidden = true;
    $("download").hidden = $("missed").hidden = $("itemized").hidden = true;
  };
  let settings;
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
    const changes = {};
    const expected = {};
    for (const field of ["name", "timezone"]) {
      if (data[field] === settings[field]) continue;
      changes[field] = data[field];
      expected[field] = settings[field];
    }
    if (Object.keys(changes).length)
      write("Organization", "admin/organization", { ...changes, expected }, "PATCH");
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

  function entryForm(jobs, timezone, { date = "", entry = null, crew = [], selected }) {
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
      options(fields.worker_id, workers, "Choose a worker", selected);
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

  async function reports(user, cursors = []) {
    const bounds = await filters($("period"), user.timezone);
    const query = "?" + new URLSearchParams(bounds);
    const before = cursors.length ? "&before=" + cursors.at(-1) : "";
    const [{ rows, entries, timezone, as_of, workers, summary, next_before }, { jobs }] = await Promise.all([
      get("management/entries" + query + before), get("catalog")
    ]);
    if (timezone !== user.timezone) {
      clearResults("reports");
      $("bounds").textContent = "The organization time zone changed. Refresh to run the report again.";
      return;
    }
    workerOptions($("period").elements.worker_id, workers, bounds.worker_id);
    const { worker, total_hours, entry_count, distinct_workers, open_count } = summary;
    const who = element("div");
    who.append(element("h2", worker ? workerLabel(worker) : "All crew"),
      element("p", [entry_count + " completed", open_count + " open",
        ...(worker ? [] : [distinct_workers + (distinct_workers === 1 ? " worker" : " workers")])
      ].join(" · "), "subtle"));
    $("report-summary").replaceChildren(who, element("strong", total_hours.toFixed(2) + " h"));
    $("entry-heading").textContent = worker ? "Individual entries" : "Crew entries";
    const checked = new Date(as_of).toLocaleString("en-US", {
      timeZone: timezone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short"
    });
    $("bounds").textContent = bounds.start + " to " + bounds.end + " (exclusive) · Checked " + checked;
    $("download").href = "/api/reports.csv" + query;
    $("itemized").hidden = !worker;
    if (worker) $("itemized").href = "/api/reports/entries.csv" + query;
    else $("itemized").removeAttribute("href");
    $("download").hidden = false;
    const crew = (worker ? [worker] : workers).filter(person => person.active && person.can_audit);
    $("missed").hidden = !crew.length;
    $("missed").disabled = !crew.length || !jobs.length;
    const today = new Date(as_of).toLocaleDateString("sv-SE", { timeZone: timezone });
    const date = nextDate(bounds.start) === bounds.end ? bounds.start :
      bounds.start <= today && today < bounds.end ? today : "";
    $("missed").onclick = () => entryForm(jobs, timezone, { date, crew, selected: bounds.worker_id });
    totals(rows);
    $("crew").replaceChildren(...entries.map(entry =>
      entryRow(entry, timezone, row => entryForm(jobs, timezone, { entry: row }), viewer.timeline)));
    if (!entries.length) $("crew").append(element("li", "No entries for these dates.", "subtle"));
    function turnPage(next) {
      run(async () => {
        try {
          await reports(user, next);
        } catch (error) {
          if (error.code === "invalid_before") clearResults("reports");
          throw error;
        }
        if (!$("crew").childElementCount) return;
        $("entry-heading").focus();
        $("entry-heading").scrollIntoView({ block: "start" });
      });
    }
    $("report-pages").hidden = !next_before && !cursors.length;
    $("previous-entries").disabled = !cursors.length;
    $("next-entries").disabled = !next_before;
    $("page-count").textContent = "Page " + (cursors.length + 1) + " · " + entries.length + " shown";
    $("previous-entries").onclick = () => turnPage(cursors.slice(0, -1));
    $("next-entries").onclick = () => turnPage([...cursors, next_before]);
  }

  function editUser(account, self) {
    const dialog = $("edit-user");
    const form = $("account-settings");
    form.reset();
    $("user-heading").textContent = "Edit " + account.username;
    form.elements.display_name.value = account.display_name;
    form.elements.role.value = account.role;
    form.elements.role.disabled = self;
    form.elements.password.disabled = form.elements.password.parentElement.hidden = self;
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
    settings = { name: user.organization, timezone: user.timezone };
    $("organization").elements.name.value = user.organization;
    zone.setCustomValidity("");
    $("organization").elements.timezone.value = user.timezone;
    $("local-invitation").hidden = location.protocol === "https:" &&
      !/(^|\.)localhost\.?$|^127(?:\.\d+){3}$|^\[::1\]$/.test(location.hostname);
    for (const [kind, records] of Object.entries({ jobs, phases, users })) {
      $(kind).replaceChildren(...records.map(row => {
        const role = row.role === "manager" ? "Supervisor" : row.role;
        const name = kind === "users" ? row.display_name + " · #" + row.id + " (" + row.username + ") · " + role : row.name;
        const self = kind === "users" && user.id === row.id;
        const action = row.active ? "Disable" : "Enable";
        const controls = element("div", undefined, "actions");
        if (kind === "users") {
          if (row.active && !self) controls.append(invitationButton(row.username));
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
  function clearResults(page) {
    if (page === "audit") return viewer.clear();
    for (const id of ["crew", "totals", "bounds", "report-summary"]) $(id).replaceChildren();
    for (const id of ["download", "itemized"]) {
      $(id).hidden = true;
      $(id).removeAttribute("href");
    }
    $("missed").onclick = null;
    $("missed").hidden = true;
    $("report-pages").hidden = true;
    $("page-count").textContent = "";
    $("previous-entries").onclick = $("next-entries").onclick = null;
  }

  function reset() {
    settings = null;
    board.reset();
    viewer.clear();
    clearResults("reports");
  }
  return { setup, reports, board, audit: viewer.audit, reset, clearResults };
}
