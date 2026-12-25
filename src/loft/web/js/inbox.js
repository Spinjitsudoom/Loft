// The Inbox page, for admins: what Loft couldn't file from the inbox folder by itself, to identify,
// set aside or delete. Loft files the rest on its own, after each scan.
import { api, esc, icon } from "./api.js";
import { showLookup } from "./edit.js";
import { fileBody, itemFields, summaryLine } from "./inboxview.js";
import { uploadAreaHTML, wireUpload } from "./inboxupload.js";

const OTHERS = [
  ["same", "Already in the library?", "These look like books you already have, in another file. Add one as another file of that book, or set it aside."],
  ["copy", "Copies", "The very same file as one already in the library. They’re kept in the inbox’s Copies folder until you delete them."],
  ["notbook", "Not books", "Files that aren’t books, such as pictures, scripts or notes."],
  ["cantopen", "Can’t open yet", "Books in a kind Loft can’t read yet (DjVu, LIT, CHM), or damaged files."],
];

const blank = (it) => `<span class="inbox-cover is-blank">${esc((it.fmt || "?").toUpperCase())}</span>`;
const cover = (it, w) => !it.has_cover ? blank(it) : `<img class="inbox-cover" src="/api/inbox/${it.id}/cover?w=${w}" alt="" loading="lazy"
  onerror="this.replaceWith(Object.assign(document.createElement('span'), {className: 'inbox-cover is-blank', textContent: '${esc((it.fmt || "?").toUpperCase())}'}))">`;

function fieldsHTML(kind, v) {
  const input = (name, label, value, extra = "") => `<label class="inbox-field inbox-${name}">${label}
    <input name="${name}" value="${esc(value)}" autocomplete="off" spellcheck="false" ${extra}></label>`;
  return kind === "comic"
    ? input("series", "Series", v.series) + input("number", "Number", v.number, `inputmode="decimal"`) + input("year", "Year", v.year, `inputmode="numeric" maxlength="4"`)
    : input("title", "Title", v.title) + input("authors", "Authors", v.authors, `placeholder="Separate several with commas"`);
}

function needHTML(it, waitingFor) {
  const { kind, values } = itemFields(it);
  const badge = it.state === "lookup" ? `<span class="badge">Waiting for ${esc(waitingFor.join(" and ") || "a lookup")}</span>`
    : it.state === "failed" ? `<span class="badge is-trouble">Couldn’t file it</span>` : "";
  return `<li class="inbox-card" data-id="${it.id}" data-kind="${kind}" data-name="${esc(it.name)}">
    ${cover(it, 160)}
    <div class="inbox-body">
      <p class="inbox-name"><span class="inbox-file">${esc(it.name)}</span>${badge}</p>
      ${it.reason ? `<p class="inbox-reason">${esc(it.reason)}</p>` : ""}
      ${it.cover_text && !(it.reason || "").startsWith("Its cover says") ? `<p class="inbox-reason inbox-cover-text">Its cover says: ${esc(it.cover_text)}</p>` : ""}
      <form class="inbox-fields" novalidate>${fieldsHTML(kind, values)}</form>
      <p class="inbox-picked" hidden></p>
      <div class="lookup" hidden></div>
      <div class="inbox-actions">
        <button class="btn btn-primary" type="button" data-file>File it</button>
        <button class="btn" type="button" data-lookup>Look up details</button>
        <button class="btn btn-quiet" type="button" data-delete>Delete…</button>
      </div>
      <p class="form-error" role="alert" hidden></p>
    </div></li>`;
}

function otherHTML(it, section) {
  const same = it.same_book ? `<a href="#/book/${it.same_book.id}">${esc(it.same_book.title)}</a>` : "";
  const actions = section === "same"
    ? `<button class="btn btn-small" type="button" data-attach>Add as another file of that book</button>
       <button class="btn btn-small" type="button" data-copies>Move to Copies</button>` : "";
  return `<li class="inbox-row" data-id="${it.id}" data-name="${esc(it.name)}">
    ${cover(it, 80)}
    <div class="inbox-body">
      <p class="inbox-name"><span class="inbox-file">${esc(it.name)}</span></p>
      <p class="inbox-reason">${esc(it.reason || "")}${same ? `: ${same}` : ""}</p>
      <div class="inbox-actions">${actions}<button class="btn btn-small btn-quiet" type="button" data-delete>Delete…</button></div>
      <p class="form-error" role="alert" hidden></p>
    </div></li>`;
}

function paceHTML(s) {
  if (!s.counts.lookup) return "";
  return s.waiting_for.includes("Comic Vine")
    ? `<p class="muted inbox-pace">Comic Vine allows about 40 comics an hour; the rest wait their turn.</p>`
    : `<p class="muted inbox-pace">These comics wait for a comic database to answer; Loft asks again after each scan.</p>`;
}

function fail(li, e) {
  const err = li.querySelector(".form-error");
  err.textContent = e.message;
  err.hidden = false;
}

async function remove(li, call, done) {
  li.querySelectorAll("button").forEach((b) => { b.disabled = true; });
  try {
    const result = await call();
    done ? done(result) : li.remove();
  } catch (e) {
    li.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    fail(li, e);
  }
}

function confirmDelete(li) {
  return confirm(`Delete “${li.dataset.name}”?\n\nIt’s removed from the inbox folder on the disk, for good.`);
}

function wireNeed(li) {
  const form = li.querySelector(".inbox-fields");
  const kind = li.dataset.kind;
  const picked = li.querySelector(".inbox-picked");
  const read = () => Object.fromEntries([...form.elements].map((el) => [el.name, el.value]));
  li.querySelector("[data-lookup]").addEventListener("click", () => {
    const v = read();
    const comic = kind === "comic";
    const hints = comic ? Object.fromEntries(Object.entries({ series: v.series, number: v.number, year: v.year }).filter(([, x]) => x.trim())) : {};
    showLookup(li.querySelector(".lookup"), {
      title: comic ? v.series : v.title, author: comic ? "" : v.authors.split(",")[0].trim(), comic, hints, inbox: Number(li.dataset.id),
    }, (c) => {
      li.match = c;
      if (comic) {
        form.elements.series.value = c.series || form.elements.series.value;
        if (c.series_index != null) form.elements.number.value = String(c.series_index).replace(/\.0$/, "");
        const year = c.cover_year || /^\d{4}/.exec(c.published || "")?.[0];
        if (year) form.elements.year.value = String(year);
      } else {
        form.elements.title.value = c.title || form.elements.title.value;
        if ((c.authors || []).length) form.elements.authors.value = c.authors.join(", ");
      }
      li.querySelector(".lookup").hidden = true;
      picked.innerHTML = `Using the details from ${esc(c.source)}: File it keeps them. <button class="link-button" type="button" data-forget>Forget them</button>`;
      picked.hidden = false;
      picked.querySelector("[data-forget]").addEventListener("click", () => { li.match = null; picked.hidden = true; });
    });
  });
  li.querySelector("[data-file]").addEventListener("click", () => {
    li.querySelector(".form-error").hidden = true;
    const body = fileBody(kind, read(), li.match || null);
    remove(li, () => api(`/inbox/${li.dataset.id}/file`, { method: "POST", body }), ({ book_id }) => {
      li.className = "inbox-done";
      li.innerHTML = `${icon("tick")}<span>Filed <a href="#/book/${book_id}">${esc(body.details.title)}</a></span>`;
    });
  });
  li.querySelector("[data-delete]").addEventListener("click", () => {
    if (confirmDelete(li)) remove(li, () => api(`/inbox/${li.dataset.id}`, { method: "DELETE" }));
  });
}

function wireOther(li) {
  li.querySelector("[data-attach]")?.addEventListener("click", () =>
    remove(li, () => api(`/inbox/${li.dataset.id}/attach`, { method: "POST" })));
  li.querySelector("[data-copies]")?.addEventListener("click", () =>
    remove(li, () => api(`/inbox/${li.dataset.id}/copies`, { method: "POST" })));
  li.querySelector("[data-delete]").addEventListener("click", () => {
    if (confirmDelete(li)) remove(li, () => api(`/inbox/${li.dataset.id}`, { method: "DELETE" }));
  });
}

// A list that loads more, 50 at a time.
function wireList(box, section, first, waitingFor) {
  const list = box.querySelector("ol");
  const more = box.querySelector("[data-more]");
  const add = (items) => {
    const html = items.map((it) => (section === "need" ? needHTML(it, waitingFor) : otherHTML(it, section))).join("");
    const start = list.children.length;
    list.insertAdjacentHTML("beforeend", html);
    [...list.children].slice(start).forEach(section === "need" ? wireNeed : wireOther);
  };
  let page = first.page;
  add(first.items);
  more.hidden = page >= first.pages;
  more.addEventListener("click", async () => {
    more.disabled = true;
    const next = await api(`/inbox?state=${section}&page=${page + 1}`);
    page = next.page;
    add(next.items);
    more.disabled = false;
    more.hidden = page >= next.pages;
  });
}

export async function renderInbox(main) {
  const first = await api("/inbox?state=need");
  const s = first.summary;
  if (!s.dir) {
    main.innerHTML = `<section class="page narrow"><div class="empty">
      <h1>No inbox yet</h1>
      <p>Choose an inbox folder in Library settings, under the books folders. Copy a batch of books into it, and Loft files what it can work out and lists the rest here.</p>
      <a class="btn" href="#/admin">Library settings</a></div></section>`;
    return;
  }
  const c = s.counts;
  const need = (c.need || 0) + (c.lookup || 0) + (c.failed || 0);
  main.innerHTML = `<section class="page narrow inbox-page">
    <header class="page-head inbox-head">
      <div><h1>Inbox</h1>
        <p class="muted"><code>${esc(s.dir)}</code>, ${s.seen.toLocaleString("en")} ${s.seen === 1 ? "file" : "files"} seen. <a href="#/admin">Library settings</a></p></div>
      <button class="btn" type="button" data-check>Check the inbox now</button>
    </header>
    ${uploadAreaHTML()}
    ${summaryLine(s) ? `<p class="inbox-summary">${esc(summaryLine(s))}</p>` : ""}
    ${paceHTML(s)}
    ${need ? `<section class="inbox-section" data-list="need"><h2>Need you <span class="muted">(${need.toLocaleString("en")})</span></h2>
      <p class="muted section-hint">Loft wasn’t sure what these are. Fill in what you know, or look them up, then File it. Only the fields you see are kept as you typed them; the rest fill in by themselves.</p>
      <ol class="inbox-cards"></ol><button class="btn" type="button" data-more hidden>Show more</button></section>`
      : `<p class="inbox-clear">${s.seen ? "Nothing needs you. Loft files new files by itself after each scan." : "The inbox is empty. Copy a batch of books into the folder, and Loft starts on them after its next scan."}</p>`}
    ${OTHERS.filter(([k]) => c[k]).map(([k, title, hint]) => `<details class="inbox-section inbox-other" data-list="${k}">
      <summary><h2>${title} <span class="muted">(${c[k].toLocaleString("en")})</span></h2></summary>
      <p class="muted section-hint">${hint}</p>
      <ol class="inbox-rows"></ol><button class="btn" type="button" data-more hidden>Show more</button></details>`).join("")}
  </section>`;

  const page = main.querySelector(".inbox-page");
  // Something typed into a card is never thrown away by a redraw.
  page.addEventListener("input", (e) => { if (!e.target.closest("[data-upload]")) page.dataset.edited = "1"; });
  wireUpload(main.querySelector("[data-upload]"), {
    // once a batch is sent, show what the inbox made of it (if the page is still open and untouched)
    onDone: () => setTimeout(() => {
      if (document.body.contains(page) && !page.dataset.edited) renderInbox(main);
    }, 4000),
  });
  const needBox = main.querySelector('[data-list="need"]');
  if (needBox) wireList(needBox, "need", first, s.waiting_for);
  main.querySelectorAll(".inbox-other").forEach((d) => d.addEventListener("toggle", async () => {
    if (!d.open || d.dataset.loaded) return;
    d.dataset.loaded = "1";
    wireList(d, d.dataset.list, await api(`/inbox?state=${d.dataset.list}`), s.waiting_for);
  }));

  main.querySelector("[data-check]").addEventListener("click", async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    b.textContent = "Checking…";
    await api("/inbox/check", { method: "POST" }).catch(() => {});
    const before = JSON.stringify(s.counts);
    for (let i = 0; i < 10; i++) {
      await new Promise((r) => setTimeout(r, 3000));
      if (!document.body.contains(b)) return;
      const now = await api("/inbox?state=need").catch(() => null);
      if (now && JSON.stringify(now.summary.counts) !== before) break;
    }
    if (document.body.contains(b)) renderInbox(main);
  });
}

/** The link beside Activity in Library settings. */
export function inboxLinkHTML(summary) {
  if (!summary || !summary.dir) return "";
  const c = summary.counts || {};
  const need = (c.need || 0) + (c.failed || 0) + (c.same || 0);
  return `<a class="check-link ${need ? "" : "quiet"}" href="#/inbox">
      ${icon("download")}<span><strong>Inbox</strong>
      <span class="muted">${need ? `${need.toLocaleString("en")} ${need === 1 ? "file needs" : "files need"} you` : c.lookup ? `${c.lookup.toLocaleString("en")} waiting for a lookup` : "Batches of books, filed by themselves"}</span></span>
      ${icon("right")}</a>`;
}

