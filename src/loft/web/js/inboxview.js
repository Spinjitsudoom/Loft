// The Inbox page's pure parts: the summary line, the fields a file gets, and what "File it" sends.
// Kept apart from inbox.js so they load without a browser.
import { applyMatch } from "./match.js";

export const COMIC_FORMATS = new Set(["cbz", "cbr", "cb7"]);
const number = new Intl.NumberFormat("en");
const HASH = /^[0-9a-f]{32,}$/i;

/** "Filed 2,904 · Waiting for Comic Vine 412 · Need you 287 · …", empty counts left out. */
export function summaryLine(summary) {
  const c = summary.counts || {};
  const waiting = (summary.waiting_for || []).length ? summary.waiting_for.join(" and ") : "a lookup";
  return [["Filed", c.filed], [`Waiting for ${waiting}`, c.lookup], ["Need you", (c.need || 0) + (c.failed || 0)],
    ["Already in the library?", c.same], ["Copies", c.copy], ["Not books", c.notbook], ["Can’t open yet", c.cantopen]]
    .filter(([, n]) => n > 0).map(([label, n]) => `${label} ${number.format(n)}`).join(" · ");
}

/** The fields an inbox file shows, filled with Loft's best guess: title and authors for a book;
 *  series, number and year for a comic. */
export function itemFields(item) {
  const guess = item.guess || {};
  const hints = item.hints || {};
  if (COMIC_FORMATS.has(item.fmt)) {
    return { kind: "comic", values: { series: hints.series || "", number: hints.number ? String(hints.number) : "",
      year: hints.year ? String(hints.year) : "" } };
  }
  const title = String(guess.title || "").trim();
  return { kind: "book", values: { title: HASH.test(title) ? "" : title, authors: (guess.authors || []).join(", ") } };
}

const words = (v) => String(v || "").split(",").map((s) => s.trim()).filter(Boolean);

/** What "File it" sends: the details (the shown fields, plus a picked match's other details) and the
 *  fields to lock, which are only those the owner saw. */
export function fileBody(kind, fields, match) {
  const f = Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, String(v ?? "").trim()]));
  let form;
  if (kind === "comic") {
    form = { title: f.number ? `${f.series} #${f.number}` : f.series, series: f.series, series_index: f.number, published: f.year };
  } else {
    form = { title: f.title, authors: f.authors };
  }
  if (match) {
    const shown = { ...form };
    form = applyMatch(form, match);
    Object.assign(form, kind === "comic" ? { title: shown.title, series: shown.series, series_index: shown.series_index } : shown);
    if (kind === "comic") {
      const theirs = String(match.published || "");
      form.published = shown.published && !theirs.startsWith(shown.published) ? shown.published : theirs || shown.published;
    }
  }
  const details = {};
  for (const [k, v] of Object.entries(form)) {
    if (k === "authors" || k === "tags") { if (words(v).length) details[k] = words(v); }
    else if (k === "series_index") { if (String(v ?? "").trim() !== "") details[k] = Number(v); }
    else if (v != null && String(v).trim() !== "") details[k] = String(v).trim();
  }
  const locked = kind === "comic"
    ? ["title", "series", ...(f.number ? ["series_index"] : []), ...(f.year ? ["published"] : [])]
    : ["title", "authors"];
  return { details, locked };
}

// ---------- uploading into the inbox ----------

/** A file's path inside the batch: a chosen folder's path, a dropped folder's path, or its name. */
export function relPath(file) {
  return String(file.relPath || file.webkitRelativePath || file.name).replace(/\\/g, "/");
}

/** True when any part of the path is hidden (starts with "."): the inbox ignores those anyway. */
export function skipHidden(path) {
  return path.split("/").some((part) => part.startsWith("."));
}

/** "312 of 1,000 sent, 4.2 of 20 GB" */
export function progressLine(sent, total, bytesSent, bytesTotal) {
  const [unit, size] = bytesTotal >= 1e9 ? ["GB", 1e9] : ["MB", 1e6];
  const n = (b) => (Math.round((b / size) * 10) / 10).toLocaleString("en");
  return `${sent.toLocaleString("en")} of ${total.toLocaleString("en")} sent, ${n(bytesSent)} of ${n(bytesTotal)} ${unit}`;
}

/** Every file under dropped files and folders, with its path inside the drop, and the paths of
 * anything that couldn't be read (a vanished file, a folder Loft isn't allowed into). */
export async function fromEntries(entries) {
  const files = [];
  const unreadable = [];
  const walk = async (entry, prefix) => {
    const path = prefix + entry.name;
    try {
      if (entry.isFile) {
        const f = await new Promise((ok, bad) => entry.file(ok, bad));
        f.relPath = path;
        files.push(f);
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        for (;;) {   // readEntries gives a folder's entries in batches (100 in Chrome) until it gives none
          const batch = await new Promise((ok, bad) => reader.readEntries(ok, bad));
          if (!batch.length) break;
          for (const child of batch) await walk(child, `${path}/`);
        }
      }
    } catch {
      unreadable.push(path);
    }
  };
  for (const entry of entries) await walk(entry, "");
  return { files, unreadable };
}

const MOST = 2 * 1024 ** 3;   // the server's limit per file

/** Why a file won't be sent at all, or "". */
export function precheck(file) {
  if (file.size === 0) return "That file is empty";
  if (file.size > MOST) return "That file is too big (the most is 2 GB)";
  return "";
}

const EVERY_FILE = new Set([
  "Choose an inbox folder in Library settings first.",
  "The inbox folder isn’t there.",
  "The inbox’s drive is full.",
]);

/** Whether an error would hit every later file too, so the batch should stop. */
export function stopsAll(status, detail) {
  return status === 401 || status === 403 || EVERY_FILE.has(detail);
}
