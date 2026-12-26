/* Status-Seite: Stand der eigenen Designs, nachgeschaut mit dem eindeutigen Namen. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const KEY = "buttoc-names"; // merkt app.js nach dem Abschicken, nur auf diesem Gerät
  const STEPS = ["Angekommen", "Geprüft", "Im Druck", "Liegt bereit"];
  const DONE = { checking: 1, waiting: 2, printing: 3, partly: 3, ready: 4 }; // so viele Schritte sind erreicht

  let names = [];
  try { names = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (_) { /* gesperrt oder kaputt */ }
  const known = new Set(names); // nur Namen merken, die es wirklich gab, keine Vertipper
  const save = () => {
    try { localStorage.setItem(KEY, JSON.stringify(names.filter((n) => known.has(n)))); } catch (_) { /* dann eben nicht */ }
  };

  function sheetText(missing) {
    if (missing === null) return ["", ""];
    if (missing === 0) return ["Dein Bogen ist voll und kommt als Nächstes dran.", "Your sheet is full and will be printed next."];
    return missing === 1
      ? ["Auf deinem Bogen fehlt noch 1 Button, dann wird gedruckt.", "One more button until your sheet is full."]
      : [`Auf deinem Bogen fehlen noch ${missing} Buttons, dann wird gedruckt.`, `${missing} more buttons until your sheet is full.`];
  }

  /* [Überschrift, Text deutsch, Text englisch] */
  function describe(j) {
    const [sheet, sheetEn] = sheetText(j.missing);
    switch (j.state) {
      case "checking": return ["Wird geprüft", "Dein Design ist angekommen. Wir sehen es uns an, danach kommt es auf einen Druckbogen.",
        "We received your design and will check it before printing."];
      case "waiting": return ["Wartet auf den Druck", `Dein Design ist geprüft. Gedruckt wird, sobald ein Bogen voll ist. ${sheet}`,
        `Checked. We print as soon as a sheet is full. ${sheetEn}`];
      case "printing": return ["Wird gedruckt", `Dein Design ist im Druck und liegt bald am Stand bereit. ${sheet}`,
        `Your design is being printed and will be at our booth soon. ${sheetEn}`];
      case "partly": return [`${j.ready} von ${j.copies} liegen bereit`,
        `Die fertigen Ausdrucke liegen am c3RE-Stand, dein Name steht darunter. Pressen kannst du sie auch außerhalb unserer Öffnungszeiten. ${sheet}`,
        `${j.ready} of ${j.copies} are ready at our booth, with your name below. You can press them even outside our opening hours. ${sheetEn}`];
      default: return ["Gedruckt, liegt bereit!",
        "Dein Ausdruck liegt am c3RE-Stand, dein Name steht darunter. Du kannst deinen Button jetzt pressen, auch außerhalb unserer Öffnungszeiten.",
        "Your print is at our booth, with your name below. You can press your button now, even outside our opening hours."];
    }
  }

  const el = (tag, cls, text) => Object.assign(document.createElement(tag), { className: cls || "", textContent: text || "" });

  function card(name, j) {
    const box = el("section", "box state");
    const title = el("h2", "box-title");
    const forget = el("button", "forget", "×");
    forget.type = "button";
    forget.title = "Aus dieser Liste nehmen";
    forget.setAttribute("aria-label", `„${name}“ aus dieser Liste nehmen`);
    forget.addEventListener("click", () => { names = names.filter((n) => n !== name); save(); box.remove(); });
    title.append(el("span", "", j ? j.name : name), forget);
    const body = el("div", "box-body");
    if (j) {
      box.classList.toggle("ready", j.ready > 0);
      const [head, de, en] = describe(j);
      const steps = el("ol", "steps");
      STEPS.forEach((s, i) => {
        const li = el("li", i < DONE[j.state] ? "on" : "", s);
        if (i === DONE[j.state] - 1) li.setAttribute("aria-current", "step");
        steps.append(li);
      });
      const text = el("p", "", de);
      text.append(el("span", "en", en));
      body.append(el("p", "state-head", head), steps, text,
        el("p", "state-meta", `${j.copies} × ${j.size === "25" ? "klein (25 mm)" : "groß (59 mm)"}`));
    } else {
      const text = el("p", "", "Unter diesem Namen haben wir kein Design. Vielleicht vertippt? Sonst frag uns am Stand: Motive, die wir nicht drucken, löschen wir.");
      text.append(el("span", "en", "We have no design with this name. Typo? Otherwise ask us at the booth: we delete designs we won't print."));
      body.append(el("p", "state-head", "Nicht gefunden"), text);
    }
    box.append(title, body);
    return box;
  }

  async function lookup(name) {
    const r = await fetch("/api/status?name=" + encodeURIComponent(name));
    if (r.status === 404) return null;
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return r.json();
  }

  let run = 0;
  async function refresh() {
    const mine = ++run, wanted = [...names];
    let cards;
    try {
      cards = await Promise.all(wanted.map(async (n) => {
        const j = await lookup(n);
        if (j) known.add(n);
        return card(n, j);
      }));
    } catch (_) {
      if (mine !== run) return;
      const old = document.querySelector("#results .status.err");
      if (!old) $("results").prepend(el("p", "status err", "Status gerade nicht abrufbar / status unavailable right now"));
      return;
    }
    if (mine !== run) return; // es läuft schon eine neuere Abfrage
    save();
    $("results").replaceChildren(...cards);
  }

  function add(name) {
    names = [name, ...names.filter((n) => n.toLowerCase() !== name.toLowerCase())].slice(0, 20);
    return refresh();
  }

  $("lookup").addEventListener("submit", (e) => {
    e.preventDefault();
    const name = $("name").value.trim();
    if (!name) return;
    $("name").value = "";
    add(name);
  });

  const asked = new URLSearchParams(location.search).get("name");
  if (asked && asked.trim()) add(asked.trim()); else refresh();
  setInterval(() => { if (!document.hidden && names.length) refresh(); }, 30000);
})();
