import { jobDirectory } from "./jobs.js";
import { dailyAttendance } from "./attendance.js";
import { overtimeReview } from "./overtime.js";
import { teamDirectory } from "./team.js";
import { crewBoard } from "./crew.js";
import { historyViewer } from "./history.js";
import { byId as $, element, entryRow, jobPicker, options, workerLabel, workerOptions } from "./ui.js";

const values = form => Object.fromEntries(new FormData(form));

function onSubmit(id, fn) {
  $(id).onsubmit = event => {
    event.preventDefault();
    fn(values(event.target));
  };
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
    if (row.estimated_count)
      tr.lastElementChild.append(element("small", row.estimated_count + " estimated", "report-detail"));
    body.append(tr);
  }
  if (!rows.length) {
    const td = element("td", "No completed entries match these filters.");
    td.colSpan = 5;
    body.insertRow().append(td);
  }
}

export function management({ get, request, write, reload, run, navigate }) {
  const reportIds = ["worker_id", "job_id", "phase_id"];

  function setReportFilters(filters) {
    const fields = $("period").elements;
    for (const name of reportIds) {
      const select = fields[name];
      const id = filters[name];
      select.value = id ?? "";
      // A shortcut can arrive before the report has loaded its choices. Keep the
      // requested ID in the form for the first read, even if that read fails.
      if (id && !select.value) options(select, [{ id, name: "#" + id }], "All", id);
    }
  }

  async function filters(form, timezone) {
    const { start, end } = form.elements;
    if (!start.value || !end.value) {
      const { server_time } = await get("status");
      const today = new Date(server_time).toLocaleDateString("sv-SE", { timeZone: timezone });
      start.value ||= today.slice(0, 8) + "01";
      end.value ||= nextDate(today);
    }
    const bounds = values(form);
    for (const name of reportIds) if (!bounds[name]) delete bounds[name];
    return bounds;
  }

  const viewer = historyViewer({ get, run, filters });
  const attendance = dailyAttendance({ get, run, onZoneChange });
  function onZoneChange() {
    clearResults("reports");
    $("bounds").textContent = "The organization time zone changed. Refresh to run the report again.";
  }
  onSubmit("audit-period", reload);
  onSubmit("period", reload);
  $("period").oninput = () => {
    clearResults("reports");
    $("bounds").textContent = "Run report to see the new selection.";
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
  function openReport(filters, day) {
    if (day) {
      $("period").elements.start.value = day;
      $("period").elements.end.value = nextDate(day);
    }
    setReportFilters(filters);
    navigate("reports");
  }
  function openHistory(id) {
    viewer.forWorker(id);
    navigate("audit");
  }
  const board = crewBoard({ get, write, run, onSubmit, openReport });
  const team = teamDirectory({ get, write, onSubmit, openReport, openHistory });
  const jobs = jobDirectory({ get, request, write, run, openReport, openCrew(job) {
    board.selectJob(job);
    navigate("board");
  } });
  $("go-jobs").onclick = () => navigate("jobs");
  $("go-team").onclick = () => navigate("team");

  function entryForm(jobs, timezone, { date = "", entry = null, crew = [], selected = {} }) {
    const dialog = $("edit");
    const form = $("correction");
    const fields = form.elements;
    const error = $("correction-error");
    const initial = entry?.local_times;
    const missed = !entry;
    form.reset();
    error.hidden = true;
    form.oninput = () => { error.hidden = true; };
    $("edit-name").textContent = missed ? "Add missed entry" :
      entry.estimated_end ? "Verify clock-out" : "Correct entry";
    $("edit-job").textContent = entry ? workerLabel(entry) : "";
    $("edit-zone").textContent = "Organization time · " + timezone.replaceAll("_", " ");
    $("worker-label").hidden = fields.worker_id.disabled = !missed;
    $("void").hidden = missed;
    $("save-entry").textContent = missed ? "Add entry" : entry.estimated_end ? "Save verified times" : "Save correction";
    $("audit-note").textContent = missed ? "The reason is recorded in the audit history."
      : entry.estimated_end ? "Enter the actual end date and time or confirm the estimate. History keeps the original."
      : "The original record stays in the audit history.";
    $("close").onclick = () => dialog.close();
    if (missed) {
      const workers = crew.map(person => ({ id: person.worker_id, name: "#" + person.worker_id + " · " + person.worker_name }));
      options(fields.worker_id, workers, "Choose a worker", selected.worker_id);
      const job = jobs.find(item => item.id === Number(selected.job_id));
      const phase = job?.phases.find(item => item.id === Number(selected.phase_id));
      jobPicker(form, jobs, job?.id, phase?.id);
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
        if (value === initial?.[field]?.local && initial[field].fold === selected &&
            !(entry?.estimated_end && field === "ended_at")) continue;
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
    const [report, { jobs }] = await Promise.all([
      get("management/entries" + query + before), get("catalog")
    ]);
    const { rows, entries, timezone, as_of, workers, summary, next_before } = report;
    if (timezone !== user.timezone) return onZoneChange();
    const fields = $("period").elements;
    workerOptions(fields.worker_id, workers, bounds.worker_id);
    const { worker, total_hours, entry_count, distinct_workers, open_count } = summary;
    const scope = [worker ? workerLabel(worker) : "All crew"];
    // Report filters include archived work. Entry creation uses the active catalog.
    for (const kind of ["job", "phase"]) {
      const name = kind + "_id";
      const choices = (report[kind + "s"] ?? []).map(row => ({
        id: row.id, name: row.name + (row.active === false ? " · Inactive" : "")
      }));
      options(fields[name], choices, "All " + kind + "s", bounds[name]);
      if (bounds[name] && !fields[name].value) {
        clearResults("reports");
        $("bounds").textContent = "The selected " + kind + " is unavailable. Choose a filter and run the report again.";
        return;
      }
      if (bounds[name]) scope.push(fields[name].selectedOptions[0].textContent);
    }
    const who = element("div");
    who.append(element("h2", scope.join(" · ")),
      element("p", [entry_count + " completed", open_count + " open",
        ...(worker ? [] : [distinct_workers + (distinct_workers === 1 ? " worker" : " workers") + " with completed time"])
      ].join(" · "), "subtle"));
    if (summary.estimated_count)
      who.append(element("p", "Estimated ends to check · " + summary.estimated_count, "review-note"));
    $("report-summary").replaceChildren(who, element("strong", total_hours.toFixed(2) + " h"));
    $("entry-heading").textContent = worker ? "Individual entries" : "Crew entries";
    const checked = new Date(as_of).toLocaleString("en-US", {
      timeZone: timezone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short"
    });
    $("bounds").textContent = bounds.start + " to " + bounds.end + " (exclusive) · Checked " + checked;
    $("download").href = "/api/reports.csv" + query;
    attendance.enable(query, timezone);
    $("itemized").hidden = !worker && !bounds.job_id;
    if (!$("itemized").hidden) $("itemized").href = "/api/reports/entries.csv" + query;
    else $("itemized").removeAttribute("href");
    $("download").hidden = false;
    const crew = (worker ? [worker] : workers).filter(person => person.active && person.can_audit);
    $("missed").hidden = !crew.length;
    $("missed").disabled = !crew.length || !jobs.length;
    const today = new Date(as_of).toLocaleDateString("sv-SE", { timeZone: timezone });
    const date = nextDate(bounds.start) === bounds.end ? bounds.start :
      bounds.start <= today && today < bounds.end ? today : "";
    $("missed").onclick = () => entryForm(jobs, timezone, { date, crew, selected: bounds });
    totals(rows);
    const edit = entry => entryForm(jobs, timezone, { entry });
    $("crew").replaceChildren(...entries.map(entry => entryRow(entry, timezone, edit, viewer.timeline)));
    overtimeReview(report, bounds, { write, openReport, edit });
    if (!entries.length) $("crew").append(element("li", "No entries match these filters.", "subtle"));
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

  function setup(user) {
    settings = { name: user.organization, timezone: user.timezone };
    $("organization").elements.name.value = user.organization;
    zone.setCustomValidity("");
    zone.value = user.timezone;
  }

  function clearResults(page) {
    if (page === "audit") return viewer.clear();
    attendance.clear();
    for (const id of ["crew", "totals", "bounds", "report-summary", "overtime"]) $(id).replaceChildren();
    $("overtime").hidden = true;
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
    jobs.reset();
    team.reset();
    viewer.clear();
    clearResults("reports");
  }
  return { setup, reports, board, team: team.load, jobs: jobs.load, audit: viewer.audit,
    reset, clearResults, canLeave: jobs.canLeave };
}
