import { byId as $, button, element, workerLabel } from "./ui.js";

// Decisions cover a person's whole job day. Filtered phase totals are only a slice.
export function overtimeReview(report, bounds, { write, openReport, edit }) {
  const panel = $("overtime");
  const { overtime = [], overtime_limited, entries, timezone } = report;
  panel.replaceChildren();
  panel.hidden = !overtime.length && !overtime_limited;
  if (panel.hidden) return;

  const pending = overtime.filter(day => !day.approved_by);
  const approved = overtime.filter(day => day.approved_by);
  const days = [...pending, ...approved];
  const details = element("details");
  details.open = Boolean(pending.length);
  const heading = element("summary", "Overtime · " + pending.length + " to review · " + approved.length + " approved");
  const list = element("ul", undefined, "entries");
  const controls = element("div", undefined, "line");
  details.append(heading, element("p", bounds.phase_id
    ? "These days include all phases on the job. Open the full day before approving overtime."
    : "Check hours over 8 per person, job and start date. Approving overtime leaves recorded time unchanged.",
    "subtle"), list, controls);
  if (days.length) panel.append(details);
  if (overtime_limited) panel.append(element("p",
    "Some days are missing from overtime review. Narrow the dates or choose a job. Days over 1,000 entries require manual review.",
    "review-note"));

  function row(day) {
    const { worker_id, job_id, entry_ids, approved_by } = day;
    const item = element("li", undefined, "row");
    const info = element("div");
    const who = workerLabel(day) + " · " + day.job_name;
    const amount = day.overtime_hours < .005 ? "<0.01" : day.overtime_hours.toFixed(2);
    const total = day.total_hours.toFixed(2);
    info.append(element("strong", who), element("p", day.day + " · " + total + " h recorded", "subtle"),
      element("p", "8.00 standard + " + amount + (approved_by ? " approved OT" : " to review")));
    if (approved_by) {
      const date = new Date(day.approved_at).toLocaleString("en-US", {
        timeZone: timezone, month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit"
      });
      info.append(element("p", "Approved by " + day.approved_by_name + " · " + date, "subtle"));
    } else if (day.estimated_count) {
      info.append(element("p", "Verify the estimated end before approving.", "review-note"));
    } else if (day.open_count) {
      info.append(element("p", "An entry is still open.", "review-note"));
    } else if (!day.can_approve && !bounds.phase_id) {
      info.append(element("p", "Another authorized reviewer is required.", "subtle"));
    }

    const actions = element("div", undefined, "line");
    const single = entry_ids.length === 1 && !day.open_count &&
      entries.find(entry => entry.id === entry_ids[0] && entry.can_revise);
    if (single && !bounds.phase_id) {
      actions.append(button("Correct hours", () => edit(single)));
    } else {
      const focused = !bounds.phase_id && Number(bounds.worker_id) === worker_id &&
        Number(bounds.job_id) === job_id && bounds.start === day.day &&
        new Date(bounds.end) - new Date(bounds.start) === 86400000;
      actions.append(button(focused ? "View entries" : "Review day", () => {
        if (!focused) return openReport({ worker_id, job_id }, day.day);
        $("entry-heading").focus();
        $("entry-heading").scrollIntoView({ block: "start" });
      }));
    }
    if (day.can_approve && !bounds.phase_id && !approved_by && !day.open_count && !day.estimated_count) {
      const approve = button("Approve OT", () => {
        if (!confirm("Approve " + amount + " h of overtime for " + who + " on " + day.day +
            "? This covers all phases. The recorded total stays " + total + " h.")) return;
        write("Overtime approval", "management/overtime/approve",
          { worker_id, job_id, day: day.day, timezone, entry_ids });
      });
      approve.className = "outline";
      actions.append(approve);
    }
    item.append(info, actions);
    return item;
  }

  const size = 5;
  function display(start) {
    list.replaceChildren(...days.slice(start, start + size).map(row));
    if (days.length <= size) return;
    const previous = button("Previous", () => display(start - size));
    const next = button("Next", () => display(start + size));
    previous.disabled = !start;
    next.disabled = start + size >= days.length;
    controls.replaceChildren(previous, element("span",
      (start + 1) + "–" + Math.min(start + size, days.length) + " of " + days.length, "subtle"), next);
    if (details.isConnected) heading.focus();
  }
  display(0);
}
