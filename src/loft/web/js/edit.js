// A book's details as fields: used in place on the book page (admin) and on each card when adding books.
// Also the online lookup picker both of them use (Google Books with a key, Open Library, AniList for comics).
import { api, authorLine, esc } from "./api.js";
import { applyMatch } from "./match.js";

// "it" → "Italian", in the reader's own language.
function languageName(code) {
  if (!code) return "";
  try { return new Intl.DisplayNames([navigator.language || "en"], { type: "language" }).of(code) || code; } catch { return code; }
}

export const FIELD_LABELS = {
  title: "Title", authors: "Author", series: "Series", series_index: "Number", description: "Description",
  publisher: "Publisher", published: "Published", language: "Language", tags: "Tags",
};

const list = (v) => (v || []).join(", ");
const split = (v) => v.split(",").map((s) => s.trim()).filter(Boolean);

function field(name, value, { label = FIELD_LABELS[name], hint = "", cls = "", input = "", required = false } = {}) {
  return `<label class="field field-${name} ${cls}">
    <span class="field-label">${label}${required ? ` <span class="needed">needed</span>` : ""}</span>
    ${input || `<input name="${name}" value="${esc(value ?? "")}" autocomplete="off" spellcheck="${name === "description"}">`}
    ${hint ? `<span class="field-hint">${hint}</span>` : ""}
    <span class="field-error" role="alert" hidden></span>
  </label>`;
}

// The fields for a book's details. `required` marks title and author as needed (adding books).
export function detailFields(d, { required = false } = {}) {
  const index = d.series_index == null ? "" : String(d.series_index).replace(/\.0$/, "");
  return `
    ${field("title", d.title, { cls: "field-big", required })}
    ${field("authors", list(d.authors), { label: "Author", hint: "Separate several with commas", required })}
    <div class="field-row">
      ${field("series", d.series, { cls: "grow" })}
      ${field("series_index", index, { cls: "narrow", input: `<input name="series_index" value="${esc(index)}" inputmode="decimal" autocomplete="off">` })}
    </div>
    ${field("description", d.description, { input: `<textarea name="description" rows="7">${esc(d.description || "")}</textarea>` })}
    <div class="field-row field-row-3">
      ${field("publisher", d.publisher)}
      ${field("published", d.published, { hint: "A year, or a full date" })}
      ${field("language", d.language)}
    </div>
    ${field("tags", list(d.tags), { hint: "Separate with commas" })}
    <input type="hidden" name="details_source" value="${esc(d.details_source || "")}">
    <input type="hidden" name="details_link" value="${esc(d.details_link || "")}">`;
}

export function readDetails(form) {
  const v = (n) => form.elements[n].value.trim();
  const index = v("series_index").replace(",", ".");
  return {
    title: v("title"), authors: split(v("authors")), series: v("series"),
    series_index: index === "" ? null : (Number.isFinite(Number(index)) ? Number(index) : index),
    description: form.elements.description.value, publisher: v("publisher"), published: v("published"),
    language: v("language"), tags: split(v("tags")),
    ...(form.elements.details_source ? { details_source: v("details_source"), details_link: v("details_link") } : {}),
  };
}

export function clearErrors(form) {
  form.querySelectorAll(".field-error").forEach((e) => { e.hidden = true; e.textContent = ""; });
  form.querySelectorAll(".field.has-error").forEach((e) => e.classList.remove("has-error"));
}

// Put the server's message under the field it names ("published must be …"); else return it for the caller.
export function showError(form, message) {
  const m = /^(\w+)\b[: ]?/.exec(message);
  let name = m && FIELD_LABELS[m[1]] ? m[1] : null;
  if (!name && /title and at least one author/.test(message)) {
    name = form.elements.title.value.trim() ? "authors" : "title";
  }
  const box = name && form.querySelector(`.field-${name}`);
  if (!box) return message;
  box.classList.add("has-error");
  const err = box.querySelector(".field-error");
  err.textContent = message.replace(/^(\w+)/, (k) => FIELD_LABELS[k] || k);  // "published must…" → "Published must…"
  err.hidden = false;
  box.querySelector("input, textarea").focus();
  return null;
}

// Matches for a title/author/ISBN, shown in `box`. onPick(candidate) when one is chosen.
// `comic` (a book shown page by page) asks AniList as well as Open Library.
export async function showLookup(box, { title = "", author = "", isbn = "", comic = false, book = 0, inbox = 0, hints = {} }, onPick, { covers = false } = {}) {
  box.hidden = false;
  box.innerHTML = `<p class="lookup-note">Looking it up…</p>`;
  // Editions in your language (and with a description) come first.
  const q = new URLSearchParams({ title, author, isbn, comic, lang: navigator.language || "", ...(book ? { book } : {}), ...(inbox ? { inbox } : {}), ...(comic ? hints : {}) });
  let found, unanswered, asked;
  try {
    ({ matches: found, unanswered = [], asked = [] } = await api(`/lookup?${q}`));
  } catch (e) {
    box.innerHTML = `<p class="lookup-note">${esc(e.message)}</p>`;
    return;
  }
  if (covers) found = found.filter((c) => c.cover_url);
  // A comic database that didn't answer is said, even when others did.
  // Where a comic database looked, so a miss can be explained ("no run named “UXM”").
  const silent = unanswered.map((u) => `<p class="lookup-note lookup-silent">${esc(u.source)} didn’t answer: ${esc(u.reason)}</p>`).join("")
    + asked.map((a) => `<p class="lookup-note lookup-where">${esc(a.source)} looked in: ${a.where.map(esc).join("; ")}</p>`).join("");
  if (!found.length) {
    box.innerHTML = `${silent}<p class="lookup-note">${covers ? "No cover for this one online. Upload a picture instead."
      : "Nothing online knows this one. Fill the details in by hand."}</p>`;
    return;
  }
  box.innerHTML = silent + (covers
    ? `<p class="lookup-note">Pick a cover</p><ul class="cover-picks">${found.map((c, i) => `<li><button type="button" data-pick="${i}" aria-label="${esc(c.title)}${c.published ? `, ${esc(c.published)}` : ""}, from ${esc(c.source)}">
        <img src="${esc(c.thumb_url || c.cover_url.replace("-L.jpg", "-M.jpg"))}" alt="" loading="lazy" onerror="this.closest('li').remove()"></button></li>`).join("")}</ul>`
    : `<p class="lookup-note">Pick the one that matches. Its details go in the form; Save keeps them.</p><ul class="lookup-list">${found.map((c, i) => `<li><button type="button" data-pick="${i}">
        <span class="lookup-cover">${c.cover_url ? `<img src="${esc(c.thumb_url || c.cover_url.replace("-L.jpg", "-S.jpg"))}" alt="" loading="lazy" onerror="this.remove()">` : ""}</span>
        <span class="lookup-text"><strong>${esc(c.title)}</strong><span>${esc(authorLine(c.authors))}${c.series ? ` · ${esc(c.series)}${c.series_index != null ? ` #${esc(String(c.series_index).replace(/\.0$/, ""))}` : ""}` : ""}${c.published ? ` · ${esc(c.published)}` : ""}${c.language ? ` · ${esc(languageName(c.language))}` : ""}</span><span class="lookup-source">${c.cover_match ? `<span class="lookup-cover-match">Cover matches</span> · ` : ""}From ${c.link && /^https:\/\/(comicvine\.gamespot\.com|metron\.cloud)\//.test(c.link) ? `<a href="${esc(c.link)}" target="_blank" rel="noreferrer noopener" data-source-link>${esc(c.source)}</a>` : esc(c.source)}${c.source !== "Open Library" && !c.description ? " · no description" : ""}</span></span>
      </button></li>`).join("")}</ul>`);
  box.querySelectorAll("[data-source-link]").forEach((a) => a.addEventListener("click", (e) => e.stopPropagation()));
  box.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", () => onPick(found[Number(b.dataset.pick)])));
}

// Put a picked match in the form: every field it has replaces what's there (see match.js); its
// description comes with it, or is fetched (Open Library).
export async function fillForm(form, c) {
  const names = ["title", "authors", "series", "series_index", "publisher", "published", "language", "tags",
    "description", "details_source", "details_link"];
  const values = Object.fromEntries(names.filter((n) => form.elements[n]).map((n) => [n, form.elements[n].value]));
  const next = applyMatch(values, c);
  for (const n of Object.keys(values)) form.elements[n].value = next[n] ?? "";
  if (!c.description && c.key) {
    try {
      const { description } = await api(`/lookup/description?key=${encodeURIComponent(c.key)}`);
      if (description) form.elements.description.value = description;
    } catch { /* a missing blurb isn't worth an error */ }
  }
}
