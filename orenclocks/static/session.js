import { byId as $ } from "./ui.js";

const lockKey = "orenclocks:locked";
const openMarker = "open-reserved";
const idleMs = 15 * 60 * 1000;

export function sessionControls({ getSession, signIn, request, run, notice, announce, reload }) {
  let lastInput = Date.now();
  let timer;
  let localLock = "";
  let signedInHere = false;
  let resumeNumber = 0;

  function setLock(reason) {
    localLock = reason;
    signedInHere = !reason;
    try {
      // Reserve at least as much space as the longest lock value on sign-in.
      localStorage.setItem(lockKey, reason || openMarker);
      sessionStorage.removeItem(lockKey);
    } catch {
      try {
        if (reason) sessionStorage.setItem(lockKey, reason);
        else sessionStorage.removeItem(lockKey);
      } catch { /* A new page must pass the storage test below. */ }
    }
  }

  function locked() {
    try {
      if (localLock) return localLock;
      const marker = localStorage.getItem(lockKey);
      if (marker && marker !== openMarker) return marker;
      if (!getSession() && !signedInHere) {
        if (sessionStorage.getItem(lockKey)) return "locked";
        // Readable storage can still be full or write-protected.
        localStorage.setItem(lockKey, openMarker);
        if (localStorage.getItem(lockKey) !== openMarker) return "locked";
      }
      return "";
    }
    catch { return signedInHere ? "" : localLock || "locked"; }
  }

  function clear() {
    clearTimeout(timer);
    signedInHere = false;
    resumeNumber++;
    $("security").hidden = true;
    document.documentElement.classList.remove("concealed");
  }

  function lock(reason, message, error = true) {
    setLock(reason);
    signIn();
    announce("lock");
    notice(message, error);
  }

  function expire() {
    if (!getSession()) return;
    lock("idle", "Locked after inactivity. Sign in again to continue.");
  }

  function activity() {
    if (!getSession()) return;
    clearTimeout(timer);
    lastInput = Date.now();
    timer = setTimeout(expire, idleMs);
    if (document.hidden) conceal();
  }

  function input() {
    if (!getSession()) return;
    if (Date.now() - lastInput >= idleMs) expire();
    else activity();
  }

  for (const event of ["keydown", "pointerdown", "touchstart", "wheel"])
    document.addEventListener(event, input, { capture: true, passive: true });

  function showPassword() {
    const current = getSession();
    if (!current) return;
    const required = Boolean(current.user.must_change_password);
    $("tabs").hidden = $("workspace").hidden = $("signin").hidden = true;
    $("security").hidden = $("account").hidden = false;
    $("person").disabled = true;
    $("cancel-password").hidden = required;
    $("password-help").textContent = required
      ? "Enter your temporary password and choose a personal password before continuing."
      : "Enter your current password to confirm this change.";
    $("password-form").reset();
    document.title = "Change password · Orenclocks";
    $("password-form").elements.current_password.focus();
  }

  $("person").onclick = $("password-link").onclick = showPassword;
  $("cancel-password").onclick = reload;
  $("password-form").onsubmit = event => {
    event.preventDefault();
    const form = event.target;
    const data = Object.fromEntries(new FormData(form));
    if (data.new_password !== data.confirm_password) {
      form.elements.confirm_password.focus();
      notice("The new passwords do not match.", true);
      return;
    }
    form.reset();
    run(async () => {
      const expected = getSession();
      try {
        const { data: result } = await request("change-password", "POST", {
          current_password: data.current_password, new_password: data.new_password
        });
        if (!result.signed_out) throw new Error();
        lock("signed-out", "Password changed. Sign in with your new password.", false);
      } catch (error) {
        if (expected !== getSession()) return;
        if (error.status && error.status < 500) throw error;
        lock("locked", "Password change could not be confirmed. Try signing in with the new password. If needed, contact your administrator.");
      }
    });
  };

  $("logout").onclick = () => run(async () => {
    // Clear every view before the first network wait. The marker also guards
    // reload and back navigation while an offline cookie may still be valid.
    const token = getSession().csrf_token;
    lock("pending", "Screen locked. Confirming sign-out…", false);
    try {
      const { data } = await request("logout", "POST", {}, null, token);
      if (data.signed_out !== true) throw new Error();
    } catch (error) {
      if (error.status !== 401) {
        notice("Screen locked. Server sign-out is unconfirmed. Reconnect and sign in again to replace the old session.", true);
        return;
      }
    }
    setLock("signed-out");
    notice("Signed out.");
  });

  function conceal() {
    if (!getSession()) return;
    resumeNumber++;
    document.documentElement.classList.add("concealed");
  }

  async function resume() {
    if (document.hidden) return;
    const previous = getSession();
    if (!previous) return;
    if (Date.now() - lastInput >= idleMs) return expire();
    if (locked()) return signIn();
    const sequence = ++resumeNumber;
    try {
      const { data } = await request("session");
      if (sequence !== resumeNumber) return;
      if (previous.csrf_token !== data.csrf_token || previous.user.role !== data.user.role ||
          previous.user.id !== data.user.id || previous.user.org_id !== data.user.org_id ||
          previous.user.must_change_password !== data.user.must_change_password)
        throw new Error();
      document.documentElement.classList.remove("concealed");
    } catch {
      if (sequence !== resumeNumber) return;
      signIn();
      notice("Could not verify the returning session. Sign in again.", true);
    }
  }

  document.addEventListener("visibilitychange", () => document.hidden ? conceal() : resume());
  window.addEventListener("pagehide", conceal);
  window.addEventListener("pageshow", event => { if (event.persisted) resume(); });
  window.addEventListener("storage", event => {
    if (event.key === lockKey && event.newValue && event.newValue !== openMarker && getSession()) signIn();
  });

  return { locked, clear, activity, showPassword, unlock: () => setLock("") };
}
