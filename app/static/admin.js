/* buttoc admin: Motive prüfen, auswählen, Stückzahl, volle Druckbögen. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const H = { "X-Buttoc-Admin": "1", "Content-Type": "application/json" };
  const LABELS = {
    black_sun: "Schwarze Sonne", broken_sun_cross: "Sonnenkreuz (gebrochen)", celtic_cross: "Keltenkreuz",
    doppelsiegrune: "Doppel-Sigrune", happy_merchant: "„Happy Merchant“", isis: "IS-Symbolik", siegrune: "Sigrune",
    ss_skull: "SS-Totenkopf", swastika: "Hakenkreuz", wolfsangel: "Wolfsangel",
  };
  const SHEETS_SHOWN = 10; // ausgelegte Bögen, die in der Liste bleiben
  let filter = "all", jobs = [], queues = {}, sheets = [], editing = false, busy = false;

  /* new = noch ansehen, waiting = ausgewählt und nicht (ganz) auf einem Bogen, done = alles auf Bögen */
  const stateOf = (j) => (j.status === "new" ? "new" : j.open ? "waiting" : "done");
  const minCopies = (j) => Math.max(1, j.printed); // unter das Gedruckte geht der Server nicht

  function status(el, msg, err) { el.textContent = msg || ""; el.classList.toggle("err", !!err); }

  async function api(method, url, body) {
    const r = await fetch(url, { method, headers: H, body: body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
    let j = null;
    try { j = await r.json(); } catch (_) { /* leer */ }
    if (!r.ok) throw new Error((j && (j.error || j.detail)) || `HTTP ${r.status}`);
    return j;
  }

  async function load() {
    try {
      const j = await api("GET", "/api/admin/jobs");
      ({ jobs, queues, sheets } = j);
      $("open-warning").hidden = j.protected;
      $("detect-info").textContent = j.detect
        ? `Symbol-Prüfung aktiv (${j.classes.length} Klassen, lokal). Treffer sind nur Hinweise – bitte selbst ansehen.`
        : "Symbol-Prüfung aus (kein Modell geladen) – bitte jedes Motiv selbst prüfen.";
      render();
      status($("list-status"), "");
    } catch (e) {
      status($("list-status"), "Liste konnte nicht geladen werden: " + e.message, true);
    }
  }

  function fmtTime(t) {
    const d = new Date(t * 1000);
    return d.toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  }

  function badge(text, cls) {
    const b = document.createElement("span");
    b.className = "badge " + (cls || "");
    b.textContent = text;
    return b;
  }

  /* Nicht voller Bogen: erster Klick fragt nach, erst der zweite druckt (ein Doppelklick zählt nicht als Bestätigung). */
  let armed = {};
  function disarm() {
    clearTimeout(armed.timer);
    if (armed.size) $("partial-" + armed.size).classList.remove("armed");
    armed = {};
  }
  function partialPdf(size) {
    if (busy) return;
    const { slots, jobs: q } = queues[size];
    if (armed.size === size) {
      if (Date.now() - armed.at > 600) { disarm(); makePdf(size, true); }
      return;
    }
    disarm();
    armed = { size, count: q.length, at: Date.now(), timer: setTimeout(() => { disarm(); renderQueue(size); }, 6000) };
    const free = slots - q.length, b = $("partial-" + size);
    b.textContent = `Wirklich? ${free} ${free === 1 ? "Platz bleibt" : "Plätze bleiben"} leer`;
    b.classList.add("armed");
  }

  /* Nächster Bogen als Raster: belegte Plätze mit Motiv, freie leer. */
  function renderQueue(size) {
    const { slots, jobs: q } = queues[size];
    const full = Math.floor(q.length / slots), rest = q.length % slots;
    $("summary-" + size).textContent = full
      ? `${full} ${full === 1 ? "voller Bogen" : "volle Bögen"} bereit${rest ? `, danach ${rest} von ${slots} Plätzen belegt` : ""}`
      : q.length
        ? `${rest} von ${slots} Plätzen belegt, noch ${slots - rest} bis zum vollen Bogen`
        : "Nichts wartet: Motive auswählen.";
    if (!busy) $("pdf-" + size).disabled = !full;
    const partial = $("partial-" + size);
    partial.hidden = !rest || full > 0; // erst die vollen Bögen
    if (armed.size === size && armed.count !== rest) disarm(); // Bestätigt wird, was man gerade gesehen hat
    if (armed.size !== size) partial.textContent = `Trotzdem drucken (${rest} von ${slots})`;
    $("slots-" + size).replaceChildren(...Array.from({ length: slots }, (_, i) => {
      const li = document.createElement("li");
      if (q[i]) li.append(Object.assign(new Image(), { src: `/api/admin/jobs/${q[i]}/thumb`, alt: "" }));
      return li;
    }));
  }

  function renderSheets() {
    $("sheets-box").hidden = !sheets.length;
    const byId = new Map(jobs.map((j) => [j.id, j]));
    const shown = [...sheets.filter((s) => !s.ready), ...sheets.filter((s) => s.ready).slice(0, SHEETS_SHOWN)];
    $("sheets").replaceChildren(...shown.map((s) => {
      const li = document.createElement("li");
      li.classList.toggle("ready", !!s.ready);
      const n = new Map();
      s.slots.forEach((id) => n.set(id, (n.get(id) || 0) + 1));
      const names = [...n].map(([id, c]) => `${byId.has(id) ? byId.get(id).name : `#${id} (gelöscht)`}${c > 1 ? ` ×${c}` : ""}`);
      const text = document.createElement("div");
      text.append(
        Object.assign(document.createElement("strong"), { textContent: `Bogen ${s.id} · ${s.size} mm · ${fmtTime(s.created)}`
          + (s.slots.length < queues[s.size].slots ? ` · ${s.slots.length} von ${queues[s.size].slots} Plätzen` : "") }),
        Object.assign(document.createElement("span"), { textContent: names.join(", ") }));
      const pdf = Object.assign(document.createElement("a"), { className: "btn btn-small btn-quiet", href: `/api/admin/sheets/${s.id}/pdf`, textContent: "PDF" });
      const ready = Object.assign(document.createElement("button"), { type: "button", textContent: s.ready ? "✓ Liegt aus" : "Liegt aus",
        className: "btn btn-small" + (s.ready ? " btn-quiet" : "") });
      ready.setAttribute("aria-pressed", String(!!s.ready));
      ready.addEventListener("click", async () => {
        try {
          await api("PATCH", `/api/admin/sheets/${s.id}`, { ready: !s.ready });
          status($("pdf-status"), "");
        } catch (e) { status($("pdf-status"), "Ändern fehlgeschlagen: " + e.message, true); }
        load();
      });
      li.append(text, pdf, ready);
      return li;
    }));
  }

  function render() {
    const counts = { new: 0, waiting: 0, done: 0, all: jobs.length };
    jobs.forEach((j) => counts[stateOf(j)]++);
    for (const k of Object.keys(counts)) $("count-" + k).textContent = `(${counts[k]})`;
    document.querySelectorAll(".tab[data-filter]").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.filter === filter)));
    $("cloud-retry").hidden = !jobs.some((j) => !j.cloud);
    for (const size of Object.keys(queues)) renderQueue(size);
    renderSheets();

    const list = $("jobs");
    list.textContent = "";
    const tpl = $("job-tpl");
    const q = $("search").value.trim().toLowerCase();
    const shown = jobs.filter((j) => (filter === "all" || stateOf(j) === filter) && (!q || j.name.toLowerCase().includes(q)));
    if (!shown.length) list.appendChild(Object.assign(document.createElement("p"), { className: "hint", textContent: "Keine Motive." }));
    for (const j of shown) {
      const el = tpl.content.firstElementChild.cloneNode(true);
      el.classList.toggle("approved", j.status === "approved");
      el.classList.toggle("flagged", j.flags.length > 0);
      const thumb = el.querySelector(".thumb");
      thumb.src = `/api/admin/jobs/${j.id}/thumb`;
      thumb.addEventListener("click", () => window.open(`/api/admin/jobs/${j.id}/png`, "_blank", "noopener"));
      el.querySelector(".job-name").textContent = j.name;
      el.querySelector(".job-meta").textContent = `#${j.id} · ${fmtTime(j.created)} · auf Bögen: ${j.printed} von ${j.copies}`;
      const b = el.querySelector(".badges");
      for (const f of j.flags) b.appendChild(badge(`⚠ ${LABELS[f.label] || f.label} ${Math.round(f.score * 100)} %`, "danger"));
      const dpi = Math.round(j.print_dpi); // wie im Editor: erst runden, dann einstufen
      b.appendChild(dpi >= 200
        ? badge(`${dpi} dpi`, dpi >= 300 ? "" : "warn")
        : badge(`${dpi} dpi · niedrige Auflösung`, "low"));
      if (!j.cloud) b.appendChild(badge("nicht in Nextcloud", "warn"));
      const lib = el.querySelector(".library");
      lib.hidden = !j.public; // ohne Einwilligung gibt es nichts zu zeigen
      lib.textContent = j.hidden ? "Bibliothek: verborgen" : j.status === "approved" ? "Bibliothek: sichtbar" : "Bibliothek: nach Auswahl";
      lib.setAttribute("aria-pressed", String(!j.hidden));
      lib.addEventListener("click", () => patch(j, { hidden: !j.hidden }));
      const approve = el.querySelector(".approve");
      approve.textContent = j.status === "approved" ? "✓ Ausgewählt" : "Auswählen";
      approve.classList.toggle("btn-quiet", j.status !== "approved");
      approve.addEventListener("click", () => patch(j, { status: j.status === "approved" ? "new" : "approved" }));
      el.querySelectorAll(".size-toggle button").forEach((sb) => {
        sb.setAttribute("aria-pressed", String(sb.dataset.size === j.size));
        sb.addEventListener("click", () => { if (sb.dataset.size !== j.size) patch(j, { size: sb.dataset.size }); });
      });
      const copies = el.querySelector(".copies");
      copies.value = j.copies;
      copies.min = minCopies(j);
      el.querySelector(".minus").addEventListener("click", () => patch(j, { copies: Math.max(minCopies(j), j.copies - 1) }));
      el.querySelector(".plus").addEventListener("click", () => patch(j, { copies: Math.min(999, j.copies + 1) }));
      copies.addEventListener("focus", () => { editing = true; });
      copies.addEventListener("change", () => { editing = false; patch(j, { copies: Math.max(minCopies(j), Math.min(999, parseInt(copies.value, 10) || 0)) }); });
      copies.addEventListener("blur", () => { editing = false; });
      const del = el.querySelector(".delete");
      let armed = 0;
      del.addEventListener("click", async () => {
        if (!armed) { // zweiter Klick bestätigt, kein Browser-Dialog
          del.textContent = "Wirklich löschen?";
          del.classList.add("armed");
          armed = setTimeout(() => { armed = 0; del.textContent = "Löschen"; del.classList.remove("armed"); }, 3000);
          return;
        }
        clearTimeout(armed);
        try {
          const r = await api("DELETE", `/api/admin/jobs/${j.id}`);
          status($("list-status"), r.note || `„${j.name}“ gelöscht.`, !!r.note);
        } catch (e) { status($("list-status"), "Löschen fehlgeschlagen: " + e.message, true); }
        load();
      });
      list.appendChild(el);
    }
  }

  async function patch(j, body) {
    try {
      await api("PATCH", `/api/admin/jobs/${j.id}`, body);
    } catch (e) { status($("list-status"), "Ändern fehlgeschlagen: " + e.message, true); return; }
    load(); // auch die Bögen ändern sich
  }

  document.querySelectorAll(".tab[data-filter]").forEach((t) => t.addEventListener("click", () => { filter = t.dataset.filter; render(); }));
  $("search").addEventListener("input", render);

  async function makePdf(size, partial = false) {
    const st = $("pdf-status");
    busy = true;
    document.querySelectorAll(".make-pdf").forEach((b) => { b.disabled = true; });
    try {
      const { sheet } = await api("POST", "/api/admin/sheets", { size, partial });
      const a = Object.assign(document.createElement("a"), { href: `/api/admin/sheets/${sheet.id}/pdf`, download: "" });
      document.body.appendChild(a);
      a.click();
      a.remove();
      status(st, `Bogen ${sheet.id} (${size} mm) wird heruntergeladen. Nach dem Drucken unten auf „Liegt aus“ klicken.`);
    } catch (e) {
      status(st, "PDF fehlgeschlagen: " + e.message, true);
    }
    busy = false;
    load();
  }
  document.querySelectorAll(".partial").forEach((b) => b.addEventListener("click", () => partialPdf(b.dataset.size)));
  document.querySelectorAll(".make-pdf").forEach((b) => b.addEventListener("click", () => makePdf(b.dataset.size)));

  $("cloud-retry").addEventListener("click", async () => {
    try {
      const r = await api("POST", "/api/admin/cloud-retry");
      status($("list-status"), `Nextcloud: ${r.done} nachgeholt, ${r.failed} fehlgeschlagen.`, r.failed > 0);
    } catch (e) { status($("list-status"), "Nextcloud: " + e.message, true); }
    load();
  });

  load();
  setInterval(() => { if (!editing && !document.hidden && document.activeElement !== $("search")) load(); }, 15000);
})();
