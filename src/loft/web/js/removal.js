// Deleting from the Edit page: files are only marked there, and go when the admin saves.

const list = (names) => names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];

// What Save changes deletes, and the question it asks first; null when nothing is marked.
// `marked` holds the ids of the files marked; `recording` is whether a kept recording is marked.
export function removalPlan(b, marked, recording = false) {
  if (!b.files.length) {
    if (!recording) return null;
    return {
      whole: true, files: [],
      confirm: `Remove “${b.title}” from the library?\n\nNothing is deleted from LibriVox: open it from Listen to keep it again.`,
    };
  }
  const files = b.files.filter((f) => marked.has(f.id));
  if (!files.length) return null;
  const names = list(files.map((f) => f.name));
  if (files.length === b.files.length) {
    return {
      whole: true, files: files.map((f) => f.id),
      confirm: `Delete “${b.title}”?\n\n${names} ${files.length > 1 ? "are" : "is"} removed from the books folder on the disk, for good. `
        + "Its reading progress, ratings, shelves and discussion go too.",
    };
  }
  return {
    whole: false, files: files.map((f) => f.id),
    confirm: `Delete ${names}?\n\n${files.length > 1 ? "They’re" : "It’s"} removed from the books folder on the disk, for good. `
      + "The book stays, with its other files.",
  };
}
