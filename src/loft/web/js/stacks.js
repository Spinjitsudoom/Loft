// The stacks: the whole library as bookcases, signed by series, section or author, with books
// standing face-out. One bar on top chooses how to shelve and narrows what's shown; on a phone its
// filters fold behind one button. Tap a cover and its details slide out beside it.
import { api, authorLine, esc, seriesLine } from "./api.js";
import { coverHTML } from "./cover.js";
import { STATUS_LABELS as STATUS } from "./statusmenu.js";

const KEPT = "loft-stacks";
const BY = [["series", "Series"], ["section", "Sections"], ["author", "Authors"]];
const FORMATS = { pdf: "PDF", epub: "EPUB", cbz: "Comic (CBZ)", cbr: "Comic (CBR)", cb7: "Comic (CB7)",
  mobi: "Kindle (MOBI)", azw: "Kindle (AZW)", azw3: "Kindle (AZW3)", fb2: "FB2", txt: "Text" };
const FILTERS = ["status", "section", "author", "format"];

function remembered() {
  try { return JSON.parse(localStorage.getItem(KEPT) || "{}"); } catch { return {}; }
}

// A book face-out: a button, so it opens its details from the keyboard too.
function faceHTML(b) {
  const reading = b.progress && !b.progress.finished;
  return `<button type="button" class="face${reading ? " is-reading" : ""}" data-book="${b.id}" aria-expanded="false"
      aria-label="${esc(b.title)}${b.authors.length ? `, by ${esc(authorLine(b.authors))}` : ""}${reading ? ", reading" : ""}">${coverHTML(b, 480)}</button>`;
}

// Its details, beside it: the cover isn't shown twice.
function pulledHTML(b) {
  const reading = b.progress && !b.progress.finished;
  return `<div class="pulled" data-pulled="${b.id}">
    <div class="pulled-text">
      <strong>${esc(b.title)}</strong>
      ${b.authors.length ? `<span>${esc(authorLine(b.authors))}</span>` : ""}
      ${b.series ? `<span class="muted">${esc(seriesLine(b))}</span>` : ""}
      ${reading ? `<span class="muted">Page ${b.progress.page + 1} of ${b.progress.pages}</span>` : ""}
      <span class="pulled-actions">
        <a class="btn btn-small btn-primary" href="#/read/${b.id}">${reading ? "Continue" : b.progress ? "Read again" : "Read"}</a>
        <a class="btn btn-small" href="#/book/${b.id}">About</a>
      </span>
    </div>
  </div>`;
}

// On lettered shelves (and the books in no series) a name card stands where one author's books begin.
function shelfHTML(c) {
  const one = faceHTML;
  if (c.kind !== "letter" && c.kind !== "loose") return c.books.map(one).join("");
  let last = null;
  return c.books.map((b) => {
    const who = b.authors[0] || "No author";
    const card = who !== last ? `<span class="divider" aria-hidden="true"><span>${esc(who)}</span></span>` : "";
    last = who;
    return card + one(b);
  }).join("");
}

function caseLink(c) {
  if (c.kind === "series") return `#/all?kind=series&value=${encodeURIComponent(c.title)}&title=${encodeURIComponent(c.title)}`;
  if (c.kind === "author" && c.title !== "Unknown author") return `#/all?kind=author&value=${encodeURIComponent(c.title)}&title=${encodeURIComponent(c.title)}`;
  return "";
}

export async function renderStacks(main, params) {
  const kept = remembered();
  const pick = (k, fallback = "") => (params.has(k) ? params.get(k) : (kept[k] ?? fallback));
  const state = { by: pick("by", "series") };
  for (const f of FILTERS) state[f] = params.get(f) || "";
  if (!BY.some(([k]) => k === state.by)) state.by = "series";
  try { localStorage.setItem(KEPT, JSON.stringify({ by: state.by })); } catch { /* fine */ }

  const q = new URLSearchParams({ by: state.by });
  for (const f of FILTERS) if (state[f]) q.set(f, state[f]);
  const data = await api(`/stacks?${q}`);
  const active = FILTERS.filter((f) => state[f]).length;

  const go = (change) => {
    const next = { ...state, ...change };
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(next)) if (v) p.set(k, v);
    location.hash = `#/stacks?${p}`;
  };
  const select = (name, label, options) => `<label class="pick${state[name] ? " is-set" : ""}">
      <span class="pick-label">${label}</span>
      <select data-filter="${name}">
        <option value="">All</option>
        ${options.map(([v, text, n]) => `<option value="${esc(v)}" ${state[name] === v ? "selected" : ""} ${n === 0 && state[name] !== v ? "disabled" : ""}>${esc(text)}${n != null ? ` (${n})` : ""}</option>`).join("")}
      </select></label>`;
  const f = data.facets;

  main.innerHTML = `<section class="stacks">
    <header class="stacks-head">
      <h1>The stacks</h1>
      <p class="muted">${data.total} ${data.total === 1 ? "book" : "books"}${active ? " match" : " in the library"}</p>
    </header>
    <div class="stacks-bar">
      <div class="segmented" role="radiogroup" aria-label="Shelve by">${BY.map(([k, label]) =>
        `<button type="button" role="radio" aria-checked="${state.by === k}" data-by="${k}">${label}</button>`).join("")}</div>
      <button class="btn btn-small stacks-filter-toggle" type="button" data-toggle aria-expanded="false">
        Filters${active ? ` <span class="count">${active}</span>` : ""}</button>
      <div class="stacks-filters" data-filters>
        ${select("status", "Reading", Object.entries(STATUS).map(([k, label]) => [k, label, f.status[k]]))}
        ${select("section", "Section", Object.entries(f.section).map(([k, n]) => [k, k, n]))}
        ${select("author", "Author", Object.entries(f.author).map(([k, n]) => [k, k, n]))}
        ${Object.keys(f.format).length > 1 || state.format ? select("format", "Format", Object.entries(f.format).map(([k, n]) => [k, FORMATS[k] || k.toUpperCase(), n])) : ""}
        ${active ? `<button class="link-btn" type="button" data-clear>Clear filters</button>` : ""}
      </div>
    </div>
    ${data.cases.length ? data.cases.map((c) => `<section class="case" aria-label="${esc(c.title)}" data-trail="${esc(c.title)}">
        <header class="case-sign">
          <h2>${esc(c.title)}</h2><span class="case-count">${c.count}</span>
          ${caseLink(c) ? `<a class="see-all" href="${caseLink(c)}">See all</a>` : ""}
        </header>
        <div class="case-shelf">
          <div class="case-row">${shelfHTML(c)}</div>
        </div>
      </section>`).join("")
      : active ? `<div class="empty"><p>No books match those filters.</p><button class="btn" type="button" data-clear>Clear filters</button></div>`
      : `<div class="empty"><p>The shelves are empty.</p><a class="btn" href="#/add">Add books</a></div>`}
  </section>`;

  const books = new Map(data.cases.flatMap((c) => c.books).map((b) => [String(b.id), b]));
  main.querySelectorAll("[data-by]").forEach((b) => b.addEventListener("click", () => go({ by: b.dataset.by })));
  main.querySelectorAll("[data-filter]").forEach((s) => s.addEventListener("change", () => go({ [s.dataset.filter]: s.value })));
  main.querySelectorAll("[data-clear]").forEach((b) => b.addEventListener("click", () => go(Object.fromEntries(FILTERS.map((k) => [k, ""])))));
  const toggle = main.querySelector("[data-toggle]");
  toggle.addEventListener("click", () => {
    const open = main.querySelector("[data-filters]").classList.toggle("is-open");
    toggle.setAttribute("aria-expanded", String(open));
  });

  // Tap a cover: its details slide out beside it; tap again (or another, or Escape) to put them back.
  const putBack = () => {
    main.querySelectorAll(".pulled").forEach((p) => {
      p.classList.remove("is-out");
      setTimeout(() => p.remove(), 260);
    });
    main.querySelectorAll(".face[aria-expanded=true]").forEach((f) => f.setAttribute("aria-expanded", "false"));
  };
  main.addEventListener("click", (e) => {
    const face = e.target.closest(".face");
    if (!face) return;
    const wasOut = face.getAttribute("aria-expanded") === "true";
    putBack();
    if (wasOut) return;
    face.setAttribute("aria-expanded", "true");
    face.insertAdjacentHTML("afterend", pulledHTML(books.get(face.dataset.book)));
    const pulled = face.nextElementSibling;
    requestAnimationFrame(() => {
      pulled.classList.add("is-out");
      setTimeout(() => pulled.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "nearest" }), 200);
    });
  });
  const onKey = (e) => { if (e.key === "Escape") putBack(); };
  document.addEventListener("keydown", onKey);
  window.addEventListener("hashchange", () => document.removeEventListener("keydown", onKey), { once: true });
}
