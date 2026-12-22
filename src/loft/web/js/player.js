// The audiobook player: a ledge along the bottom of every screen once something has played. It
// lives outside #app, which the router redraws on every screen, so it keeps playing as you move
// around Loft. The audio plays straight from archive.org. Your place is saved on the server every
// 15 seconds while playing, on pause, on changing chapter and when the page is hidden, but only
// when it changed on this device, dated by that change: an old place never overwrites a newer one.
import { api, esc, icon } from "./api.js";
import { coverHTML } from "./cover.js";
import { afterChapter, bookFraction, clock, listeningKey, nextSpeed, placeAfter, placeKeeper } from "./audio.js";

const OLD_KEY = "loft-listening"; // 0.2.2rc1 kept one book for everyone on the device; now one per person
const SAVE_EVERY = 15000;
const BACK = 15;
const FORWARD = 30;
const RESTART_WITHIN = 5;         // "previous chapter" this far into one starts it again instead

let root = null;
let sheet = null;
let audio = null;
let book = null;
let track = 0;
let speed = 1;
let sleep = null;                 // a time (ms) to stop at, or "chapter" for the end of this one
let sleepChoice = "off";          // what was chosen: "15", "30", "60", "chapter" or "off"
let pendingSeek = null;
let dragging = null;              // the slider being dragged: left where the finger is until let go
let lastSave = 0;
let failed = "";
let inFlight = Promise.resolve();  // the last save, so a Resume right after a pause reads it back
let owner = null;                 // who is signed in: their last book is kept under their own key
const keep = placeKeeper();

const tracks = () => book.audio.tracks;
const playing = () => !!audio && !audio.paused && !audio.ended;

export function playerState() {
  return book ? { bookId: book.id, track, seconds: seconds(), playing: playing() } : null;
}

/** After signing in: shows this person's last book played on this device, paused. */
export function startPlayer(userId) {
  setup();
  if (!root || (owner === userId && book)) return;
  owner = userId;
  try { localStorage.removeItem(OLD_KEY); } catch { /* private window */ }
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(listeningKey(userId)) || "null"); } catch { /* none */ }
  if (kept && kept.id) load(kept.id, { play: false }).catch(() => forget());
}

function setup() {
  if (root) return;
  root = document.getElementById("player");
  if (!root) return;
  audio = new Audio();
  audio.preload = "metadata";
  audio.addEventListener("loadedmetadata", () => {
    const t = book && tracks()[track];
    if (t && !t.seconds && Number.isFinite(audio.duration) && audio.duration > 0) {
      t.seconds = audio.duration;   // archive.org gave no length: the file's, sent with the next save
      t.learned = true;
    }
    if (pendingSeek !== null) {
      audio.currentTime = Math.min(pendingSeek, audio.duration || pendingSeek);
      pendingSeek = null;
    }
    audio.playbackRate = speed;
  });
  audio.addEventListener("timeupdate", tick);
  audio.addEventListener("play", () => { failed = ""; keep.change(); draw(); });
  audio.addEventListener("pause", () => { draw(); save(); });
  audio.addEventListener("ended", ended);
  audio.addEventListener("error", () => {
    failed = navigator.onLine === false ? "Listening needs a connection" : "This chapter didn’t load; try again";
    draw();
  });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") save(true); });
  window.addEventListener("pagehide", () => save(true));
  document.addEventListener("click", (e) => {
    if (!e.target.closest(".pop-wrap")) root.querySelectorAll(".pop").forEach((p) => (p.hidden = true));
  });
  setupMediaSession();
}

/** Stop and hide the player (signing out): keeps the place first, while still signed in. */
export async function stopPlayer() {
  if (!root) return;
  if (book && playing()) keep.change();
  const saving = save();
  keep.loaded();                    // so the pause below saves nothing more
  if (playing()) audio.pause();
  book = null;
  owner = null;
  root.hidden = true;
  root.innerHTML = "";
  document.body.classList.remove("has-player");
  await saving;
}

function forget() {
  try { if (owner !== null) localStorage.removeItem(listeningKey(owner)); } catch { /* private window */ }
}

/** Play this audiobook, from a chapter and time if given, else from your place in it. */
export async function play(bookId, at = {}) {
  setup();
  // A book sitting paused here may be behind another device: start from the server's place.
  if (!book || book.id !== bookId || (!playing() && !keep.dirty)) {
    await inFlight;
    await load(bookId, { play: false });
  }
  if (at.track !== undefined) { setTrack(at.track, at.seconds || 0); keep.change(); }
  audio.play().catch(() => { failed = "Press play to start"; draw(); });
}

export function pause() {
  if (audio) audio.pause();
}

async function load(bookId, { play: start }) {
  const b = await api(`/books/${bookId}`);
  if (!b.audio || !b.audio.tracks.length) throw new Error("That isn’t an audiobook");
  if (book && playing()) {          // keep the place in the book being left, then stop it quietly
    keep.change();
    save();
    keep.loaded();
    audio.pause();
  }
  book = b;
  const place = b.audio.place;
  speed = (place && place.speed) || 1;
  if (place && !place.finished) setTrack(place.track, place.seconds);
  else setTrack(0, 0);
  keep.loaded();                    // the server's place: nothing here to save until it changes
  try { if (owner !== null) localStorage.setItem(listeningKey(owner), JSON.stringify({ id: b.id })); } catch { /* private window */ }
  render();
  if (start) audio.play().catch(() => {});
}

function setTrack(n, seconds = 0) {
  const t = tracks()[Math.max(0, Math.min(n, tracks().length - 1))];
  track = t.number;
  pendingSeek = seconds;
  if (audio.src !== t.url) audio.src = t.url;
  else { audio.currentTime = seconds; pendingSeek = null; }
  audio.playbackRate = speed;
  updateMediaMetadata();
  window.dispatchEvent(new CustomEvent("loft:listening", { detail: { bookId: book.id, track } }));
  draw();
}

function seconds() {
  return pendingSeek !== null ? pendingSeek : audio.currentTime || 0;
}

function jump(delta) {
  const at = placeAfter(tracks(), track, seconds(), delta);
  const wasPlaying = playing();
  keep.change();
  if (at.track !== track) {
    setTrack(at.track, at.seconds);
    if (wasPlaying) audio.play().catch(() => {});
    save();
  } else {
    if (pendingSeek !== null) pendingSeek = at.seconds; else audio.currentTime = at.seconds;
    draw();
  }
}

function toChapter(n, autoplay = true) {
  if (n < 0 || n >= tracks().length) return;
  setTrack(n, 0);
  keep.change();
  if (autoplay) audio.play().catch(() => {});
  save();
}

function previous() {
  if (seconds() > RESTART_WITHIN || track === 0) { jump(-seconds()); return; }
  toChapter(track - 1, playing());
}

function next() {
  if (track < tracks().length - 1) toChapter(track + 1, playing());
}

function ended() {
  const stopHere = sleep === "chapter";
  if (stopHere) { sleep = null; sleepChoice = "off"; }
  const after = afterChapter(track, tracks().length, stopHere);
  keep.change();
  if (!after.end) {                 // on to the next chapter; waiting at its start if the timer stopped here
    setTrack(after.track, 0);
    if (after.play) audio.play().catch(() => {});
  }
  save();
  draw();
}

function tick() {
  if (sleep && sleep !== "chapter" && Date.now() >= sleep) { sleep = null; audio.pause(); }
  if (playing()) keep.change();
  if (playing() && Date.now() - lastSave >= SAVE_EVERY) save();
  draw();
}

/** Keep your place on the server, if it changed here (with keepalive when the page is going away). */
function save(leaving = false) {
  if (!book) return Promise.resolve();
  const when = keep.take();
  if (when === null) return Promise.resolve();
  lastSave = Date.now();
  const t = tracks()[track];
  const length = t.seconds;         // 0: not known yet
  const place = audio.ended && length ? length : length ? Math.min(seconds(), length) : seconds();
  const body = JSON.stringify({ track, seconds: place, speed, at: when, length: t.learned ? length : undefined });
  const bookId = book.id;
  inFlight = fetch(`/api/books/${bookId}/listening`, {
    method: "PUT", credentials: "same-origin", keepalive: leaving,
    headers: { "Content-Type": "application/json" }, body,
  }).then((r) => {
    if (r.ok) window.dispatchEvent(new CustomEvent("loft:listened", { detail: { bookId } }));
  }).catch(() => { /* saved next time */ });
  return inFlight;
}

// ---------- drawing ----------

function sleepText() {
  if (!sleep) return "";
  if (sleep === "chapter") return "ch";
  return `${Math.max(1, Math.ceil((sleep - Date.now()) / 60000))}m`;
}

function chaptersHTML() {
  return `<ol class="ch-list">${tracks().map((t) => `<li class="ch${t.number < track ? " done" : ""}${t.number === track ? " now" : ""}">
    <button type="button" class="ch-btn" data-ch="${t.number}">
      <span class="ch-mark">${t.number === track ? icon("headphones") : t.number < track ? icon("tick") : `<span class="ch-n">${t.number + 1}</span>`}</span>
      <span class="ch-title">${esc(t.title)}</span><span class="ch-time">${clock(t.seconds)}</span></button></li>`).join("")}</ol>`;
}

const buttons = (big = "") => `
  <button class="icon-btn" type="button" title="Previous chapter" aria-label="Previous chapter" data-prev>${icon("prev")}</button>
  <button class="icon-btn ${big}" type="button" title="Back ${BACK} seconds" aria-label="Back ${BACK} seconds" data-back>${icon("back15")}</button>
  <button class="play-btn ${big}" type="button" title="Play" aria-label="Play" data-play-toggle>${icon("play", "i-play")}${icon("pause", "i-pause")}</button>
  <button class="icon-btn ${big}" type="button" title="Forward ${FORWARD} seconds" aria-label="Forward ${FORWARD} seconds" data-fwd>${icon("fwd30")}</button>
  <button class="icon-btn" type="button" title="Next chapter" aria-label="Next chapter" data-next>${icon("next")}</button>`;

const scrub = () => `<div class="player-scrub"><span class="t" data-t-now>0:00</span>
  <input type="range" min="0" max="1" step="1" value="0" aria-label="Place in the chapter" data-scrub>
  <span class="t" data-t-left>0:00</span></div>`;

function render() {
  const author = book.authors.join(" and ");
  root.innerHTML = `<div class="player" data-player data-playing="false" role="region" aria-label="Now playing">
    <div class="player-book-progress"><i data-book-progress></i></div>
    <div class="player-inner">
      <a class="player-now" href="#/book/${book.id}" data-open-sheet>
        <span class="rec-small">${coverHTML({ ...book, audio: true }, 120, "", false)}</span>
        <span class="player-titles"><span class="player-title">${esc(book.title)}</span>
          <span class="player-chapter" data-chapter-label></span></span>
      </a>
      <div class="player-transport"><div class="player-buttons">${buttons()}</div>${scrub()}</div>
      <div class="player-extras">
        <button class="pill" type="button" title="Speed" aria-label="Speed" data-speed>1×</button>
        <div class="pop-wrap">
          <button class="icon-btn" type="button" title="Sleep timer" aria-label="Sleep timer" data-sleep-toggle>${icon("moon")}<span class="sleep-left" data-sleep-left hidden></span></button>
          <div class="pop sleep-pop" data-sleep-pop hidden>
            <p class="pop-head">Stop playing</p>
            <button type="button" data-sleep="15">In 15 minutes</button>
            <button type="button" data-sleep="30">In 30 minutes</button>
            <button type="button" data-sleep="60">In an hour</button>
            <button type="button" data-sleep="chapter">At the end of this chapter</button>
            <button type="button" data-sleep="off">Off</button>
          </div>
        </div>
        <div class="pop-wrap">
          <button class="icon-btn" type="button" title="Chapters" aria-label="Chapters" data-ch-toggle>${icon("chapters")}</button>
          <div class="pop ch-pop" data-ch-pop hidden><p class="pop-head">${esc(book.title)} <span class="muted">${tracks().length} chapters</span></p><div data-ch-list></div></div>
        </div>
      </div>
      <button class="play-btn phone-only" type="button" title="Play" aria-label="Play" data-play-toggle>${icon("play", "i-play")}${icon("pause", "i-pause")}</button>
    </div>
    <p class="player-error" data-player-error role="status" hidden></p>
  </div>
  <div class="sheet" data-sheet hidden role="dialog" aria-label="Now playing">
    <button class="sheet-close icon-btn" type="button" title="Close" aria-label="Close" data-close-sheet>${icon("down")}</button>
    <div class="rec-sheet">${coverHTML({ ...book, audio: true }, 480, "", false)}</div>
    <p class="sheet-title">${esc(book.title)}</p>
    ${author ? `<p class="sheet-author">${esc(author)}</p>` : ""}
    <p class="sheet-chapter" data-chapter-label></p>
    ${scrub()}
    <div class="sheet-buttons">${buttons("big")}</div>
    <div class="sheet-extras">
      <button class="pill" type="button" data-speed>1×</button>
      <button class="pill" type="button" data-sleep-cycle>${icon("moon")}<span data-sleep-label>Sleep timer</span></button>
      <a class="pill" href="#/book/${book.id}" data-sheet-chapters>${icon("chapters")}Chapters</a>
    </div>
  </div>`;
  sheet = root.querySelector("[data-sheet]");
  root.hidden = false;
  document.body.classList.add("has-player");
  root.onclick = clicked;
  root.querySelectorAll("[data-scrub]").forEach((r) => {
    r.addEventListener("pointerdown", () => { dragging = r; });
    const letGo = () => { if (dragging === r) { dragging = null; draw(); } };
    r.addEventListener("pointerup", letGo);
    r.addEventListener("pointercancel", letGo);
    r.addEventListener("blur", letGo);
    r.addEventListener("input", () => {
      if (pendingSeek !== null) pendingSeek = Number(r.value); else audio.currentTime = Number(r.value);
      keep.change();
      draw();
    });
    r.addEventListener("change", () => { letGo(); save(); });
  });
  draw(true);
}

let drawnTrack = -1;

function draw(full = false) {
  if (!book || !root || root.hidden) return;
  const t = tracks()[track];
  const at = Math.min(seconds(), t.seconds || seconds());
  const length = t.seconds || audio.duration || 0;
  const on = playing();
  root.querySelectorAll("[data-player], [data-sheet]").forEach((el) => (el.dataset.playing = String(on)));
  root.querySelectorAll("[data-play-toggle]").forEach((b) => { b.title = on ? "Pause" : "Play"; b.setAttribute("aria-label", b.title); });
  root.querySelectorAll("[data-chapter-label]").forEach((el) => (el.textContent = `${t.number + 1}. ${t.title}`));
  root.querySelectorAll("[data-scrub]").forEach((r) => {
    r.max = String(Math.max(1, Math.floor(length)));
    if (dragging !== r) r.value = String(Math.floor(at));
    r.style.setProperty("--f", String(length ? Math.min(1, at / length) : 0));
  });
  root.querySelectorAll("[data-t-now]").forEach((el) => (el.textContent = clock(at)));
  root.querySelectorAll("[data-t-left]").forEach((el) => (el.textContent = `−${clock((length - at) / speed)}`));
  root.querySelectorAll("[data-speed]").forEach((b) => (b.textContent = `${speed}×`));
  const whole = bookFraction(tracks(), track, at);
  const bar = root.querySelector("[data-book-progress]");
  bar.style.width = `${(whole * 100).toFixed(2)}%`;
  bar.parentElement.title = `Whole book: ${Math.round(whole * 100)}% listened`;
  const left = sleepText();
  const badge = root.querySelector("[data-sleep-left]");
  badge.hidden = !left;
  badge.textContent = left;
  const label = root.querySelector("[data-sleep-label]");
  label.textContent = !sleep ? "Sleep timer" : sleep === "chapter" ? "End of chapter" : `${left.replace("m", " min")}`;
  if (!sleep) sleepChoice = "off";
  root.querySelectorAll("[data-sleep]").forEach((b) => b.classList.toggle("is-on", b.dataset.sleep !== "off" && b.dataset.sleep === sleepChoice));
  const error = root.querySelector("[data-player-error]");
  error.hidden = !failed;
  error.textContent = failed;
  if (full || drawnTrack !== track) {
    drawnTrack = track;
    root.querySelector("[data-ch-list]").innerHTML = chaptersHTML();
  }
  if ("mediaSession" in navigator) {
    navigator.mediaSession.playbackState = on ? "playing" : "paused";
    try {
      if (length) navigator.mediaSession.setPositionState({ duration: length, position: Math.min(at, length), playbackRate: speed });
    } catch { /* not supported */ }
  }
}

function clicked(e) {
  const t = e.target.closest("button, a");
  if (!t) return;
  if (t.matches("[data-play-toggle]")) { if (playing()) audio.pause(); else audio.play().catch(() => {}); }
  else if (t.matches("[data-back]")) jump(-BACK);
  else if (t.matches("[data-fwd]")) jump(FORWARD);
  else if (t.matches("[data-prev]")) previous();
  else if (t.matches("[data-next]")) next();
  else if (t.matches("[data-speed]")) {
    speed = nextSpeed(speed);
    audio.playbackRate = speed;
    keep.change();
    draw();
    save();
  } else if (t.matches("[data-sleep-toggle]")) {
    root.querySelector("[data-ch-pop]").hidden = true;
    const pop = root.querySelector("[data-sleep-pop]");
    pop.hidden = !pop.hidden;
  } else if (t.matches("[data-ch-toggle]")) {
    root.querySelector("[data-sleep-pop]").hidden = true;
    const pop = root.querySelector("[data-ch-pop]");
    pop.hidden = !pop.hidden;
    if (!pop.hidden) pop.querySelector(".ch.now")?.scrollIntoView({ block: "center" });
  } else if (t.matches("[data-sleep]")) {
    setSleep(t.dataset.sleep);
    root.querySelector("[data-sleep-pop]").hidden = true;
  } else if (t.matches("[data-sleep-cycle]")) {
    const order = ["off", "15", "30", "60", "chapter"];
    setSleep(order[(order.indexOf(sleepChoice) + 1) % order.length]);
  } else if (t.matches(".ch-btn")) {
    toChapter(Number(t.dataset.ch));
    root.querySelector("[data-ch-pop]").hidden = true;
  } else if (t.matches("[data-open-sheet]") && matchMedia("(max-width: 760px)").matches) {
    e.preventDefault();
    sheet.hidden = false;
  } else if (t.matches("[data-close-sheet]")) sheet.hidden = true;
  else if (t.matches("[data-sheet-chapters]")) {
    sheet.hidden = true;
    setTimeout(() => document.getElementById("chapters-head")?.scrollIntoView({ behavior: "smooth" }), 150);
  }
}

function setSleep(value) {
  sleepChoice = value;
  sleep = value === "off" ? null : value === "chapter" ? "chapter" : Date.now() + Number(value) * 60000;
  draw();
}

// ---------- lock screen and headset controls ----------

function setupMediaSession() {
  if (!("mediaSession" in navigator)) return;
  const on = (action, fn) => { try { navigator.mediaSession.setActionHandler(action, fn); } catch { /* not supported */ } };
  on("play", () => audio.play().catch(() => {}));
  on("pause", () => audio.pause());
  on("seekbackward", (d) => jump(-((d && d.seekOffset) || BACK)));
  on("seekforward", (d) => jump((d && d.seekOffset) || FORWARD));
  on("previoustrack", previous);
  on("nexttrack", next);
  on("seekto", (d) => {
    if (!d || !Number.isFinite(d.seekTime)) return;
    if (pendingSeek !== null) pendingSeek = d.seekTime; else audio.currentTime = d.seekTime;
    keep.change();
    draw();
  });
}

function updateMediaMetadata() {
  if (!("mediaSession" in navigator) || !book || typeof MediaMetadata === "undefined") return;
  const t = tracks()[track];
  navigator.mediaSession.metadata = new MediaMetadata({
    title: `${t.number + 1}. ${t.title}`, artist: book.authors.join(", "), album: book.title,
    artwork: book.has_cover ? [240, 480].map((w) => ({ src: `/api/books/${book.id}/cover?w=${w}&v=${book.cover_v || 0}`, sizes: `${w}x${w}`, type: "image/jpeg" })) : [],
  });
}
