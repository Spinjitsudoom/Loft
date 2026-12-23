// The cover wall: a lamplit book at the top, then shelves of covers.
import { api, authorLine, esc, icon, seriesLine } from "./api.js";
import { homeRowsHTML, pickCardHTML, shelfHTML, shelfItem } from "./homerows.js";
import { coverHTML } from "./cover.js";
import { state } from "./main.js";
import { lengthText } from "./audio.js";
import { play } from "./player.js";

export const canRead = (book) => (book.files || []).some((f) => f.readable);

export { shelfItem, shelfHTML };

export function wireShelves(root) {
  for (const frame of root.querySelectorAll(".shelf-frame")) {
    const row = frame.querySelector(".shelf-row");
    const update = () => {
      frame.classList.toggle("at-start", row.scrollLeft < 8);
      frame.classList.toggle("at-end", row.scrollLeft + row.clientWidth > row.scrollWidth - 8);
    };
    frame.querySelector(".prev").addEventListener("click", () => row.scrollBy({ left: -row.clientWidth * 0.85, behavior: "smooth" }));
    frame.querySelector(".next").addEventListener("click", () => row.scrollBy({ left: row.clientWidth * 0.85, behavior: "smooth" }));
    row.addEventListener("scroll", update, { passive: true });
    update();
  }
}

function heroHTML(home, detail) {
  const book = home.hero;
  const p = home.hero_progress;
  const description = (detail && detail.description) || "";
  const readable = detail ? canRead(detail) : false;
  const audio = detail && detail.audio;
  const label = home.hero_kind !== "continue" ? "Newly shelved" : audio ? "Continue listening" : "Continue reading";
  return `<section class="hero" style="--glow: ${esc(book.color || "#3a2a1e")}">
    <a class="hero-cover" href="#/book/${book.id}" aria-label="${esc(book.title)}">${coverHTML(book, 480, "book-thick")}</a>
    <div class="hero-text">
      <p class="hero-label">${label}</p>
      <h1 class="hero-title">${esc(book.title)}</h1>
      <p class="hero-author">${esc(authorLine(book.authors))}</p>
      ${book.series ? `<p class="hero-series">${esc(seriesLine(book))}</p>` : ""}
      ${p ? `<div class="hero-progress"><span class="bar"><i style="width:${(p.position * 100).toFixed(1)}%"></i></span>
        <span>${audio ? `Chapter ${p.page + 1} of ${p.pages}, ${esc(lengthText(audio.seconds * (1 - p.position)))} left` : `Page ${p.page + 1} of ${p.pages}`}</span></div>`
        : description ? `<p class="hero-blurb">${esc(description.split("\n\n")[0])}</p>` : ""}
      <div class="hero-actions">
        ${readable ? `<a class="btn btn-primary" href="#/read/${book.id}${p ? "" : "?page=0"}">${p ? "Continue" : "Read"}</a>` : ""}
        ${audio ? `<button class="btn btn-primary" type="button" data-hero-listen>${icon("play")}${p ? "Resume" : "Listen"}</button>` : ""}
        <a class="btn ${readable || audio ? "" : "btn-primary"}" href="#/book/${book.id}">${audio ? "About this audiobook" : "About this book"}</a>
      </div>
    </div>
  </section>`;
}

export async function renderHome(main) {
  const home = await api("/home");
  if (!home.hero) {
    main.innerHTML = state.me.admin
      ? `<div class="empty"><h1>The shelves are empty</h1>
        <p>Add books here, or point Loft at the folders that hold them in Library settings.</p>
        <div class="hero-actions"><a class="btn btn-primary" href="#/add">Add books</a><a class="btn" href="#/admin">Library settings</a></div></div>`
      : `<div class="empty"><h1>The shelves are empty</h1><p>Nothing’s been added yet. Check back soon.</p></div>`;
    return;
  }
  const detail = await api(`/books/${home.hero.id}`).catch(() => null);
  const { deviceBooks } = await import("./downloads.js");
  const onDevice = (await deviceBooks()).filter((b) => !b.downloading);
  const rows = [...home.rows];
  if (onDevice.length) rows.splice(rows[0] && rows[0].kind === "continue" ? 1 : 0, 0, { kind: "device", title: "On this device", books: onDevice });
  main.innerHTML = heroHTML(home, detail) + homeRowsHTML(rows)
    + `<p class="home-more"><a class="btn" href="#/stacks">${icon("shelf")}Browse the whole library</a></p>`;
  wireShelves(main);
  main.querySelector("[data-hero-listen]")?.addEventListener("click", () => play(home.hero.id).catch(() => {}));
  wirePick(main, rows.find((r) => r.kind === "pick"));
}

/** Another pick shows the next candidate, round and round; Play starts an audiobook pick. */
function wirePick(main, row) {
  const card = main.querySelector("[data-pick-card]");
  if (!card || !row) return;
  let at = 0;
  card.addEventListener("click", (e) => {
    if (e.target.closest("[data-pick-next]")) {
      at = (at + 1) % row.picks.length;
      card.innerHTML = pickCardHTML(row.picks[at]);
      card.querySelector("[data-pick-next]")?.focus();
    }
    const listen = e.target.closest("[data-pick-play]");
    if (listen) play(Number(listen.dataset.pickPlay)).catch(() => {});
  });
}
