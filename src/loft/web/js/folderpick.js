// The folder picker: browse the server's folders instead of typing a path. Admins only (the server
// checks). Shows folder names only; hidden folders are listed too.

import { api, esc, icon } from "./api.js";

const ALREADY = "This folder is already in your library.";

const windowsy = (p) => /^[A-Za-z]:[\\/]/.test(p) || p.startsWith("\\\\");
const tidy = (p) => {
  let s = String(p || "").trim();
  while (s.length > 1 && /[\\/]$/.test(s) && !/^[A-Za-z]:[\\/]$/.test(s)) s = s.slice(0, -1);
  return windowsy(s) ? s.replace(/\//g, "\\").toLowerCase() : s;
};

/** The note to show when `path` is already one of the books folders, else "". */
export function alreadyNote(path, already = []) {
  const p = tidy(path);
  if (!p) return "";
  return already.some((a) => tidy(a) === p) ? ALREADY : "";
}

/** `name` inside `path`, joined with the separator the path already uses. */
export function childPath(path, name) {
  const sep = windowsy(path) || (path.includes("\\") && !path.includes("/")) ? "\\" : "/";
  return /[\\/]$/.test(path) ? path + name : path + sep + name;
}

/** Open the picker at `start` (or the home folder). Resolves to the chosen path, or null. */
export function pickFolder({ start = "", already = [] } = {}) {
  return new Promise((resolve) => {
    const d = document.createElement("dialog");
    d.className = "folderpick";
    d.setAttribute("aria-labelledby", "fp-title");
    d.innerHTML = `
      <form method="dialog">
        <h2 id="fp-title">Choose a folder</h2>
        <div class="fp-places" data-places></div>
        <div class="fp-bar">
          <button class="btn btn-small fp-up" type="button" data-up aria-label="Up one folder">${icon("up")}</button>
          <input data-path aria-label="Folder path" autocomplete="off" spellcheck="false">
        </div>
        <ul class="fp-list" data-list></ul>
        <p class="fp-note" data-note role="status"></p>
        <div class="fp-actions">
          <button class="btn" value="cancel">Cancel</button>
          <button class="btn btn-primary" type="button" data-choose>Choose this folder</button>
        </div>
      </form>`;
    document.body.append(d);
    const $ = (s) => d.querySelector(s);
    let here = null;   // the listing on show
    let chosen = null;

    const show = (l) => {
      here = l;
      $("[data-path]").value = l.path;
      $("[data-up]").disabled = !l.parent;
      $("[data-places]").innerHTML = l.places.map((p) =>
        `<button class="btn btn-small${p.path === l.path ? " is-here" : ""}" type="button" data-go="${esc(p.path)}" title="${esc(p.path)}">${esc(p.label)}</button>`).join("");
      $("[data-list]").innerHTML = l.folders.length
        ? l.folders.map((f) => `<li><button type="button" data-into="${esc(f)}">${icon("shelf")}<span>${esc(f)}</span></button></li>`).join("")
        : `<li class="muted fp-empty">No folders inside.</li>`;
      $("[data-list]").scrollTop = 0;
      note(alreadyNote(l.path, already));
    };
    const note = (text, bad = false) => {
      $("[data-note]").textContent = text;
      $("[data-note]").classList.toggle("is-bad", bad);
    };
    const go = async (path, { fallback = false } = {}) => {
      try { show(await api(`/folders?path=${encodeURIComponent(path)}`)); }
      catch (err) {
        if (fallback) return go("");
        note(err.message, true);
        if (here) $("[data-path]").value = here.path;
      }
    };

    d.addEventListener("click", (e) => {
      if (e.target === d) { d.close(); return; }   // a tap outside closes it
      const into = e.target.closest("[data-into]");
      if (into && here) go(childPath(here.path, into.dataset.into));
      const place = e.target.closest("[data-go]");
      if (place) go(place.dataset.go);
    });
    $("[data-up]").addEventListener("click", () => { if (here?.parent) go(here.parent); });
    $("[data-path]").addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      go($("[data-path]").value.trim());
    });
    $("[data-choose]").addEventListener("click", () => {
      if (!here) return;
      chosen = here.path;
      d.close();
    });
    d.addEventListener("close", () => { d.remove(); resolve(chosen); });
    d.showModal();
    go(start, { fallback: true });
  });
}

/** Add a "Browse…" button to a folder form: choosing fills its path box and submits the form. */
export function wireBrowse(form, { already = [] } = {}) {
  if (!form) return;
  const b = document.createElement("button");
  b.className = "btn";
  b.type = "button";
  b.textContent = "Browse…";
  form.querySelector("[type=submit]").before(b);
  b.addEventListener("click", async () => {
    const path = await pickFolder({ start: form.path.value.trim(), already });
    if (path === null) return;
    form.path.value = path;
    form.requestSubmit();
  });
}
