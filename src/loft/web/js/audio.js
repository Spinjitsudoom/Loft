// Small helpers for audiobooks (the Listen page and the player): times, lengths, places.

export const SPEEDS = [1, 1.25, 1.5, 1.75, 2, 0.75];
export const SLEEP = [15, 30, 60, "chapter"];

/** "1:15" or "1:02:05", as a player shows the time. */
export function clock(seconds) {
  const s = Number.isFinite(seconds) ? Math.max(0, Math.round(seconds)) : 0;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

/** "9 h 08" or "52 min": how long something lasts. */
export function lengthText(seconds) {
  const s = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
  let h = Math.floor(s / 3600);
  let m = Math.round((s - h * 3600) / 60);
  if (m === 60) { h += 1; m = 0; }
  if (!h) return `${Math.max(1, m)} min`;
  return `${h} h ${String(m).padStart(2, "0")}`;
}

/** How far through the whole book (0–1), from a chapter and the seconds into it. */
export function bookFraction(tracks, track, seconds) {
  const total = tracks.reduce((sum, t) => sum + t.seconds, 0);
  if (!total) return 0;
  const before = tracks.slice(0, track).reduce((sum, t) => sum + t.seconds, 0);
  return Math.min(1, Math.max(0, (before + seconds) / total));
}

/** "8 min left", "Finished", or the whole length when not started. */
export function leftText(audio, place) {
  if (!place) return lengthText(audio.seconds);
  if (place.finished) return "Finished";
  const done = bookFraction(audio.tracks, place.track, place.seconds) * audio.seconds;
  return `${lengthText(audio.seconds - done)} left`;
}

/** The next speed on the speed button. */
export function nextSpeed(speed) {
  const i = SPEEDS.indexOf(speed);
  return i < 0 ? 1 : SPEEDS[(i + 1) % SPEEDS.length];
}

/** Where skipping by delta seconds lands, crossing into the next or previous chapter. */
export function placeAfter(tracks, track, seconds, delta) {
  let t = track;
  let s = seconds + delta;
  while (s < 0 && t > 0) { t -= 1; s += tracks[t].seconds; }
  while (t < tracks.length - 1 && s > tracks[t].seconds) { s -= tracks[t].seconds; t += 1; }
  return { track: t, seconds: Math.min(Math.max(0, s), tracks[t].seconds) };
}

/** Remembers whether your place changed on this device since it was loaded or last saved, and when:
 *  only such a place is saved, dated by that change, so a tab that has sat on an old place can't
 *  send it over a newer one from another device or over a finished book. */
export function placeKeeper() {
  let changedAt = 0;   // ms
  return {
    change(now = Date.now()) { changedAt = now; },
    loaded() { changedAt = 0; },
    get dirty() { return changedAt > 0; },
    /** The change's time in seconds (the server's "at"), once; null when there's nothing to save. */
    take() { const at = changedAt; changedAt = 0; return at ? at / 1000 : null; },
  };
}

/** Where this device remembers the person's last audiobook (shown again, paused, next time). */
export const listeningKey = (userId) => `loft-listening:${userId}`;

/** After chapter `track` of `count` ends: the next chapter, playing unless the sleep timer stops at
 *  the chapter's end; after the last one, the end. */
export function afterChapter(track, count, sleepAtEnd) {
  if (track >= count - 1) return { track, play: false, end: true };
  return { track: track + 1, play: !sleepAtEnd };
}
