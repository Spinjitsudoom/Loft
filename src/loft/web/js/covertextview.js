// The cover-text add-on in Library settings: what its state line says, and which buttons go with it.
// Pure, so it can be tested outside a browser; covertextui.js draws and wires it.

const MB = (bytes) => String(Math.round(bytes / 1e6));

export function stateLine(s) {
  switch (s.state) {
    case "downloading": return s.total ? `Downloading… ${MB(s.done)} of ${MB(s.total)} MB` : "Downloading…";
    case "ready": return "Ready";
    case "failed": return `Couldn’t install: ${s.error}.`;
    case "broken": return `${s.error}.`;
    case "outdated": return "Needs updating for this version of Loft";
    case "pip": return "Install it with: uv pip install 'loft[covertext]'";
    case "unavailable": return "Not available for this system yet";
    default: return "Not installed";
  }
}

// "retry", "update" or "remove": the buttons under the line. `on` is the switch.
export function actions(s, on) {
  if (!on) return ["ready", "outdated", "broken"].includes(s.state) ? ["remove"] : [];
  if (s.state === "failed" || s.state === "broken") return ["retry"];
  if (s.state === "outdated") return ["update"];
  return [];
}
