import { byId as $, button, element, workerLabel } from "./ui.js";
import { jobImport } from "./job-import.js";

const count = (n, noun) => n + " " + noun + (n === 1 ? "" : "s");
const same = (a, b) => a.size === b.size && [...a].every(id => b.has(id));
const matches = (text, term) => text?.toLocaleLowerCase().includes(term.trim().toLocaleLowerCase());

// Jobs and Crew both edit a recurring local time. Never convert it through the device's zone.
export function cutoffEditor(form, current, timezone) {
  const { auto_close_enabled: enabled, auto_close_time: time } = form.elements;
  enabled.checked = current != null;
  time.value = current ?? "00:00";
  form.querySelector(".cutoff-zone").textContent = timezone
    ? "Organization time · " + timezone.replaceAll("_", " ") : "Organization time";
  enabled.onchange = () => {
    time.parentElement.hidden = time.disabled = !enabled.checked;
    if (enabled.checked && !time.value) time.value = "00:00";
  };
  enabled.onchange();
  return () => enabled.checked ? time.value : null;
}

export function jobDirectory({ get, request, write, run, openReport, openCrew }) {
  const search = $("catalog-search"), status = $("catalog-status"), list = $("catalog-list");
  const detail = $("catalog-detail"), dialog = $("item-dialog"), form = $("item-editor");
  const textFields = ["name", "job_number", "site_address", "code"];
  const rules = $("job-rules");
  let jobs = [], phases = [], crew = [], links = new Map(), linkedJobs = new Map();
  let library = false, selected = null, changed = false, timezone;

  function canLeave() {
    if (!changed || $("jobs").hidden) return true;
    if (!confirm("Discard unsaved phase selections?")) return false;
    show(jobs.find(job => job.id === selected));
    return true;
  }

  function edit(mode, record) {
    if (!canLeave()) return;
    const isEdit = mode === "Edit", copy = mode === "Duplicate", attach = mode === "Attach";
    const job = !library && !attach;
    const noun = job ? "job" : "phase";
    form.reset();
    $("item-title").textContent = attach ? "New phase for " + record.name : mode + " " + noun;
    $("item-submit").textContent = (isEdit ? "Save" : copy ? "Duplicate" : "Create") + " " + noun;
    $("item-name-label").textContent = job ? "Job name" : "Phase name";
    $("item-help").textContent = copy ? "Copy active phases from " + record.name +
      ". Job number, address and time entries stay with the original. Both job rules start off." :
      attach ? "This phase will also be available in the phase library." :
      isEdit ? "Renames also update past reports." :
      job ? "Choose allowed phases after creating the job." : "Assign it to jobs from their phase checklists.";
    for (const key of textFields) {
      const field = form.elements[key];
      const include = key === "name" || (!attach && (job ? key !== "code" : key === "code"));
      field.disabled = field.parentElement.hidden = !include;
      if (isEdit) field.value = record[key] ?? "";
    }
    rules.hidden = rules.disabled = !job || copy;
    const previous = !rules.disabled && isEdit ? record : null;
    const review = previous?.review_after_8h ?? false;
    form.elements.review_after_8h.checked = review;
    const cutoff = previous?.auto_close_time ?? null;
    const readCutoff = cutoffEditor(form, cutoff, timezone);
    form.onsubmit = event => {
      event.preventDefault();
      const data = {};
      for (const key of textFields) {
        const field = form.elements[key];
        if (field.disabled) continue;
        const value = field.value.trim();
        if (isEdit ? value !== (record[key] ?? "") : value) data[key] = value;
      }
      // Include the original cutoff only when editing it. A supervisor can change it from Crew.
      if (!rules.disabled) {
        const checked = form.elements.review_after_8h.checked;
        if (checked !== review) data.review_after_8h = checked;
        const next = readCutoff();
        if (next !== cutoff) {
          data.auto_close_time = next;
          if (isEdit) data.expected_auto_close_time = cutoff;
        }
      }
      dialog.close();
      if (!Object.keys(data).length) return;
      const path = job ? "admin/jobs" : "admin/phases";
      if (isEdit) return write("Details", path + "/" + record.id, data, "PATCH");
      if (attach) return write("Job phase", "management/job-phases", { job_id: record.id, name: data.name });
      write(job ? "Job" : "Phase", copy ? path + "/" + record.id + "/duplicate" : path,
        data, "POST", null, result => {
          selected = (result.job ?? result).id;
          search.value = "";
          status.value = "active";
        });
    };
    dialog.showModal();
    form.elements.name.focus();
  }

  $("item-cancel").onclick = () => dialog.close();
  dialog.onclose = () => {
    form.reset();
    form.onsubmit = null;
    $("item-help").textContent = $("item-title").textContent = "";
  };
  $("new-item").onclick = () => edit("New");
  const importer = jobImport({ request, write, run, canLeave, onSaved() {
    selected = null;
    search.value = "";
    status.value = "empty";
  } });

  function assigned(job) {
    return links.get(job.id) ?? new Set();
  }

  function toggle(record, working, affected) {
    const label = record.active ? "Archive" : "Restore";
    const impact = library ? " This affects " + count(affected, "active job") + "." : "";
    const effect = record.active ? " It will be unavailable for new clock-ins. " +
      count(working.length, "open shift") + " can still be closed." :
      " Existing links to active " + (library ? "jobs" : "phases") + " will be available again.";
    if (!canLeave() || !confirm(label + " " + record.name + "?" + impact + effect + " Past hours are preserved.")) return;
    const kind = library ? "phases" : "jobs";
    write("Status", "admin/" + kind + "/" + record.id, { active: !record.active }, "PATCH", null, () => {
      status.value = record.active ? "inactive" : "active";
    });
  }

  function checklist(job, working) {
    const current = assigned(job);
    const chosen = new Set(current);
    const section = element("div", undefined, "phase-panel");
    const head = element("div", undefined, "row");
    head.append(element("h3", "Allowed phases"));
    if (job.active) head.append(button("New phase", () => edit("Attach", job)));
    const info = element("p", undefined, "subtle");
    info.setAttribute("role", "status");
    const finder = element("input");
    finder.type = "search";
    finder.placeholder = "Find by name or code";
    finder.setAttribute("aria-label", "Find a phase");
    const choices = phases.filter(p => p.active);
    finder.hidden = choices.length < 6;
    const rows = element("div", undefined, "phase-choices");
    const footer = element("div", undefined, "row");
    const save = button("Save phases", () => {
      const removed = [...current].filter(id => !chosen.has(id));
      const affected = working.filter(worker => removed.includes(worker.phase_id));
      if (removed.length) {
        const impact = chosen.size ? "" : " No one will be able to start a shift on this job.";
        if (!confirm("Remove " + count(removed.length, "phase") + " from " + job.name + "?" + impact +
          " " + count(affected.length, "open shift") + " can still be closed. Previous hours are preserved.")) return;
      }
      write("Allowed phases", "admin/jobs/" + job.id + "/phases",
        { expected_phase_ids: [...current], phase_ids: [...chosen].sort((a, b) => a - b) }, "PUT");
    });
    save.className = "primary";
    const undo = button("Reset selection", () => show(job));
    footer.append(undo, save);
    footer.hidden = !job.active || !choices.length;
    function update() {
      changed = !same(current, chosen);
      save.disabled = undo.disabled = !changed;
      info.classList.toggle("needs-action", !chosen.size && job.active);
      info.textContent = !job.active ? "Restore this job to change its phases." :
        !chosen.size ? "At least one phase is needed for clock-in." :
        chosen.size + " of " + choices.length + " selected" + (changed ? " · Unsaved changes" : "");
    }
    function render() {
      rows.replaceChildren();
      for (const phase of choices) {
        if (!matches([phase.name, phase.code].join(" "), finder.value)) continue;
        const label = element("label");
        const checkbox = element("input");
        checkbox.type = "checkbox";
        checkbox.checked = chosen.has(phase.id);
        checkbox.disabled = !job.active;
        checkbox.onchange = () => {
          if (checkbox.checked) chosen.add(phase.id);
          else chosen.delete(phase.id);
          update();
        };
        label.append(checkbox, element("span", phase.name));
        if (phase.code) label.append(element("small", phase.code));
        rows.append(label);
      }
      if (!rows.childElementCount) rows.append(element("p",
        choices.length ? "No matching phases." : "Create a phase or restore one from the phase library.", "subtle"));
    }
    finder.oninput = render;
    update();
    render();
    section.append(head, info, finder, rows, footer);
    detail.append(section);
  }

  function show(record) {
    changed = false;
    detail.replaceChildren();
    if (!record) {
      detail.append(element("h2", "No selection"), element("p", "Choose a record or adjust your filters.", "subtle"));
      return;
    }
    const working = crew.filter(w => (library ? w.phase_id : w.job_id) === record.id);
    const related = library ? jobs.filter(j => linkedJobs.get(record.id)?.has(j.id)) : [];
    const identity = element("div");
    identity.append(element("p", [record.active ? "Active" : "Archived", record.job_number || record.code]
      .filter(Boolean).join(" · "), "eyebrow"), element("h2", record.name));
    if (record.site_address) identity.append(element("p", record.site_address, "subtle"));
    if (!library) {
      const enabled = [];
      if (record.review_after_8h) enabled.push("Review hours over 8");
      if (record.auto_close_time) enabled.push("Daily cutoff " + record.auto_close_time);
      if (enabled.length) identity.append(element("p", enabled.join(" · "), "job-rule-summary"));
    }
    const controls = element("div", undefined, "catalog-actions");
    controls.append(button("Edit", () => edit("Edit", record)));
    if (!library) controls.append(button("Duplicate", () => edit("Duplicate", record)));
    controls.append(button(record.active ? "Archive" : "Restore",
      () => toggle(record, working, related.filter(j => j.active).length)));
    const summary = element("div", undefined, "catalog-summary");
    summary.append(element("strong", working.length + " on the clock"));
    if (!library) summary.append(button("View crew", () => { if (canLeave()) openCrew(record); }));
    summary.append(button("View hours", () => {
      if (canLeave()) openReport(library ? { phase_id: record.id } : { job_id: record.id });
    }));
    detail.append(identity, controls, summary);
    if (working.length) {
      const names = element("ul", undefined, "working-list");
      for (const person of working)
        names.append(element("li", workerLabel(person) + " · " + (library ? person.job_name : person.phase_name)));
      detail.append(names);
    }
    if (!library) return checklist(record, working);
    detail.append(element("h3", "Linked jobs"));
    if (!related.length) detail.append(element("p", "No jobs use this phase.", "subtle"));
    const items = element("div", undefined, "linked-jobs");
    for (const job of related) items.append(button(job.name + (job.active ? "" : " · Archived"),
      () => switchView(false, job)));
    detail.append(items);
  }

  function render() {
    const entries = (library ? phases : jobs).filter(record => {
      if (status.value === "empty" && (!record.active || assigned(record).size)) return false;
      if (status.value === "active" && !record.active || status.value === "inactive" && record.active) return false;
      return matches([record.name, record.job_number, record.site_address, record.code].join(" "), search.value);
    });
    $("catalog-count").textContent = count(entries.length, library ? "phase" : "job");
    $("clear-catalog").disabled = !search.value && status.value === "active";
    const record = entries.find(row => row.id === selected) ?? entries[0];
    selected = record?.id;
    list.replaceChildren();
    for (const row of entries) {
      const choice = button("", () => {
        if (row.id !== selected && !canLeave()) return;
        if (row.id !== selected) {
          selected = row.id;
          render();
        }
        if (matchMedia("(max-width: 48rem)").matches) detail.focus();
      });
      choice.setAttribute("aria-pressed", row === record);
      const id = row.job_number ?? row.code;
      const label = element("span");
      label.append(element("strong", row.name));
      if (id) label.append(element("small", id));
      const n = assigned(row).size;
      const description = !row.active ? "Archived" : library ? "Active" :
        n ? count(n, "phase") + " · " + crew.filter(w => w.job_id === row.id).length + " on" : "Needs phases";
      choice.append(label, element("small", description, description === "Needs phases" ? "needs-action" : ""));
      const item = element("li");
      item.append(choice);
      list.append(item);
    }
    if (!record) list.append(element("li", "No matches. Try a different filter or create a new record.", "subtle"));
    show(record);
  }

  function switchView(showLibrary, record) {
    if (!canLeave()) return;
    library = showLibrary;
    selected = record?.id;
    search.value = "";
    status.value = record && !record.active ? "inactive" : "active";
    $("show-jobs").setAttribute("aria-pressed", !library);
    $("show-phases").setAttribute("aria-pressed", library);
    $("new-item").textContent = library ? "New phase" : "New job";
    $("import-open").hidden = library;
    $("catalog-label").textContent = library ? "Find a phase" : "Find a job";
    search.placeholder = library ? "Name or code" : "Name, number or address";
    $("no-phase-filter").hidden = library;
    render();
  }
  $("show-jobs").onclick = () => switchView(false);
  $("show-phases").onclick = () => switchView(true);
  $("clear-catalog").onclick = () => switchView(library);
  for (const field of [search, status]) {
    field.onfocus = () => { field.dataset.previous = field.value; };
    field.oninput = () => {
      if (!canLeave()) field.value = field.dataset.previous;
      else render();
    };
  }

  async function load() {
    const [j, p, pairs, snapshot] = await Promise.all(
      ["admin/jobs", "admin/phases", "admin/job-phases", "board"].map(path => get(path)));
    jobs = j.jobs;
    phases = p.phases;
    timezone = snapshot.timezone;
    crew = snapshot.crew.filter(person => person.entry_id);
    const enabled = new Set(phases.filter(phase => phase.active).map(phase => phase.id));
    links = new Map();
    linkedJobs = new Map();
    for (const pair of pairs.job_phases) {
      if (!pair.active) continue;
      // Archived phases retain links. Their restore warning needs the full list.
      if (!linkedJobs.has(pair.phase_id)) linkedJobs.set(pair.phase_id, new Set());
      linkedJobs.get(pair.phase_id).add(pair.job_id);
      if (!enabled.has(pair.phase_id)) continue;
      if (!links.has(pair.job_id)) links.set(pair.job_id, new Set());
      links.get(pair.job_id).add(pair.phase_id);
    }
    render();
  }

  function reset() {
    importer.clear();
    jobs = []; phases = []; crew = []; links.clear(); linkedJobs.clear();
    timezone = null;
    changed = false;
    switchView(false);
    list.replaceChildren();
    detail.replaceChildren();
    delete search.dataset.previous;
    delete status.dataset.previous;
  }
  return { load, reset, canLeave };
}
