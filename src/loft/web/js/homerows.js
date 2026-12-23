// The home page's rows, as markup: shelves of covers, the daily pick beside Recently added, and tiles
// for shelves, series and genres. Kept apart from home.js so it loads without a browser.
import { authorLine, esc, icon, seriesLine } from "./api.js";
import { coverHTML } from "./cover.js";

const BAND_RECENT = 5;   // Recently added beside the pick

function progressBar(p) {
  return p ? `<span class="cover-progress" aria-label="${Math.round(p.position * 100)}% read"><i style="width:${(p.position * 100).toFixed(1)}%"></i></span>` : "";
}

export function shelfItem(book) {
  const href = book.progress && !book.audio ? `#/read/${book.id}` : `#/book/${book.id}`;
  return `<li class="shelf-item">
    <a href="${href}" class="shelf-link">
      ${coverHTML(book, 240)}
      ${progressBar(book.progress)}
      <span class="shelf-title">${esc(book.title)}</span>
      <span class="shelf-author">${esc(authorLine(book.authors))}</span>
    </a>
  </li>`;
}

function listLink(kind, value, title) {
  return `#/all?kind=${kind}&value=${encodeURIComponent(value)}&title=${encodeURIComponent(title)}`;
}

function allLink(row) {
  if (row.kind === "recent") return "#/all?sort=added&title=Recently%20added";
  return listLink(row.kind, row.value, row.title);
}

export function shelfHTML(row) {
  return `<section class="shelf" aria-label="${esc(row.title)}"${row.trail === false ? "" : ` data-trail="${esc(row.title)}"`}>
    <header class="shelf-head">
      <h2>${esc(row.title)}</h2>
      ${row.kind === "continue" || row.kind === "device" ? "" : `<a class="see-all" href="${allLink(row)}">See all</a>`}
    </header>
    <div class="shelf-frame">
      <button class="shelf-arrow prev" type="button" aria-label="Scroll left" tabindex="-1">${icon("left")}</button>
      <ul class="shelf-row">${row.books.map(shelfItem).join("")}</ul>
      <button class="shelf-arrow next" type="button" aria-label="Scroll right" tabindex="-1">${icon("right")}</button>
    </div>
  </section>`;
}

/** The daily pick's card: why it was picked, and a way to start it. */
export function pickCardHTML(book) {
  const why = [book.series ? `${seriesLine(book)}.` : "", book.why].filter(Boolean).join(" ");
  return `<a class="daily-cover" href="#/book/${book.id}" aria-label="${esc(book.title)}">${coverHTML(book, 240)}</a>
    <div class="daily-text">
      <p class="daily-title"><a href="#/book/${book.id}">${esc(book.title)}</a></p>
      <p class="daily-author">${esc(authorLine(book.authors))}</p>
      <p class="daily-why">${esc(why)}</p>
      <div class="daily-actions">
        ${book.audio ? `<button class="btn" type="button" data-pick-play="${book.id}">${icon("play")}Play</button>`
          : `<a class="btn" href="#/read/${book.id}?page=0">Start reading</a>`}
        <button class="btn btn-quiet" type="button" data-pick-next>Another pick</button>
      </div>
    </div>`;
}

function pickHTML(row) {
  return `<section class="daily-pick" aria-labelledby="pick-head">
    <h2 id="pick-head">${esc(row.title)}</h2>
    <div class="daily-card" data-pick-card>${pickCardHTML(row.picks[0])}</div>
  </section>`;
}

function tileHTML(tile) {
  const covers = tile.covers.length
    ? `<span class="tile-covers">${tile.covers.map((c) => `<span class="tile-cover">${coverHTML(c, 240)}</span>`).join("")}</span>` : "";
  return `<li><a class="tile${covers ? "" : " tile-plain"}" href="${listLink(tile.kind, tile.value, tile.title)}">
    ${covers}<span class="tile-name">${esc(tile.title)}</span>
    <span class="tile-count">${tile.count} ${tile.count === 1 ? "book" : "books"}</span></a></li>`;
}

function tilesHTML(row) {
  const all = row.kind === "series" && row.total > row.tiles.length
    ? `<a class="see-all" href="#/stacks?by=series">All ${row.total} series</a>` : "";
  return `<section class="tiles tiles-${row.kind}" aria-label="${esc(row.title)}">
    <header class="shelf-head"><h2>${esc(row.title)}</h2>${all}</header>
    <ul class="${row.kind === "genres" ? "genre-grid" : "tile-row"}">${row.tiles.map(tileHTML).join("")}</ul>
  </section>`;
}

/** Every row in the person's order. The pick and Recently added share a band when they're next to each other. */
export function homeRowsHTML(rows) {
  const out = [];
  for (let i = 0; i < rows.length; i += 1) {
    const row = rows[i];
    const next = rows[i + 1];
    const pair = next && ((row.kind === "pick" && next.kind === "recent") || (row.kind === "recent" && next.kind === "pick"));
    if (pair) {
      const [pick, recent] = row.kind === "pick" ? [row, next] : [next, row];
      out.push(`<div class="daily-band">${pickHTML(pick)}${shelfHTML({ ...recent, books: recent.books.slice(0, BAND_RECENT) })}</div>`);
      i += 1;
    } else if (row.kind === "pick") out.push(`<div class="daily-alone">${pickHTML(row)}</div>`);
    else if (row.tiles) out.push(tilesHTML(row));
    else out.push(shelfHTML(row));
  }
  return out.join("");
}
