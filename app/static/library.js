/* Öffentliche Bibliothek: freigegebene Designs ansehen und eins davon in den Editor übernehmen. */
(async () => {
  "use strict";
  const status = document.getElementById("status"), list = document.getElementById("designs");

  function card(d) {
    const li = document.createElement("li");
    const a = document.createElement("a");
    a.href = "/?design=" + d.id;
    const img = Object.assign(new Image(), { loading: "lazy", alt: "", width: 180, height: 180, src: `/api/library/${d.id}/image` });
    const name = Object.assign(document.createElement("strong"), { textContent: d.name });
    const use = Object.assign(document.createElement("span"), { className: "use", textContent: "Nehmen / use" });
    a.append(img, name, use);
    li.append(a);
    return li;
  }

  try {
    const r = await fetch("/api/library");
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const { items } = await r.json();
    status.textContent = items.length ? "" : "Noch keine Designs – deins könnte das erste sein. / No designs yet.";
    list.append(...items.map(card));
  } catch (_) {
    status.textContent = "Bibliothek konnte nicht geladen werden / could not load the library";
    status.classList.add("err");
  }
})();
