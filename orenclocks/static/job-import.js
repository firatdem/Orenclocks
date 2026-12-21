import { byId as $, element } from "./ui.js";

export function jobImport({ request, write, run, canLeave, onSaved }) {
  const dialog = $("import-dialog"), form = $("import-form"), file = $("import-file");
  const submit = $("import-submit"), message = $("import-message"), list = $("import-rows");
  let preview;

  function clear() {
    preview = null;
    list.replaceChildren();
    list.hidden = true;
    submit.disabled = false;
    submit.textContent = "Preview jobs";
    message.textContent = "";
  }
  $("import-open").onclick = () => {
    if (canLeave()) dialog.showModal();
  };
  $("import-cancel").onclick = () => dialog.close();
  file.onchange = clear;
  dialog.onclose = () => {
    form.reset();
    clear();
  };

  form.onsubmit = event => {
    event.preventDefault();
    if (preview) {
      // Use the exact text that was previewed, even if the file on disk changes.
      const { csv } = preview;
      dialog.close();
      write("Job import", "admin/jobs/import", { csv }, "POST", null, onSaved);
      return;
    }
    run(async () => {
      const source = file.files[0];
      const valid = () => dialog.open && file.files[0] === source;
      const sizeError = "Split this file into smaller lists. Each request must fit in 32 KB.";
      if (!source || source.size > 32768) {
        message.textContent = sizeError;
        return;
      }
      submit.disabled = true;
      try {
        let csv;
        try {
          csv = new TextDecoder("utf-8", { fatal: true }).decode(await source.arrayBuffer());
        } catch {
          if (valid()) message.textContent = "Could not read the file. Choose a UTF-8 CSV.";
          return;
        }
        if (!valid()) return;
        if (new Blob([JSON.stringify({ csv })]).size > 32768) {
          message.textContent = sizeError;
          return;
        }
        const { data } = await request("admin/jobs/import/preview", "POST", { csv });
        if (!valid()) return;
        for (const job of data.jobs) {
          list.append(element("li", [job.name, job.job_number, job.site_address].filter(Boolean).join(" · ")));
        }
        list.hidden = false;
        message.textContent = "Review the list before importing. Nothing has been saved.";
        const n = data.jobs.length;
        submit.textContent = "Import " + n + (n === 1 ? " job" : " jobs");
        preview = { csv };
      } catch (error) {
        if (error.status === 400 && valid()) message.textContent = error.message;
        else {
          dialog.close();
          throw error;
        }
      } finally {
        submit.disabled = false;
      }
    });
  };
  return { clear };
}
