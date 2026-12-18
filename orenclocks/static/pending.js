import { byId as $, button, element } from "./ui.js";

export const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

// A damaged or legacy record never authorizes a new kind of browser write.
const punchFields = new Map([
  ["clock-in", ["job_id", "phase_id"]],
  ["clock-out", ["entry_id"]],
  ["switch", ["entry_id", "job_id", "phase_id"]]
]);

function retryable(action) {
  const fields = punchFields.get(action.path);
  const data = action.payload;
  return fields && action.method === "POST" && !action.secret && data && typeof data === "object" &&
    Object.keys(data).length === fields.length &&
    fields.every(field => Number.isSafeInteger(data[field]) && data[field] > 0);
}

export function storagePrefix(session) {
  return "orenclocks:v1:" + session.user.org_id + ":" + session.user.id + ":";
}

// Store the exact personal punch. For assisted work and setup, keep only the
// reference needed to reconcile. Names, credentials and notes stay out of storage.
export function saveAction(session, action) {
  const { key, label, generation, time } = action;
  const record = retryable(action) ? action : { key, label, generation, time, reconcile: true };
  localStorage.setItem(storagePrefix(session) + key, JSON.stringify(record));
}

export function pending(session) {
  const prefix = storagePrefix(session);
  return Object.keys(localStorage).filter(k => k.startsWith(prefix)).map(storageKey => {
    const key = storageKey.slice(prefix.length);
    const raw = localStorage.getItem(storageKey);
    let action;
    try {
      const value = JSON.parse(raw);
      if (uuid.test(key) && value?.key === key && typeof value.label === "string" &&
          Number.isFinite(value.time) && (value.generation === undefined || uuid.test(value.generation)) &&
          (retryable(value) || value.reconcile === true || value.secret || value.path?.startsWith("admin/")))
        action = value;
    } catch {
      // Keep the individual storage key so other valid retries are still usable.
    }
    return { key, storageKey, raw, action };
  });
}

const states = new Map([
  ["applied", "The original action was saved. Check the updated records."],
  ["rejected", "The original action was rejected. Review the records before starting again."],
  ["cancelled", "No action was recorded. The request is cancelled, including any delayed copy."],
  ["expired", "The receipt expired. Check the records with an administrator before taking further action."]
]);

export function renderPending({ session, zone, run, retry, resolve, refresh, notice }) {
  const box = $("pending");
  box.replaceChildren();
  box.hidden = false;
  if (!crypto.randomUUID) {
    box.textContent = "Use HTTPS or localhost to submit actions safely.";
    return;
  }
  let records;
  try {
    records = pending(session);
  } catch {
    box.textContent = "Browser storage is unavailable. Enable site storage to submit an action safely.";
    return;
  }
  box.hidden = !records.length;
  for (const { key, storageKey, raw, action } of records) {
    const row = element("div", undefined, "stack");
    const controls = element("div", undefined, "line");
    const usableKey = uuid.test(key);
    if (action) {
      const when = new Date(action.time).toLocaleString("en-US", { timeZone: zone });
      row.append(element("strong", "Unconfirmed · " + action.label + " · " + when));
      if (retryable(action)) {
        const { entry_id, job_id, phase_id } = action.payload;
        const target = [entry_id && "Entry #" + entry_id, job_id && "Job #" + job_id,
          phase_id && "Phase #" + phase_id].filter(Boolean).join(" · ");
        row.append(element("p", target), element("p", action.generation !== session.generation
          ? "This request predates recovery. A retry can only retrieve a receipt."
          : "Review current time first. A retry will apply the original punch now if it never arrived."));
        const submit = button("Retry same request", () => run(() => retry(action)));
        submit.className = "primary";
        controls.append(submit);
      } else {
        row.append(element("p", "Check the outcome without sending the form again. If it never arrived, the key will be cancelled."));
      }
    } else {
      row.append(element("strong", "Damaged saved request"),
        element("p", usableKey ? "Only the request key is usable. Check its outcome before continuing."
          : "The request key is unreadable. Review the records with an administrator before removing this local copy."));
    }
    const check = button(usableKey ? "Check and cancel if missing" : "Remove damaged copy", () => {
      const question = usableKey
        ? "Keep any recorded result and permanently cancel the request if it has not arrived?"
        : "Have you checked the records? Removing this damaged copy cannot cancel a delayed request.";
      if (!confirm(question)) return;
      run(async () => {
        const message = usableKey ? states.get(await resolve(key)) : "Removed one damaged local copy.";
        if (!message) {
          notice("Could not confirm the outcome. The saved request is still available.", true);
          return;
        }
        if (localStorage.getItem(storageKey) === raw) localStorage.removeItem(storageKey);
        notice(message);
        await refresh();
      });
    });
    if (!controls.childElementCount) check.className = "primary";
    controls.append(check);
    row.append(controls);
    box.append(row);
  }
}
