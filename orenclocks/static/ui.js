/* Build elements with textContent rather than trusting names as markup. */
export const byId = id => document.getElementById(id);
export const workerLabel = worker => worker.worker_name + " · #" + worker.worker_id;

export function element(tag, text, css) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (css) el.className = css;
  return el;
}

export function button(text, click) {
  const el = element("button", text, "quiet");
  el.type = "button";
  el.addEventListener("click", click);
  return el;
}

export function options(select, items, placeholder, initial = "") {
  select.replaceChildren(new Option(placeholder, ""));
  for (const item of items) select.add(new Option(item.name, item.id));
  select.value = String(initial);
  select.disabled = !items.length;
}

export function jobPicker(form, jobs, selectedJob, selectedPhase, excludePhase) {
  const { job_id: job, phase_id: phase } = form.elements;
  const refresh = () => {
    const available = jobs.find(item => item.id === Number(job.value))?.phases ?? [];
    options(phase, available.filter(item => item.id !== excludePhase), "Choose a phase");
  };
  options(job, jobs, "Choose a job", selectedJob);
  job.onchange = refresh;
  refresh();
  if (selectedPhase) phase.value = String(selectedPhase);
}

export function workerOptions(select, workers, selected) {
  options(select, workers.map(worker => ({
    id: worker.worker_id,
    name: workerLabel(worker) + (worker.active ? "" : " · Inactive")
  })), "All crew", selected);
}

export function entryRow(entry, zone, edit, showHistory) {
  const start = new Date(entry.started_at);
  const end = entry.ended_at && new Date(entry.ended_at);
  const format = (date, showDay = true) => date.toLocaleString("en-US", {
    timeZone: zone, ...(showDay && { month: "short", day: "numeric", year: "numeric" }),
    hour: "numeric", minute: "2-digit", timeZoneName: "short"
  });
  const sameDay = end &&
    start.toLocaleDateString("en-US", {timeZone: zone}) === end.toLocaleDateString("en-US", {timeZone: zone});
  const info = element("div");
  if (edit) info.append(element("p", workerLabel(entry), "subtle"));
  info.append(element("strong", entry.job_name + " · " + entry.phase_name),
    element("p", format(start) + " – " + (end ? format(end, !sameDay) : "Open"), "subtle"));
  if (entry.replaces_id) info.append(element("small", "Correction", "subtle"));
  if (entry.estimated_end) info.append(element("p", "Estimated clock-out", "review-note"));
  const item = element("li", undefined, "row");
  if (entry.voided_at) info.className = "voided";
  const minutes = Math.round((end - start) / 60000);
  const duration = minutes ? Math.floor(minutes / 60) + "h " + (minutes % 60) + "m" : "<1m";
  const meta = element("div", entry.voided_at ? "Voided" : end ? duration : "Active", "meta");
  if (edit && entry.can_revise) {
    const actions = element("div");
    actions.append(button(entry.estimated_end ? "Check end" : "Edit", () => edit(entry)),
      button("History", () => showHistory(entry.id)));
    meta.append(actions);
  }
  item.append(info, meta);
  return item;
}
