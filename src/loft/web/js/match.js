// Picking a match in Look up details: what it puts in the form, and the credit a comic database's
// details carry. Kept apart from edit.js so it loads without a browser.
import { esc } from "./api.js";
import { seriesFromTitle } from "./titles.js";

const COMIC_SOURCES = { "Comic Vine": "https://comicvine.gamespot.com/", Metron: "https://metron.cloud/" };
const list = (v) => (v || []).join(", ");
const has = (v) => (Array.isArray(v) ? v.length > 0 : v != null && String(v).trim() !== "");

/** The form's values after picking match `c`: every field the match has replaces what's there; the
 *  title only fills an empty one. A comic database's match brings its credit; any other clears it. */
export function applyMatch(values, c) {
  const v = { ...values };
  if (!String(v.title || "").trim() && has(c.title)) v.title = c.title;
  if (has(c.authors)) v.authors = list(c.authors);
  if (has(c.tags)) v.tags = list(c.tags);
  for (const k of ["publisher", "published", "language", "description"]) if (has(c[k])) v[k] = c[k];
  // The match's series (comic databases and Hardcover know them), else one read from the titles
  // ("#04 Assassin's Creed - Revelations"), and only when the form has none.
  if (has(c.series)) {
    v.series = c.series;
    v.series_index = c.series_index == null ? "" : String(c.series_index).replace(/\.0$/, "");
  } else if (!String(v.series || "").trim()) {
    const s = seriesFromTitle(v.title || "") || seriesFromTitle(c.title || "");
    if (s) { v.series = s.series; v.series_index = String(s.index); }
  }
  const site = COMIC_SOURCES[c.source];
  const credited = site && typeof c.link === "string" && c.link.startsWith(site);
  v.details_source = credited ? c.source : "";
  v.details_link = credited ? c.link : "";
  return v;
}

/** "Details from Comic Vine", linking to the issue, on the book page. */
export function creditHTML(book) {
  const site = COMIC_SOURCES[book.details_source];
  if (!site || typeof book.details_link !== "string" || !book.details_link.startsWith(site)) return "";
  return `<p class="details-credit"><a href="${esc(book.details_link)}" target="_blank" rel="noreferrer noopener">Details from ${esc(book.details_source)}</a></p>`;
}

// What the form says about a comic (series, number, year and month, publisher), for Look up details:
// the admin may just have typed the series and number that tell one issue from another.
export function comicHints(d) {
  const h = {};
  if (d.series) h.series = d.series;
  if (d.series_index !== null && d.series_index !== undefined && d.series_index !== "") h.number = String(d.series_index);
  const date = /^(\d{4})(?:-(\d{2}))?/.exec(d.published || "");
  if (date) {
    h.year = date[1];
    if (date[2]) h.month = String(Number(date[2]));
  }
  if (d.publisher) h.publisher = d.publisher;
  return h;
}
