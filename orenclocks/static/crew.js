import { byId as $, button, element, jobPicker, options, workerLabel } from "./ui.js";
import { cutoffEditor } from "./jobs.js";

export function crewBoard({ get, write, run, onSubmit, openReport }) {
  const staffed = new Map();
  const working = [];
  const cutoffs = new Map();
  const cutoffButton = $("crew-cutoff"), cutoffDialog = $("crew-cutoff-dialog");
  const cutoffForm = $("crew-cutoff-form");
  let cutoffZone;
  let selected = null;

  // A filtered job can have an open shift even when it no longer permits new ones.
  function selectedJob(jobs) {
    return jobs.find(job => job.id === selected?.id)?.id;
  }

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

  cutoffButton.onclick = () => {
    if (!selected || !cutoffs.has(selected.id)) return;
    const { id, name } = selected;
    const current = cutoffs.get(id);
    $("crew-cutoff-job").textContent = name;
    const readCutoff = cutoffEditor(cutoffForm, current, cutoffZone);
    onSubmit("crew-cutoff-form", () => {
      const next = readCutoff();
      cutoffDialog.close();
      if (current === next) return;
      write("Daily cutoff", "management/jobs/" + id + "/cutoff",
        { auto_close_time: next, expected_auto_close_time: current }, "PATCH");
    });
    cutoffDialog.showModal();
  };
  $("cutoff-cancel").onclick = () => cutoffDialog.close();
  cutoffDialog.onclose = () => {
    cutoffForm.reset();
    cutoffForm.onsubmit = null;
    $("crew-cutoff-job").textContent = "";
  };

  function addPhase({ jobs, phases, job_phases }) {
    const dialog = $("crew-phase");
    const form = $("crew-phase-form");
    form.reset();
    const { job_id: job, phase_id: phase, name } = form.elements;
    options(job, jobs, "Choose a job", selectedJob(jobs));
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
      $("crew-person").textContent = workerLabel(worker);
      $("crew-punch-title").textContent = action;
      $("crew-confirm").textContent = action + " now";
      $("crew-choices").hidden = closing;
      if (closing) {
        form.elements.job_id.disabled = form.elements.phase_id.disabled = true;
        $("crew-shift").textContent = worker.job_name + " · " + worker.phase_name +
          " · Since " + format.format(new Date(worker.started_at));
      } else {
        jobPicker(form, catalog.jobs, selectedJob(catalog.jobs));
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

  function showWorking() {
    const visible = selected ? working.filter(item => item.job === selected.id) : working;
    $("crew-job-tools").hidden = !selected;
    // The roster may also contain archived jobs. Only active jobs have a cutoff record.
    cutoffButton.hidden = !selected || !cutoffs.has(selected.id);
    cutoffButton.textContent = "Daily cutoff · " + (cutoffs.get(selected?.id) ?? "Off");
    const long = visible.filter(item => item.long).length;
    $("crew-review").hidden = !long;
    $("crew-review").textContent = long ? "Review · " + long + (long === 1 ? " shift" : " shifts") +
      " open for at least 12 hours. Confirm the time before making corrections." : "";
    $("on-clock").replaceChildren(...visible.map(item => item.row));
    $("on-count").textContent = visible.length;
    $("on-title").textContent = selected ? "On the clock · " + selected.name : "On the clock";
    if (!visible.length) {
      const empty = selected ? "No one is clocked in on this job." : "No open shifts.";
      $("on-clock").append(element("li", empty, "subtle"));
    }
    $("all-jobs").setAttribute("aria-pressed", !selected);
    for (const control of $("quick-jobs").children)
      control.setAttribute("aria-pressed", control.dataset.job === String(selected?.id));
  }

  function filter(job) {
    selected = job;
    // People without an open shift don't belong to any current job.
    $("off-crew").open = !job;
    $("off-hint").hidden = !job;
    showWorking();
  }

  function jobButton(job) {
    const control = button("", () => {
      $("job-finder").close();
      filter(job);
    });
    const count = job.count ?? 0;
    control.className = "job-option";
    control.dataset.job = job.id;
    control.title = job.name;
    control.setAttribute("aria-label", job.name + " · " + count + " on the clock");
    control.setAttribute("aria-pressed", job.id === selected?.id);
    control.append(element("span", job.name), element("small", count));
    return control;
  }

  function byStaffing(a, b) {
    return (b.count ?? 0) - (a.count ?? 0) || a.name.localeCompare(b.name, undefined, { numeric: true });
  }

  // Only the finder needs the entire active job list, including jobs without
  // phases. Always include staffed jobs, even if archived during a shift.
  function findJob({ jobs }) {
    const choices = new Map(jobs.map(job => [job.id, job]));
    for (const [id, job] of staffed) choices.set(id, job);
    const ordered = [...choices.values()].sort(byStaffing);
    const search = $("job-search");
    const results = $("job-results");
    search.value = "";
    search.oninput = () => {
      const query = search.value.trim().toLocaleLowerCase();
      const matches = ordered.filter(job => job.name.toLocaleLowerCase().includes(query));
      results.replaceChildren(...matches.map(jobButton));
      results.scrollTop = 0;
      if (!matches.length) results.append(element("p",
        query ? "No matching jobs." : "No jobs available.", "subtle"));
    };
    search.oninput();
    $("job-finder").showModal();
  }

  $("find-job").onclick = () => crewDialog("management/phase-options", findJob);
  $("close-finder").onclick = () => $("job-finder").close();
  $("all-jobs").onclick = () => filter(null);
  $("crew-report").onclick = () => { if (selected) openReport({ job_id: selected.id }); };

  function clearFinder() {
    $("job-results").replaceChildren();
    $("job-search").value = "";
    $("job-search").oninput = null;
  }
  $("job-finder").onclose = clearFinder;

  async function board() {
    const { crew, on_clock, off_clock, server_time, timezone, cutoffs: activeJobs = [] } = await get("board");
    cutoffZone = timezone;
    cutoffs.clear();
    for (const job of activeJobs) cutoffs.set(job.job_id, job.auto_close_time);
    const asOf = new Date(server_time);
    const format = new Intl.DateTimeFormat("en-US", {
      timeZone: timezone, month: "short", day: "numeric", hour: "numeric",
      minute: "2-digit", timeZoneName: "short"
    });
    $("checked").textContent = "Last checked " + format.format(asOf);
    $("off-count").textContent = off_clock;
    $("off-clock").replaceChildren();
    staffed.clear();
    working.length = 0;
    for (const worker of crew) {
      const control = worker.can_clock ? punchButton(worker, format) : null;
      const row = element("li", undefined, "row");
      if (!worker.started_at) {
        row.append(element("span", workerLabel(worker)));
        if (control) row.append(control);
        $("off-clock").append(row);
        continue;
      }
      const id = worker.job_id;
      if (!staffed.has(id)) staffed.set(id, { id, name: worker.job_name, count: 0 });
      staffed.get(id).count++;
      const start = new Date(worker.started_at);
      const minutes = Math.max(0, Math.floor((asOf - start) / 60000));
      const duration = minutes ? Math.floor(minutes / 60) + "h " + (minutes % 60) + "m" : "<1m";
      const details = element("div");
      details.append(element("strong", workerLabel(worker)),
        element("p", worker.job_name + " · " + worker.phase_name),
        element("p", "Since " + format.format(start), "subtle"));
      const meta = element("div", duration, "meta");
      const long = minutes >= 12 * 60;
      if (long) details.append(button("Review hours", () => {
        const day = start.toLocaleDateString("sv-SE", { timeZone: timezone });
        openReport({ worker_id: worker.worker_id }, day);
      }));
      if (control) meta.append(control);
      row.append(details, meta);
      working.push({ job: id, row, long });
    }
    if (!off_clock) $("off-clock").append(element("li", "Everyone is clocked in.", "subtle"));
    $("crew-summary").textContent = on_clock + " on · " + off_clock + " off · " +
      staffed.size + (staffed.size === 1 ? " job staffed" : " jobs staffed");
    const busiest = [...staffed.values()].sort(byStaffing).slice(0, 4);
    $("quick-jobs").replaceChildren(...busiest.map(jobButton));
    if (selected && !staffed.has(selected.id)) {
      // An empty job can have changed name since the user last opened the finder.
      const { jobs } = await get("management/phase-options");
      selected = jobs.find(job => job.id === selected.id) ?? selected;
    } else selected = staffed.get(selected?.id) ?? null;
    showWorking();
  }

  board.selectJob = job => {
    selected = { id: job.id, name: job.name };
    $("off-crew").open = false;
    $("off-hint").hidden = false;
  };
  board.reset = () => {
    selected = null;
    staffed.clear();
    cutoffs.clear();
    cutoffZone = null;
    $("crew-job-tools").hidden = cutoffButton.hidden = true;
    cutoffButton.textContent = "Daily cutoff";
    working.length = 0;
    clearFinder();
    $("quick-jobs").replaceChildren();
    $("crew-summary").textContent = "";
    $("crew-review").textContent = "";
    $("on-title").textContent = "On the clock";
    $("off-crew").open = true;
    $("off-hint").hidden = true;
  };
  return board;
}
