// A book's own page. Admins can turn it into its own edit form: the same page, with fields in place.
import { api, esc, icon, putRaw, seriesLine } from "./api.js";
import { coverHTML } from "./cover.js";
import { canRead, shelfHTML, wireShelves } from "./home.js";
import { clearErrors, detailFields, fillForm, readDetails, showError, showLookup } from "./edit.js";
import { comicHints, creditHTML } from "./match.js";
import { shelfButtonHTML, wireShelfMenu } from "./shelfmenu.js";
import { statusButtonHTML, wireStatusMenu } from "./statusmenu.js";
import { state } from "./main.js";
import { wireDownload } from "./downloads.js";
import { wireDiscussion } from "./discussion.js";
import { searchTitle } from "./titles.js";
import { removalPlan } from "./removal.js";
import { trailFor, trailHTML, wireTrail } from "./trail.js";
import { averageText } from "./pagejump.js";
import { starsHTML, wireStars } from "./stars.js";
import { clock, leftText, lengthText } from "./audio.js";
import { play, playerState } from "./player.js";

// ---------- an audiobook's page (from LibriVox) ----------

function readersText(audio) {
  const names = [...new Set(audio.tracks.flatMap((t) => t.readers))];
  if (!names.length) return "";
  if (names.length <= 3) return `Read by ${names.join(names.length === 2 ? " and " : ", ")}`;
  return `Read by ${names.length} volunteers`;
}

function listenLabel(place) {
  if (!place) return "Listen";
  if (place.finished) return "Listen again";
  return `Resume chapter ${place.track + 1}`;
}

function chapterListHTML(audio, current) {
  // Readers under each chapter only when there's more than one of them; one reads them all otherwise.
  const several = new Set(audio.tracks.flatMap((t) => t.readers)).size > 1;
  return audio.tracks.map((t) => `<li class="ch${current !== null && t.number < current ? " done" : ""}${t.number === current ? " now" : ""}">
    <button type="button" class="ch-btn" data-listen-ch="${t.number}">
      <span class="ch-mark">${t.number === current ? icon("headphones") : current !== null && t.number < current ? icon("tick") : `<span class="ch-n">${t.number + 1}</span>`}</span>
      <span class="ch-title">${esc(t.title)}${several && t.readers.length ? `<span class="ch-reader muted">${esc(t.readers.join(", "))}</span>` : ""}</span>
      <span class="ch-time">${clock(t.seconds)}</span></button></li>`).join("");
}

function currentTrack(b) {
  const now = playerState();
  if (now && now.bookId === b.id) return now.track;
  return b.audio.place && !b.audio.place.finished ? b.audio.place.track : null;
}

function wireListening(main, b) {
  const button = main.querySelector("[data-listen]");
  const list = main.querySelector("[data-chapters]");
  const error = main.querySelector("[data-book-error]");
  const start = async (at) => {
    try { await play(b.id, at); error.hidden = true; } catch (e) { error.textContent = e.message; error.hidden = false; }
  };
  button.addEventListener("click", () => start(b.audio.place && b.audio.place.finished ? { track: 0, seconds: 0 } : {}));
  list.addEventListener("click", (e) => {
    const ch = e.target.closest("[data-listen-ch]");
    if (ch) start({ track: Number(ch.dataset.listenCh), seconds: 0 });
  });
  const redraw = (e) => {
    if (!document.body.contains(list)) {
      window.removeEventListener("loft:listening", redraw);
      window.removeEventListener("loft:listened", saved);
      return;
    }
    if (e.detail.bookId !== b.id) return;
    list.innerHTML = chapterListHTML(b.audio, currentTrack(b));
  };
  // The first listen checks the book out and makes it Reading: show that.
  let refreshed = false;
  const saved = (e) => {
    if (!document.body.contains(list) || e.detail.bookId !== b.id || refreshed) return;
    refreshed = true;
    main.dispatchEvent(new CustomEvent("loft:shelves"));
  };
  window.addEventListener("loft:listening", redraw);
  window.addEventListener("loft:listened", saved);
}

function size(bytes) {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

function readLabel(p) {
  if (!p) return "Read";
  if (p.finished) return "Read again";
  return `Continue from page ${p.page + 1}`;
}

function link(kind, value, label = value) {
  return `<a href="#/all?kind=${kind}&value=${encodeURIComponent(value)}&title=${encodeURIComponent(value)}">${esc(label)}</a>`;
}

function publishedText(value) {
  if (!value) return "";
  const parts = value.split("-").map(Number);
  if (parts.length === 1) return String(parts[0]);
  const date = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2] || 1));
  return date.toLocaleDateString(undefined, { year: "numeric", month: "long", ...(parts[2] ? { day: "numeric" } : {}), timeZone: "UTC" });
}

function dayText(at) {
  const d = new Date(at * 1000);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString(undefined, sameYear ? { day: "numeric", month: "long" } : { day: "numeric", month: "long", year: "numeric" });
}

/** "Cassidy", "Cassidy and Ben", "Cassidy, Ben and 2 others". */
export function namesText(names) {
  if (names.length <= 2) return names.join(" and ");
  if (names.length === 3) return `${names[0]}, ${names[1]} and ${names[2]}`;
  return `${names[0]}, ${names[1]} and ${names.length - 2} others`;
}

function loanHTML(loan) {
  const mine = loan.mine
    ? `<span>Checked out to you since ${esc(dayText(loan.mine.out_at))}.</span>
       <button class="link-btn" type="button" data-loan="return">Return</button>`
    : `<button class="btn btn-small" type="button" data-loan="out">${icon("bookmark")}Check out</button>`;
  const others = loan.others.length ? `<span class="muted">Also checked out by ${esc(namesText(loan.others))}.</span>` : "";
  return `${mine}${others}`;
}

function ratingHTML(r) {
  return `${starsHTML(r.mine)}<span class="rating-average muted">${esc(averageText(r.average, r.count))}</span>`;
}

export async function renderBook(main, id, params = new URLSearchParams()) {
  const b = await api(`/books/${id}`);
  const editing = state.me.admin && params.get("edit");
  if (editing) return renderEditor(main, b, params.get("edit") === "cover");

  // An audiobook's author leads to their other recordings on LibriVox; a book's, to their books here.
  const authors = b.authors.map((a) => b.audio ? `<a href="#/listen?q=${encodeURIComponent(a)}">${esc(a)}</a>` : link("author", a)).join(" and ");
  const paragraphs = (b.description || "").split(/\n{2,}/).filter(Boolean)
    .map((p) => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");
  const audio = b.audio || null;
  const facts = audio ? [
    ["Length", esc(lengthText(audio.seconds))],
    audio.place && !audio.place.finished && ["Left", esc(leftText(audio, audio.place).replace(/ left$/, ""))],
    ["Chapters", String(audio.tracks.length)],
    b.language && ["Language", esc(b.language)],
  ].filter(Boolean) : [
    b.publisher && ["Publisher", esc(b.publisher)],
    b.published && ["Published", esc(publishedText(b.published))],
    b.language && ["Language", esc(b.language)],
  ].filter(Boolean);
  const trail = trailHTML(await trailFor(b), b.id);

  main.innerHTML = `${trail}<article class="book-page${trail ? " has-trail" : ""}" style="--glow: ${esc(b.color || "#3a2a1e")}">
    <div class="book-page-cover">${audio ? coverHTML(b, 480, "rec-large", false) : coverHTML(b, 480, "book-thick")}</div>
    <div class="book-page-text">
      ${audio ? `<p class="audio-kicker">${icon("headphones")}Audiobook from LibriVox</p>` : ""}
      <h1 class="book-page-title">${esc(b.title)}</h1>
      ${authors ? `<p class="book-page-author">${authors}</p>` : ""}
      ${audio && readersText(audio) ? `<p class="book-page-reader">${esc(readersText(audio))}</p>` : ""}
      ${b.series ? `<p class="book-page-series">${link("series", b.series, seriesLine(b))}</p>` : ""}
      ${b.rating ? `<div class="book-rating" data-rating>${ratingHTML(b.rating)}</div>` : ""}
      <div class="files">
        ${audio ? `<button class="btn btn-primary" type="button" data-listen>${icon("play")}${esc(listenLabel(audio.place))}</button>` : ""}
        ${canRead(b) ? `<a class="btn btn-primary" href="#/read/${b.id}${b.progress && b.progress.finished ? "?page=0" : ""}">${readLabel(b.progress)}</a>` : ""}
        ${canRead(b) ? `<span class="download-slot" data-download></span>` : ""}
        ${b.files.map((f) => `<a class="btn ${!canRead(b) && f === b.files[0] ? "btn-primary" : ""}" href="/api/files/${f.id}" download
          title="Save the ${esc(f.format.toUpperCase())} file itself, to read in another app">
          ${icon("file")}Save ${esc(f.format.toUpperCase())} file<span class="file-size">${size(f.size)}</span></a>`).join("")}
        ${statusButtonHTML(b)}
        ${shelfButtonHTML(b)}
        ${state.me.admin ? `<a class="btn" href="#/book/${b.id}?edit=1">${icon("edit")}Edit</a>` : ""}
      </div>
      ${b.loan ? `<p class="loan-line" data-loan-line>${loanHTML(b.loan)}</p>` : ""}
      <p class="form-error" data-book-error role="alert" hidden></p>
      ${paragraphs ? `<div class="description">${paragraphs}</div>` : ""}
      ${facts.length ? `<dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>` : ""}
      ${creditHTML(b)}
      ${b.tags.length ? `<ul class="tags">${b.tags.map((t) => `<li>${link("tag", t)}</li>`).join("")}</ul>` : ""}
      ${audio ? `<section class="chapters" aria-labelledby="chapters-head"><h2 id="chapters-head">Chapters</h2>
        <ol class="ch-list" data-chapters>${chapterListHTML(audio, currentTrack(b))}</ol>
        <p class="lv-credit muted">Recorded by <a href="https://librivox.org" target="_blank" rel="noopener">LibriVox</a> volunteers, played from archive.org.</p></section>` : ""}
    </div>
  </article>
  <section class="book-talk" id="discussion" aria-labelledby="talk-head">
    <h2 id="talk-head">Discussion</h2>
    <div data-talk></div>
  </section>
  ${b.series_books.length ? shelfHTML({ title: `More in ${b.series}`, kind: "series", value: b.series, books: b.series_books, trail: false }) : ""}`;
  wireShelves(main);
  wireTrail(main);
  wireStatusMenu(main, b);
  wireShelfMenu(main, b);
  wireRatingAndLoan(main, b);
  if (audio) wireListening(main, b);
  const slot = main.querySelector("[data-download]");
  if (slot) wireDownload(slot, b);
  wireDiscussion(main.querySelector("[data-talk]"), b.id);
  if (params.get("discussion")) main.querySelector("#discussion").scrollIntoView({ block: "start" });
}

function wireRatingAndLoan(main, b) {
  const error = main.querySelector("[data-book-error]");
  const fail = (e) => { error.textContent = e.message; error.hidden = false; };
  const rating = main.querySelector("[data-rating]");
  if (rating) {
    wireStars(rating, async (stars) => {
      try {
        b.rating = await api(`/books/${b.id}/rating`, { method: "PUT", body: { stars } });
        rating.querySelector(".rating-average").textContent = averageText(b.rating.average, b.rating.count);
        error.hidden = true;
      } catch (e) { fail(e); throw e; }
    });
  }
  const line = main.querySelector("[data-loan-line]");
  if (line) {
    // A status set in the Status or Shelves menu can check the book out or return it.
    main.addEventListener("loft:shelves", async () => {
      try {
        const fresh = await api(`/books/${b.id}`);
        if (fresh.loan && document.body.contains(line)) { b.loan = fresh.loan; line.innerHTML = loanHTML(b.loan); }
      } catch { /* the line stays as it was */ }
    });
    line.addEventListener("click", async (e) => {
      const button = e.target.closest("[data-loan]");
      if (!button) return;
      button.disabled = true;
      try {
        b.loan = await api(`/books/${b.id}/loan`, { method: button.dataset.loan === "out" ? "POST" : "DELETE" });
        line.innerHTML = loanHTML(b.loan);
        error.hidden = true;
      } catch (err) { fail(err); button.disabled = false; }
    });
  }
}

const SPLIT = [[null, "Automatic"], [true, "Split them"], [false, "Don’t split"]];
const WRAP = [[null, "Automatic"], [true, "Front first"], [false, "As scanned"]];
const DIRECTION = [[false, "Left to right"], [true, "Right to left (manga)"]];
// A picture book's pages are designed, not scanned: Loft never splits them by itself, so splitting
// is off (null, or false from before) or on.
const SPLIT_FIXED = [[null, "Don’t split"], [true, "Split them"]];
const WRAP_FIXED = [[null, "Automatic"], [true, "Front first"], [false, "As the book has it"]];
const PICTURE_BOOK_FORMATS = ["epub", "azw3", "azw", "mobi"];  // flowing formats a picture book can come in

const arrangedNote = (f) => f.arranged ? "You’ve moved or hidden pages in this book." : "As the file has them.";

function layoutHTML(b) {
  const files = b.files.filter((f) => f.layout);
  if (!files.length) return "";
  const seg = (f, key, options, on = (v) => f.layout[key] === v) => `<div class="segmented" role="radiogroup">${options.map(([v, label]) =>
    `<button type="button" role="radio" aria-checked="${on(v)}" data-file="${f.id}" data-layout="${key}" data-value="${v}">${label}</button>`).join("")}</div>`;
  const split = (f) => (f.fixed ? seg(f, "split", SPLIT_FIXED, (v) => (v === true) === (f.layout.split === true)) : seg(f, "split", SPLIT));
  return `<section class="edit-pages">
    <h2>Pages</h2>
    <p class="muted">${files.every((f) => f.fixed) ? "Which way the pages turn, their order, and splitting pages that hold two printed pages."
      : "Which way the pages turn, and fixes for when Loft guesses a scan’s layout wrong."} Changes save at once.</p>
    ${files.map((f) => `
      ${files.length > 1 ? `<h3>${esc(f.format.toUpperCase())}</h3>` : ""}
      <h3>Reading direction</h3>${seg(f, "rtl", DIRECTION)}
      <h3>${f.fixed ? "Two printed pages on one page" : "Two printed pages in one scan"}</h3>${split(f)}
      <p class="muted seg-hint">${f.fixed ? "For books made from scans: cuts only the wide pages in two."
        : "Split them cuts only the wide scans in two; ordinary pages stay whole."}</p>
      <h3>${f.fixed ? "Wraparound cover (back and front on one page)" : "Wraparound cover (back and front in one scan)"}</h3>${seg(f, "wraparound", f.fixed ? WRAP_FIXED : WRAP)}
      <h3>Page order</h3>
      <div class="arrange-row">
        <span class="muted" data-arranged-note="${f.id}">${arrangedNote(f)}</span>
        <button class="btn btn-small" type="button" data-arrange="${f.id}">Arrange pages</button>
      </div>`).join("")}
    <p class="form-error" data-layout-error role="alert" hidden></p>
  </section>`;
}

// Each file, with a Delete that only marks it: marked files go when the admin saves.
function filesFieldHTML(b) {
  if (!b.files.length && !b.audio) return "";
  const rows = b.files.length
    ? b.files.map((f) => `<li class="edit-file" data-file-row="${f.id}">
        <span class="edit-file-name">${icon("file")}${esc(f.name || f.format.toUpperCase())}</span>
        <span class="file-size">${size(f.size)}</span>
        <span class="edit-file-note" hidden>Deleted when you save</span>
        <button class="btn btn-small" type="button" data-mark-file="${f.id}" aria-pressed="false">Delete</button></li>`).join("")
    : `<li class="edit-file" data-file-row="recording">
        <span class="edit-file-name">${icon("headphones")}Kept from LibriVox</span>
        <span class="edit-file-note" hidden>Removed when you save</span>
        <button class="btn btn-small" type="button" data-mark-file="recording" aria-pressed="false">Remove from library</button></li>`;
  return `<section class="edit-files" aria-labelledby="edit-files-head">
    <h2 class="edit-files-head" id="edit-files-head">${b.files.length > 1 ? "Files" : "File"}</h2>
    <ul>${rows}</ul>
    <p class="field-hint">Nothing is deleted until you save. Cancel keeps everything.</p></section>`;
}

function wireFileMarks(main) {
  const marked = new Set();
  const flags = { recording: false };
  main.querySelectorAll("[data-mark-file]").forEach((button) => {
    const label = button.textContent;
    button.addEventListener("click", () => {
      const key = button.dataset.markFile;
      const on = button.getAttribute("aria-pressed") !== "true";
      if (key === "recording") flags.recording = on;
      else if (on) marked.add(Number(key));
      else marked.delete(Number(key));
      button.setAttribute("aria-pressed", String(on));
      button.textContent = on ? "Keep" : label;
      const row = button.closest("[data-file-row]");
      row.classList.toggle("marked", on);
      row.querySelector(".edit-file-note").hidden = !on;
    });
  });
  return { marked, flags };
}

// Only what the admin actually changed is sent: each field sent is locked against later scans.
function changedDetails(b, now) {
  const same = (key, a, c) => {
    if (key === "authors" || key === "tags") return JSON.stringify(a || []) === JSON.stringify(c || []);
    if (key === "series_index") return (a ?? null) === (c ?? null);
    return String(a ?? "").replace(/\r\n/g, "\n").trim() === String(c ?? "").replace(/\r\n/g, "\n").trim();
  };
  return Object.fromEntries(Object.entries(now).filter(([key, value]) => !same(key, b[key], value)));
}

function renderEditor(main, b, coversFirst) {
  const back = `#/book/${b.id}`;
  main.innerHTML = `<article class="book-page editing" style="--glow: ${esc(b.color || "#3a2a1e")}">
    <div class="book-page-cover">
      <div data-cover>${coverHTML(b, 480, "book-thick")}</div>
      <div class="cover-tools">
        <label class="btn btn-small file-pick">${icon("plus")}Upload a picture<input type="file" accept="image/*" data-cover-file hidden></label>
        <button class="btn btn-small" type="button" data-cover-find>Find covers online</button>
        ${b.has_cover ? `<button class="btn btn-small" type="button" data-cover-none>No cover</button>` : ""}
      </div>
      <p class="form-error" data-cover-error role="alert" hidden></p>
      <div class="lookup" data-cover-picks hidden></div>
    </div>
    <form class="book-page-text edit-form" novalidate>
      <p class="edit-lede">Editing. What you change here is kept, even when the book’s file or Calibre changes.</p>
      ${detailFields(b)}
      ${filesFieldHTML(b)}
      <div class="edit-actions">
        <button class="btn btn-primary" type="submit">Save changes</button>
        <a class="btn" href="${back}">Cancel</a>
        <button class="btn" type="button" data-fill>Look up details</button>
      </div>
      <p class="form-error" data-form-error role="alert" hidden></p>
      <div class="lookup" data-fill-picks hidden></div>
      <div data-pages-slot>${layoutHTML(b)}</div>
    </form>
  </article>`;

  const form = main.querySelector(".edit-form");
  const formError = main.querySelector("[data-form-error]");
  let pickedCover = null;  // a picked match's cover, kept on Save
  const coverError = main.querySelector("[data-cover-error]");
  const fail = (box, message) => { box.textContent = message; box.hidden = false; };
  const comic = b.files.some((f) => f.layout);  // shown page by page: worth asking AniList too
  const marks = wireFileMarks(main);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearErrors(form);
    formError.hidden = true;
    const button = form.querySelector("[type=submit]");
    button.disabled = true;
    const removal = removalPlan(b, marks.marked, marks.flags.recording);
    if (removal && !confirm(removal.confirm)) {
      button.disabled = false;
      return;
    }
    try {
      if (removal && removal.whole) {   // the book goes: its details needn't be saved first
        await api(`/books/${b.id}`, { method: "DELETE" });
        location.hash = "#/";
        return;
      }
      const changed = changedDetails(b, readDetails(form));
      if (Object.keys(changed).length) await api(`/books/${b.id}`, { method: "PATCH", body: changed });
      if (pickedCover) await api(`/books/${b.id}/cover/lookup`, { method: "POST", body: { url: pickedCover } });
      if (removal) await api(`/books/${b.id}/files`, { method: "DELETE", body: { files: removal.files } });
      location.hash = back;
    } catch (err) {
      const left = showError(form, err.message);
      if (left) fail(formError, left);
      button.disabled = false;
    }
  });

  main.querySelector("[data-fill]").addEventListener("click", () => {
    const d = readDetails(form);
    showLookup(main.querySelector("[data-fill-picks]"), { title: searchTitle(d.title), author: d.authors[0] || "", comic, book: b.id, hints: comicHints(d) }, async (c) => {
      await fillForm(form, c);
      if (c.cover_url) {
        // The match's cover too, kept with the details when they're saved.
        pickedCover = c.cover_url;
        main.querySelector("[data-cover]").innerHTML = `<img class="picked-cover" src="${esc(c.thumb_url || c.cover_url)}" alt="">
          <p class="field-hint">This cover is kept when you save.</p>`;
      }
      main.querySelector("[data-fill-picks]").hidden = true;
    });
  });

  const showCover = (book) => {
    main.querySelector("[data-cover]").innerHTML = coverHTML(book, 480, "book-thick");
    main.querySelector("[data-cover-picks]").hidden = true;
  };
  main.querySelector("[data-cover-file]").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    coverError.hidden = true;
    try { showCover(await putRaw(`/books/${b.id}/cover`, file)); }
    catch (err) { fail(coverError, err.message); }
  });
  main.querySelector("[data-cover-find]").addEventListener("click", () => {
    const d = readDetails(form);
    coverError.hidden = true;
    showLookup(main.querySelector("[data-cover-picks]"), { title: searchTitle(d.title), author: d.authors[0] || "", comic, book: b.id, hints: comicHints(d) }, async (c) => {
      pickedCover = null;
      try { showCover(await api(`/books/${b.id}/cover/lookup`, { method: "POST", body: { url: c.cover_url } })); }
      catch (err) { fail(coverError, err.message); }
    }, { covers: true });
  });
  main.querySelector("[data-cover-none]")?.addEventListener("click", async (e) => {
    try { showCover(await api(`/books/${b.id}/cover`, { method: "DELETE" })); e.target.remove(); }
    catch (err) { fail(coverError, err.message); }
  });

  const slot = main.querySelector("[data-pages-slot]");
  const queue = { saving: Promise.resolve() };
  wirePages(slot, b, queue);
  findPictureBooks(slot, b, queue);

  if (coversFirst) main.querySelector("[data-cover-find]").click();
  else form.elements.title.focus();
}

// The Pages section's buttons. The pressed button lights up at once; saves go one after another, in
// the order pressed (queue.saving), so a slow one can't land after a later one and undo it. A save
// that fails puts the old choice back.
function wirePages(slot, b, queue) {
  const fail = (box, message) => { box.textContent = message; box.hidden = false; };
  const choose = (group, value) => group.querySelectorAll("button").forEach((x) =>
    x.setAttribute("aria-checked", String(JSON.parse(x.dataset.value) === value)));
  slot.querySelectorAll("[data-layout]").forEach((btn) => btn.addEventListener("click", () => {
    const layoutError = slot.querySelector("[data-layout-error]");
    const f = b.files.find((x) => x.id === Number(btn.dataset.file));
    const key = btn.dataset.layout;
    const value = JSON.parse(btn.dataset.value);
    const before = f.layout[key];
    if (value === before) return;
    layoutError.hidden = true;
    f.layout = { ...f.layout, [key]: value };
    choose(btn.parentElement, value);
    const layout = f.layout;
    queue.saving = queue.saving.then(() => api(`/files/${f.id}/layout`, { method: "PATCH", body: layout }).catch((err) => {
      if (f.layout[key] === value) {
        f.layout = { ...f.layout, [key]: before };
        choose(btn.parentElement, before);
      }
      fail(layoutError, err.message);  // beside the buttons, not off at the top of the page
    }));
  }));

  slot.querySelectorAll("[data-arrange]").forEach((btn) => btn.addEventListener("click", async () => {
    const layoutError = slot.querySelector("[data-layout-error]");
    const f = b.files.find((x) => x.id === Number(btn.dataset.arrange));
    layoutError.hidden = true;
    btn.disabled = true;
    try {
      const { openArrange } = await import("./arrange.js");
      await openArrange(f, { onClose: (custom) => {
        f.arranged = custom;
        slot.querySelector(`[data-arranged-note="${f.id}"]`).textContent = arrangedNote(f);
      } });
    } catch (err) { fail(layoutError, err.message); }
    btn.disabled = false;
  }));
}

// Which of the book's EPUB and Kindle files are picture books (fixed-layout), read as pages and so
// with page settings too. Only the edit page asks (opening the book to find out); a file that can't
// be opened simply has none.
async function findPictureBooks(slot, b, queue) {
  const files = b.files.filter((f) => f.readable === "flow" && PICTURE_BOOK_FORMATS.includes(f.format) && !f.layout);
  const found = await Promise.all(files.map(async (f) => {
    try {
      const outline = await api(`/files/${f.id}/flow`);
      if (!outline.fixed) return false;
      Object.assign(f, { layout: outline.layout, arranged: outline.arranged, fixed: true });
      return true;
    } catch { return false; }
  }));
  if (!found.some(Boolean) || !slot.isConnected) return;
  slot.innerHTML = layoutHTML(b);
  wirePages(slot, b, queue);
}
