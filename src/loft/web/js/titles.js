// Text helpers with no screen of their own (so they can be tested on their own: tests/js).

// A title as files leave it ("#04 Assassin's Creed - Revelations (90)") made fit to search for.
export function searchTitle(title) {
  return String(title || "")
    .replace(/_\s/g, ": ")                             // files can't hold ":", so "Avatar_ The…" was "Avatar: The…"
    .replace(/_+/g, " ")
    .replace(/^\s*#?\d+\s*[-.:)]?\s+(?=\D)/, "")   // a leading "#04 " or "12 - "
    .replace(/\s*[([]\d+[)\]]\s*$/, "")              // a trailing "(90)"
    .replace(/\s+[-–—]\s+/g, ": ")                    // "Series - Title" reads "Series: Title"
    .replace(/\s{2,}/g, " ")
    .trim();
}

// A series and its number, from a title that carries them: "#04 Assassin's Creed - Revelations",
// "Assassin's Creed Book 4", "Uprising #8", "Geronimo Stilton, Vol. 2: Cat and Mouse". Else null
// (a number alone, as in "Fahrenheit 451", isn't a series).
export function seriesFromTitle(title) {
  const t = String(title || "").replace(/_\s/g, ": ").replace(/_+/g, " ").replace(/\s+/g, " ").trim();
  let m = /^.+?\s*\(([^()]+?),?\s+(?:#\s*|book\s+|vol\.?\s*|volume\s+|no\.?\s*)(\d+(?:\.\d+)?)\)$/i.exec(t);
  if (m && /\p{L}/u.test(m[1])) return { series: m[1].trim(), index: Number(m[2]) };   // "Rumble… (Geronimo Stilton #53)"
  m = /^#?(\d+(?:\.\d+)?)\s*[-.:)]?\s+(.+?)\s+[-–—:]\s+\S.*$/.exec(t);
  if (m && /\p{L}/u.test(m[2])) return { series: m[2].trim(), index: Number(m[1]) };
  m = /^(.+?),?\s+(?:#\s*|book\s+|vol\.?\s*|volume\s+|no\.?\s*)(\d+(?:\.\d+)?)(?:\s*[-–—:].*)?$/i.exec(t);
  if (m && /\p{L}/u.test(m[1])) return { series: m[1].replace(/[\s,:–—-]+$/, "").trim(), index: Number(m[2]) };
  return null;
}
