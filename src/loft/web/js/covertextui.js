// The "Read text on comic covers" switch in Library settings, with the add-on's state under it.
import { api, esc } from "./api.js";
import { actions, stateLine } from "./covertextview.js";

const LABELS = { retry: "Try again", update: "Update", remove: "Remove" };

export function coverTextHTML(lib) {
  return `<div class="covertext" data-covertext>
    <label class="switch"><input type="checkbox" data-covertext-switch ${lib.cover_text ? "checked" : ""} ${lib.online_lookups ? "" : "disabled"}>
      <span>Read text on comic covers</span></label>
    <p class="field-hint indent">Reads the title, number and date off a comic’s cover when it has nothing else to search by. Downloads an add-on of about 150 MB the first time.</p>
    <p class="field-hint indent covertext-state" data-covertext-state aria-live="polite"></p>
  </div>`;
}

export function wireCoverText(root) {
  const box = root.querySelector("[data-covertext]");
  if (!box) return;
  const toggle = box.querySelector("[data-covertext-switch]");
  const line = box.querySelector("[data-covertext-state]");
  let timer = null;

  const draw = (s) => {
    line.innerHTML = `${esc(stateLine(s))}${actions(s, toggle.checked).map((a) =>
      ` <button type="button" class="link-button" data-covertext-do="${a}">${LABELS[a]}</button>`).join("")}`;
    line.querySelectorAll("[data-covertext-do]").forEach((b) => b.addEventListener("click", () => act(b.dataset.covertextDo)));
    clearTimeout(timer);
    if (s.state === "downloading" && document.body.contains(line)) timer = setTimeout(refresh, 2000);
  };
  const refresh = () => api("/covertext").then(draw).catch(() => {});
  const act = (what) => api("/covertext" + (what === "remove" ? "" : "/install"),
    { method: what === "remove" ? "DELETE" : "POST" }).then(draw).catch((e) => { line.textContent = e.message; });

  toggle.addEventListener("change", async () => {
    try {
      await api("/library", { method: "PATCH", body: { cover_text: toggle.checked } });
    } catch (e) {
      toggle.checked = !toggle.checked;
      line.textContent = e.message;
      return;
    }
    const s = await api("/covertext");
    if (toggle.checked && ["absent", "failed", "outdated"].includes(s.state)) act("install");
    else draw(s);
  });
  refresh();
}
