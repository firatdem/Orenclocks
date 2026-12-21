import { byId as $, button, element } from "./ui.js";

const roles = {
  worker: { name: "Worker", access: "Track and review personal time." },
  manager: { name: "Supervisor", access: "Review crew time, adjust worker entries and add phases to jobs." },
  admin: { name: "Admin", access: "Manage accounts, jobs, settings and everyone’s time." }
};

function describeRole(select, hint) {
  select.onchange = () => { hint.textContent = roles[select.value].access; };
  select.onchange();
}

export function teamDirectory({ get, write, onSubmit, openReport, openHistory }) {
  const list = $("users");
  const create = $("user");
  const search = $("team-search");
  const role = $("team-role");
  const status = $("team-status");
  const expanded = new Set();
  let accounts = [];
  let viewer;
  let copying = false;

  function invitationButton({ username, must_change_password }) {
    const copy = button("Copy invitation", async () => {
      // Never include form values or the current path, query or fragment.
      const message = [
        "Welcome to the team!",
        "Time clock: " + location.origin + "/",
        "Username: " + username,
        "",
        must_change_password
          ? "I'll share your temporary password separately. Change it at your next sign-in, then sign back in."
          : "Sign in with your current password."
      ].join("\n");
      list.querySelector(".invitation")?.remove();
      const result = element("div", undefined, "invitation subtle");
      result.setAttribute("role", "status");
      copy.closest("li").append(result);
      copying = true;
      for (const control of list.querySelectorAll(".copy-invitation")) control.disabled = true;
      try {
        await navigator.clipboard.writeText(message);
        result.textContent = "Invitation copied for " + username + "." +
          (must_change_password ? " Share the temporary password separately." : "");
      } catch {
        if (!result.isConnected || $("team").hidden) return;
        const field = element("textarea");
        field.readOnly = true;
        field.rows = 8;
        field.setAttribute("aria-label", "Invitation for " + username);
        field.value = message;
        result.append("Automatic copy failed. Copy this invitation manually for " + username + ".", field);
        field.focus();
        field.select();
      } finally {
        copying = false;
        for (const control of list.querySelectorAll(".copy-invitation")) control.disabled = false;
      }
    });
    copy.disabled = copying;
    copy.classList.add("copy-invitation");
    copy.setAttribute("aria-description", "For " + username);
    return copy;
  }

  function editUser(account, self) {
    const dialog = $("edit-user");
    const form = $("account-settings");
    const fields = form.elements;
    form.reset();
    $("user-heading").textContent = "Edit " + account.username;
    fields.display_name.value = account.display_name;
    fields.email.value = account.email ?? "";
    fields.role.value = account.role;
    fields.role.disabled = self;
    describeRole(fields.role, $("account-access"));
    fields.password.disabled = fields.password.parentElement.hidden = self;
    $("account-help").textContent = self
      ? "Use Change password to update your own password. You must keep admin access."
      : "Changing the role or resetting the password signs this person out everywhere. " +
        "Share any temporary password privately. They must change it at next sign-in.";
    onSubmit("account-settings", data => {
      const changes = {};
      if (data.display_name !== account.display_name) changes.display_name = data.display_name;
      if (data.email !== (account.email ?? "")) changes.email = data.email || null;
      if (!self && data.role !== account.role) changes.role = data.role;
      if (!self && data.password) changes.password = data.password;
      fields.password.value = "";
      dialog.close();
      if (Object.keys(changes).length)
        write("Account", "admin/users/" + account.id, changes, "PATCH");
    });
    dialog.onclose = () => {
      form.reset();
      form.onsubmit = null;
    };
    $("cancel-user").onclick = () => dialog.close();
    dialog.showModal();
  }

  function details(account, self) {
    const panel = element("div", undefined, "team-detail");
    panel.id = "team-member-" + account.id;
    panel.hidden = !expanded.has(account.id);
    panel.append(element("p", account.email ? "Email · " + account.email : "No email on file."));
    panel.append(element("p", account.must_change_password
      ? "A personal password is required at the next sign-in." : "No password change required.", "subtle"));
    if (account.open_shift && !self) {
      panel.append(element("p", "Close the open shift in Crew or correct the entry in Reports. " +
        "Refresh Team before disabling this account.", "team-warning"));
    }
    const actions = element("div", undefined, "line");
    // Inactive accounts without any entries are absent from report and history selectors.
    if (account.active || account.has_entries) {
      actions.append(button("Individual report", () => openReport({ worker_id: account.id })),
        button("Time history", () => openHistory(account.id)));
    } else {
      panel.append(element("p", "No time entries to review.", "subtle"));
    }
    actions.append(button("Edit", () => editUser(account, self)));
    if (!self) {
      const action = account.active ? "Disable" : "Enable";
      const toggle = button(action, () => {
        const consequence = account.active
          ? "This signs them out everywhere and blocks sign-in. Their time history will be kept."
          : "They can sign in again as " + roles[account.role].name + ".";
        if (confirm(action + " " + account.display_name + " (" + account.username + ")?\n\n" + consequence))
          write("Status", "admin/users/" + account.id, { active: !account.active }, "PATCH");
      });
      toggle.disabled = account.open_shift;
      if (account.active) toggle.classList.add("team-disable");
      actions.append(toggle);
    }
    panel.append(actions);
    return panel;
  }

  function member(account) {
    const self = viewer === account.id;
    const item = element("li", undefined, "row");
    const who = element("div", undefined, "team-person");
    const state = [roles[account.role].name, account.active ? "Active" : "Inactive"];
    if (account.open_shift) state.push("On the clock");
    who.append(element("strong", account.display_name + (self ? " (you)" : "")),
      element("span", account.username + " · #" + account.id),
      element("p", state.join(" · "), "subtle"));
    if (account.must_change_password)
      who.append(element("p", "Password change required", "team-password"));
    const panel = details(account, self);
    const controls = element("div", undefined, "actions");
    if (account.active && !self) controls.append(invitationButton(account));
    const show = button("Details", () => {
      panel.hidden = !panel.hidden;
      if (panel.hidden) expanded.delete(account.id);
      else expanded.add(account.id);
      show.setAttribute("aria-expanded", String(!panel.hidden));
    });
    show.setAttribute("aria-controls", panel.id);
    show.setAttribute("aria-expanded", String(!panel.hidden));
    show.setAttribute("aria-description", "For " + account.username);
    controls.append(show);
    item.append(who, controls, panel);
    return item;
  }

  function render() {
    const term = search.value.trim().toLowerCase();
    const shown = accounts.filter(row => {
      if (term && ![row.display_name, row.username, row.email].some(value =>
        value?.toLowerCase().includes(term))) return false;
      if (role.value && role.value !== row.role) return false;
      if (status.value === "active") return row.active;
      if (status.value === "inactive") return !row.active;
      if (status.value === "password") return row.must_change_password;
      if (status.value === "open") return row.open_shift;
      return true;
    });
    $("team-clear").disabled = !(search.value || role.value || status.value);
    $("team-count").textContent = shown.length ? "Showing " + shown.length + " of " + accounts.length
      : "No matching accounts";
    list.replaceChildren(...shown.map(member));
  }

  function clearFilters() {
    search.value = role.value = status.value = "";
  }

  search.oninput = role.onchange = status.onchange = render;
  $("team-clear").onclick = () => {
    clearFilters();
    render();
    search.focus();
  };
  $("team-add").onclick = () => create.elements.display_name.focus();
  onSubmit("user", data => {
    create.elements.password.value = "";
    if (!data.email) delete data.email;
    clearFilters();
    write("Account", "admin/users", data);
  });

  async function load(user) {
    const { users } = await get("admin/users");
    accounts = users;
    viewer = user.id;
    create.reset();
    describeRole(create.elements.role, $("team-access"));
    $("local-invitation").hidden = location.protocol === "https:" &&
      !/(^|\.)localhost\.?$|^127(?:\.\d+){3}$|^\[::1\]$/.test(location.hostname);
    render();
  }

  function reset() {
    accounts = [];
    viewer = null;
    expanded.clear();
    clearFilters();
    list.replaceChildren();
    $("team-count").textContent = "";
    create.reset();
    $("account-settings").reset();
    $("account-settings").onsubmit = null;
  }

  return { load, reset };
}
