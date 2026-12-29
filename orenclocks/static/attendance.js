import { byId as $, element, workerLabel } from "./ui.js";

const pageSize = 50;

export function dailyAttendance({ get, run, onZoneChange }) {
  const panel = $("attendance"), trigger = $("show-days"), body = $("days-rows");
  const previous = $("days-prev"), next = $("days-next");

  function close() {
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    $("days-csv").removeAttribute("href");
    body.replaceChildren();
    previous.onclick = next.onclick = null;
    $("days-count").textContent = "";
  }

  function display({ rows, timezone }, query) {
    const clock = new Intl.DateTimeFormat("en-US", {
      timeZone: timezone, hour: "numeric", minute: "2-digit", timeZoneName: "short"
    });
    function time(value, day) {
      if (!value) return "Open";
      const instant = new Date(value);
      const date = instant.toLocaleDateString("sv-SE", { timeZone: timezone });
      return (date === day ? "" : date + " · ") + clock.format(instant);
    }
    function show(start) {
      body.replaceChildren();
      for (const row of rows.slice(start, start + pageSize)) {
        const tr = element("tr");
        for (const value of [row.day, workerLabel(row), time(row.first_in, row.day),
                             time(row.last_out, row.day), row.entry_count, row.total_hours.toFixed(2)])
          tr.append(element("td", value));
        if (row.estimated_count)
          tr.children[3].append(element("small", row.estimated_count + " estimated", "report-detail"));
        if (row.standard_hours != null) {
          const hours = tr.lastElementChild;
          hours.append(element("small", row.standard_hours.toFixed(2) + " standard", "report-detail"));
          if (row.review_hours) hours.append(element("small", row.review_hours.toFixed(2) + " to review", "report-detail"));
          if (row.approved_hours) hours.append(element("small", row.approved_hours.toFixed(2) + " approved OT", "report-detail"));
        }
        body.append(tr);
      }
      if (!rows.length) {
        const td = element("td", "No attendance matches these filters.");
        td.colSpan = 6;
        body.insertRow().append(td);
      }
      $("days-controls").hidden = rows.length <= pageSize;
      $("days-count").textContent = (start + 1) + "–" + Math.min(rows.length, start + pageSize) + " of " + rows.length;
      previous.disabled = !start;
      next.disabled = start + pageSize >= rows.length;
      previous.onclick = () => show(start - pageSize);
      next.onclick = () => show(start + pageSize);
      $("days-heading").scrollIntoView({ block: "nearest" });
    }
    $("days-csv").href = "/api/reports/attendance.csv" + query;
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    show(0);
  }

  function clear() {
    close();
    trigger.hidden = true;
    trigger.onclick = null;
  }

  function enable(query, timezone) {
    close();
    trigger.hidden = false;
    trigger.onclick = () => {
      if (!panel.hidden) return close();
      run(async () => {
        const report = await get("management/attendance" + query);
        if (report.timezone !== timezone) return onZoneChange();
        display(report, query);
      });
    };
  }
  return { clear, enable };
}
