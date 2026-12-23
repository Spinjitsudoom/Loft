// The Overview at the top of Library settings (admins only): the library's size, and the last two
// weeks of reading (brass) and listening (teal).
import { esc } from "./api.js";

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "6 hr 25 min", "45 min", "1 hr". */
export function duration(seconds) {
  const minutes = Math.round((seconds || 0) / 60);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (!h) return `${m} min`;
  return m ? `${h} hr ${m} min` : `${h} hr`;
}

function size(bytes) {
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let n = bytes || 0;
  let i = 0;
  while (n >= 1000 && i < units.length - 1) { n /= 1000; i += 1; }
  return i ? `${n < 10 ? n.toFixed(1) : Math.round(n)} ${units[i]}` : `${n} bytes`;
}

/** The last seven days in a sentence or two. */
export function weekSentence(f) {
  if (!f.total.reading && !f.total.listening) return "Reading time is recorded from today.";
  const parts = [];
  if (f.week.reading) parts.push(`${duration(f.week.reading)} of reading`);
  if (f.week.listening) parts.push(`${duration(f.week.listening)} of listening`);
  let text = parts.length
    ? `${parts.join(" and ")} this week, by ${plural(f.week.people, "person", "people")}.`
    : "Nobody has read or listened this week.";
  const now = [];
  if (f.checked_out) now.push(`${plural(f.checked_out, "book")} ${f.checked_out === 1 ? "is" : "are"} checked out`);
  if (f.reading_now) now.push(`${plural(f.reading_now, "person", "people")} ${f.reading_now === 1 ? "is" : "are"} reading right now`);
  if (now.length) text += ` ${now.join(", and ")}.`.replace(/^ ./, (c) => c.toUpperCase());
  return text;
}

function dayName(day) {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}

export function overviewHTML(f) {
  const most = Math.max(0, ...f.days.map((d) => d.reading + d.listening));
  const pct = (s) => (most ? (100 * s) / most : 0).toFixed(1);
  const spent = f.total.reading + f.total.listening;
  const hours = Math.round(spent / 3600);
  const figure = (n, label) => `<div class="ov-figure"><strong>${esc(String(n))}</strong><span>${label}</span></div>`;
  const bars = f.days.map((d, i) => {
    const label = `${dayName(d.day)}: ${duration(d.reading)} reading, ${duration(d.listening)} listening`;
    return `<li class="ov-day${i === f.days.length - 1 ? " today" : ""}" data-day="${esc(d.day)}" title="${esc(label)}" aria-label="${esc(label)}">
      <span class="ov-listen" style="height:${pct(d.listening)}%"></span><span class="ov-read" style="height:${pct(d.reading)}%"></span></li>`;
  }).join("");
  return `<section class="overview" aria-labelledby="ov-head">
    <h2 id="ov-head">Overview</h2>
    <div class="ov-figures">
      ${figure(f.books, f.books === 1 ? "book" : "books")}${figure(f.authors, f.authors === 1 ? "author" : "authors")}
      ${figure(f.series, "series")}${figure(f.people, f.people === 1 ? "person" : "people")}
      ${spent >= 3600 ? figure(hours, hours === 1 ? "hour read" : "hours read") : figure(duration(spent), "read")}${figure(size(f.disk_bytes), "on disk")}
    </div>
    <p class="ov-week">${esc(weekSentence(f))}</p>
    <div class="ov-chart">
      <ul class="ov-bars" aria-label="Reading and listening, the last two weeks">${bars}</ul>
      <div class="ov-ends"><span>2 weeks ago</span><span>Today</span></div>
      <p class="ov-key"><span class="ov-swatch read"></span>Reading<span class="ov-swatch listen"></span>Listening</p>
    </div>
  </section>`;
}
