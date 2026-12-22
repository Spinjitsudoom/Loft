// The Listen page: LibriVox's free audiobooks, searched through Loft and played from archive.org,
// with your own audiobooks first. A recording becomes a book in Loft the first time anyone opens it.
import { api, authorLine, esc, icon } from "./api.js";
import { coverHTML } from "./cover.js";
import { wireShelves } from "./home.js";
import { lengthText } from "./audio.js";
import { play } from "./player.js";

const LANGUAGES = ["English", "German", "Spanish", "French", "Dutch", "Italian", "Portuguese", "Latin"];

function yourItem(b) {
  const p = b.place;
  const done = b.status === "finished" || (p && p.finished);
  const bar = p && !done ? `<span class="cover-progress" aria-label="${Math.round(100 * b.position)}% listened"><i style="width:${(100 * b.position).toFixed(1)}%"></i></span>` : "";
  const left = done ? "Finished" : p ? `${lengthText(b.seconds * (1 - b.position))} left` : "Not started";
  return `<li class="shelf-item">
    <a href="#/book/${b.id}" class="shelf-link">${coverHTML(b, 240)}${bar}
      <span class="shelf-title">${esc(b.title)}</span><span class="shelf-author">${esc(left)}</span></a></li>`;
}

function resultHTML(r) {
  const meta = [r.seconds ? lengthText(r.seconds) : "", r.language].filter(Boolean).join(", ");
  const cover = r.book_id
    ? coverHTML({ id: r.book_id, title: r.title, authors: r.authors, has_cover: true, audio: true }, 240, "", false)
    : `<div class="rec-wrap"><div class="book rec"><img src="https://archive.org/services/img/${encodeURIComponent(r.item)}" alt="" loading="lazy" decoding="async" onerror="this.remove()"></div></div>`;
  return `<li class="lv-result">
    <button class="lv-cover" type="button" data-open="${esc(r.item)}" aria-label="${esc(r.title)}">${cover}</button>
    <div class="lv-text">
      <button class="lv-title" type="button" data-open="${esc(r.item)}">${esc(r.title)}</button>
      ${r.authors.length ? `<p class="lv-author">${esc(authorLine(r.authors))}</p>` : ""}
      <p class="lv-meta muted">${esc(meta)}${r.book_id ? `<span class="lv-yours">In Loft</span>` : ""}</p>
    </div>
    <div class="lv-actions"><button class="btn btn-small${r.book_id ? "" : " btn-primary"}" type="button" data-play="${esc(r.item)}">${icon("play")}Play</button></div>
  </li>`;
}

export async function renderListen(main, params) {
  const q = (params.get("q") || "").trim();
  const lang = LANGUAGES.includes(params.get("lang")) ? params.get("lang") : "";
  main.innerHTML = `<div class="page listen-page">
    <header class="listen-head">
      <h1>Listen</h1>
      <p class="muted">Free audiobooks of books out of copyright, read aloud by LibriVox volunteers.</p>
      <form class="listen-search" role="search" data-listen-search>
        ${icon("search")}
        <input type="search" name="q" value="${esc(q)}" aria-label="Search LibriVox" placeholder="Search LibriVox by title or author" autocomplete="off">
        <select name="lang" aria-label="Language"><option value="">Any language</option>
          ${LANGUAGES.map((l) => `<option${l === lang ? " selected" : ""}>${l}</option>`).join("")}</select>
      </form>
    </header>
    <div data-yours></div>
    <section class="lv-results" aria-label="Recordings">
      <header class="lv-results-head"><h2 data-results-head>${q ? `Looking for “${esc(q)}”…` : "Loading…"}</h2><span class="muted">Most listened first</span></header>
      <p class="form-error" data-listen-error role="alert" hidden></p>
      <ul class="lv-list" data-results></ul>
      <button class="btn lv-more" type="button" data-more hidden>Show more</button>
    </section>
    <p class="lv-credit muted">Recordings by <a href="https://librivox.org" target="_blank" rel="noopener">LibriVox</a>, played from archive.org.</p>
  </div>`;

  const form = main.querySelector("[data-listen-search]");
  const go = () => {
    const next = new URLSearchParams();
    if (form.q.value.trim()) next.set("q", form.q.value.trim());
    if (form.lang.value) next.set("lang", form.lang.value);
    location.hash = `#/listen${next.toString() ? `?${next}` : ""}`;
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); go(); });
  form.lang.addEventListener("change", go);

  const error = main.querySelector("[data-listen-error]");
  const fail = (e) => { error.textContent = e.message; error.hidden = false; };
  const list = main.querySelector("[data-results]");
  const more = main.querySelector("[data-more]");
  const head = main.querySelector("[data-results-head]");
  let page = 1;

  async function loadPage() {
    more.disabled = true;
    try {
      const found = await api(`/librivox/search?${new URLSearchParams({ q, page, ...(lang ? { lang } : {}) })}`);
      if (page === 1) {
        head.textContent = q
          ? found.total ? `${found.total.toLocaleString()} recording${found.total === 1 ? "" : "s"} for “${q}”` : `No recordings for “${q}”`
          : "Most listened";
      }
      list.insertAdjacentHTML("beforeend", found.results.map(resultHTML).join(""));
      more.hidden = !found.more;
      error.hidden = true;
    } catch (e) {
      if (page === 1) head.textContent = q ? `Recordings for “${q}”` : "Most listened";
      fail(e);
    } finally { more.disabled = false; }
  }
  more.addEventListener("click", () => { page += 1; loadPage(); });

  // Opening or playing a recording keeps it in Loft (once), then goes to it or plays it.
  list.addEventListener("click", async (e) => {
    const button = e.target.closest("[data-open], [data-play]");
    if (!button) return;
    button.disabled = true;
    try {
      const { book_id: id } = await api(`/librivox/${encodeURIComponent(button.dataset.open || button.dataset.play)}`, { method: "POST" });
      if (button.dataset.play) { await play(id); loadYours(); } else location.hash = `#/book/${id}`;
    } catch (err) { fail(err); } finally { button.disabled = false; }
  });

  const yours = main.querySelector("[data-yours]");
  async function loadYours() {
    try {
      const mine = await api("/listening");
      yours.innerHTML = mine.length ? `<section class="shelf listen-yours" aria-label="Your audiobooks">
        <header class="shelf-head"><h2>Your audiobooks</h2></header>
        <div class="shelf-frame">
          <button class="shelf-arrow prev" type="button" aria-label="Scroll left" tabindex="-1">${icon("left")}</button>
          <ul class="shelf-row">${mine.map(yourItem).join("")}</ul>
          <button class="shelf-arrow next" type="button" aria-label="Scroll right" tabindex="-1">${icon("right")}</button>
        </div></section>` : "";
      wireShelves(yours);
    } catch { /* the row is left out */ }
  }
  await Promise.all([loadYours(), loadPage()]);
}
