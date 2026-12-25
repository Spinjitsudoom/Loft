// Upload to the inbox: an admin sends files or whole folders into the inbox, one file at a time.
// The queue lives here, not in the page, so it keeps sending while the admin moves around Loft;
// closing the tab stops it (the browser asks first), and the files already sent stay.

import { api, esc } from "./api.js";
import { fromEntries, progressLine, relPath, skipHidden } from "./inboxview.js";

const q = {
  items: [], next: 0,        // what to send, and where we are
  sent: 0, bytesSent: 0, bytesTotal: 0, current: 0,
  failed: [], hidden: 0,
  retried: 0,                // files queued again by "Try again": counted once in the total
  sending: false, stopping: false, done: false,
  view: null, onDone: null,
};

window.addEventListener("beforeunload", (e) => {
  if (!q.sending) return;
  e.preventDefault();
  e.returnValue = "";   // older browsers need this to ask
});

export function uploadAreaHTML() {
  return `<section class="inbox-upload" data-upload>
    <div class="drop inbox-drop" data-drop>
      <span class="drop-title">Upload to the inbox</span>
      <span class="drop-sub">Drop files or folders here, or
        <button class="link-button drop-link" type="button" data-pick-files>choose files</button> or
        <button class="link-button drop-link" type="button" data-pick-folder>choose a folder</button></span>
      <input type="file" multiple hidden data-up-files>
      <input type="file" multiple webkitdirectory hidden data-up-folder>
    </div>
    <div class="inbox-up-status" data-up-status role="status" hidden></div>
  </section>`;
}

/** Wire the upload area. `onDone` runs when a batch has finished sending. */
export function wireUpload(root, { onDone } = {}) {
  if (!root) return;
  q.view = root;
  q.onDone = onDone;
  const files = root.querySelector("[data-up-files]");
  const folder = root.querySelector("[data-up-folder]");
  root.querySelector("[data-pick-files]").addEventListener("click", () => files.click());
  root.querySelector("[data-pick-folder]").addEventListener("click", () => folder.click());
  for (const input of [files, folder]) {
    input.addEventListener("change", () => { add([...input.files]); input.value = ""; });
  }
  const drop = root.querySelector("[data-drop]");
  drop.addEventListener("click", (e) => { if (!e.target.closest("button, input")) files.click(); });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", async (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    // Read the entries now: the browser empties the drop once this handler has awaited.
    const entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
    add(entries.length ? await fromEntries(entries) : [...e.dataTransfer.files]);
  });
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-up]");
    if (!b) return;
    if (b.dataset.up === "stop") { q.stopping = true; render(); }
    if (b.dataset.up === "carry-on") run();
    if (b.dataset.up === "again") {
      const again = q.failed;
      q.failed = [];
      q.items.push(...again.map(({ file, path }) => ({ file, path })));
      q.retried += again.length;
      run();
    }
  });
  render();
}

function add(files) {
  if (!files.length) return;
  if (!q.sending && q.done && !q.failed.length) {   // a new batch after a finished one: start afresh
    Object.assign(q, { items: [], next: 0, sent: 0, bytesSent: 0, bytesTotal: 0, hidden: 0, retried: 0, done: false });
  }
  for (const file of files) {
    const path = relPath(file);
    if (skipHidden(path)) { q.hidden += 1; continue; }
    q.items.push({ file, path });
    q.bytesTotal += file.size;
  }
  if (q.sending) render();
  else run();
}

async function run() {
  if (q.sending) return;
  Object.assign(q, { sending: true, stopping: false, done: false });
  render();
  const before = q.sent;
  while (q.next < q.items.length && !q.stopping) {
    const item = q.items[q.next];
    try {
      await send(item);
      q.sent += 1;
      q.bytesSent += item.file.size;
    } catch (err) {
      q.failed.push({ ...item, error: err.message });
    }
    q.next += 1;
    q.current = 0;
    render();
  }
  q.sending = false;
  q.done = q.next >= q.items.length;
  q.stopping = false;
  render();
  if (q.sent > before) {
    await api("/inbox/check", { method: "POST" }).catch(() => {});
    q.onDone?.();
  }
}

function send({ file, path }) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", `/api/inbox/upload?path=${encodeURIComponent(path)}`);
    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable) return;
      q.current = e.loaded;
      render();
    };
    xhr.onload = () => {
      let json = null;
      try { json = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status === 200) resolve(json);
      else reject(new Error((json && typeof json.detail === "string" && json.detail) || "It didn’t send; try again"));
    };
    xhr.onerror = () => reject(new Error("It didn’t send; check the connection and try again"));
    xhr.send(file);
  });
}

function render() {
  const root = q.view;
  if (!root || !document.body.contains(root)) return;
  const box = root.querySelector("[data-up-status]");
  const total = q.items.length - q.retried;
  if (!total && !q.hidden) { box.hidden = true; return; }
  box.hidden = false;
  const left = q.items.length - q.next;
  const shown = q.bytesSent + q.current;
  const pct = q.bytesTotal ? Math.min(100, (shown / q.bytesTotal) * 100) : 100;
  const now = q.sending && q.items[q.next];
  box.innerHTML = `
    ${total ? `<p class="inbox-up-line">${esc(progressLine(q.sent, total, shown, q.bytesTotal))}</p>
      <div class="add-bar"><i style="width:${pct.toFixed(1)}%"></i></div>` : ""}
    ${now ? `<p class="muted inbox-up-now">${q.stopping ? "Stopping after" : "Sending"} ${esc(now.path)}</p>` : ""}
    ${!q.sending && left > 0 ? `<p class="muted">Stopped with ${left.toLocaleString("en")} still to send.</p>` : ""}
    ${q.done && q.sent ? `<p class="muted">${q.failed.length ? "The others are sent, and the inbox is sorting them." : "Sent. The inbox is sorting them now."}</p>` : ""}
    ${q.hidden ? `<p class="muted">Left out ${q.hidden.toLocaleString("en")} hidden ${q.hidden === 1 ? "file" : "files"}; the inbox ignores those.</p>` : ""}
    ${q.failed.length ? `<details class="inbox-up-failed" open><summary>${q.failed.length.toLocaleString("en")} didn’t send</summary>
      <ul>${q.failed.slice(0, 50).map((f) => `<li><code>${esc(f.path)}</code> <span class="muted">${esc(f.error)}</span></li>`).join("")}</ul>
      ${q.failed.length > 50 ? `<p class="muted">and ${(q.failed.length - 50).toLocaleString("en")} more</p>` : ""}</details>` : ""}
    <div class="inbox-up-actions">
      ${q.sending && !q.stopping ? `<button class="btn btn-small" type="button" data-up="stop">Stop</button>` : ""}
      ${!q.sending && left > 0 ? `<button class="btn btn-small" type="button" data-up="carry-on">Carry on</button>` : ""}
      ${!q.sending && q.failed.length ? `<button class="btn btn-small" type="button" data-up="again">Try again</button>` : ""}
    </div>`;
}
