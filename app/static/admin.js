/* buttoc admin: Motive prüfen, freigeben, Stückzahl, Druckbogen. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const H = { "X-Buttoc-Admin": "1", "Content-Type": "application/json" };
  const LABELS = {
    black_sun: "Schwarze Sonne", broken_sun_cross: "Sonnenkreuz (gebrochen)", celtic_cross: "Keltenkreuz",
    doppelsiegrune: "Doppel-Sigrune", happy_merchant: "„Happy Merchant“", isis: "IS-Symbolik", siegrune: "Sigrune",
    ss_skull: "SS-Totenkopf", swastika: "Hakenkreuz", wolfsangel: "Wolfsangel",
  };
  // Plätze je Format wie in app/pdf.py FORMATS (zeilenweise von oben links)
  const SLOTS = {
    59: ["oben links", "oben rechts", "Mitte links", "Mitte rechts", "unten links", "unten rechts"],
    25: [1, 2, 3, 4].flatMap((r) => ["links", "Mitte", "rechts"].map((c) => `Reihe ${r} ${c}`)),
  };
  let filter = "all", jobs = [], editing = false;

  function fillSlots() {
    const sel = $("start-slot"), names = SLOTS[$("size").value];
    const keep = Number(sel.value) || 1;
    sel.textContent = "";
    names.forEach((n, i) => sel.appendChild(new Option(`${i + 1} · ${n}`, String(i + 1))));
    sel.value = String(keep <= names.length ? keep : 1);
  }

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
      jobs = j.jobs;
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

  function render() {
    const counts = { new: 0, approved: 0, all: jobs.length };
    jobs.forEach((j) => counts[j.status]++);
    for (const k of Object.keys(counts)) $("count-" + k).textContent = `(${counts[k]})`;
    document.querySelectorAll(".tab[data-filter]").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.filter === filter)));
    $("cloud-retry").hidden = !jobs.some((j) => !j.cloud);

    const size = $("size").value, other = size === "59" ? "25" : "59";
    const open = (s) => jobs.filter((j) => j.status === "approved" && j.copies > 0 && j.size === s);
    const todo = open(size);
    const n = todo.reduce((a, j) => a + j.copies, 0);
    const rest = open(other).reduce((a, j) => a + j.copies, 0);
    const start = Number($("start-slot").value) - 1;
    const pages = n ? Math.ceil((n + start) / SLOTS[size].length) : 0;
    $("print-summary").textContent = (n
      ? `${n} Button${n === 1 ? "" : "s"} à ${size} mm aus ${todo.length} Motiv${todo.length === 1 ? "" : "en"} → ${pages} Seite${pages === 1 ? "" : "n"} A4`
      : `Nichts offen in ${size} mm: Motive freigeben, Größe und Stückzahl setzen.`)
      + (rest ? ` · außerdem ${rest} in ${other} mm offen` : "");
    $("make-pdf").textContent = `PDF ${size} mm erstellen`;
    $("make-pdf").disabled = !n;

    const list = $("jobs");
    list.textContent = "";
    const tpl = $("job-tpl");
    const q = $("search").value.trim().toLowerCase();
    const shown = jobs.filter((j) => (filter === "all" || j.status === filter) && (!q || j.name.toLowerCase().includes(q)));
    if (!shown.length) list.appendChild(Object.assign(document.createElement("p"), { className: "hint", textContent: "Keine Motive." }));
    for (const j of shown) {
      const el = tpl.content.firstElementChild.cloneNode(true);
      el.classList.toggle("approved", j.status === "approved");
      el.classList.toggle("flagged", j.flags.length > 0);
      const thumb = el.querySelector(".thumb");
      thumb.src = `/api/admin/jobs/${j.id}/thumb`;
      thumb.addEventListener("click", () => window.open(`/api/admin/jobs/${j.id}/png`, "_blank", "noopener"));
      el.querySelector(".job-name").textContent = j.name;
      el.querySelector(".job-meta").textContent = `#${j.id} · ${fmtTime(j.created)} · gedruckt: ${j.printed}`;
      const b = el.querySelector(".badges");
      for (const f of j.flags) b.appendChild(badge(`⚠ ${LABELS[f.label] || f.label} ${Math.round(f.score * 100)} %`, "danger"));
      const dpi = Math.round(j.dpi); // wie im Editor: erst runden, dann einstufen
      b.appendChild(dpi >= 200
        ? badge(`${dpi} dpi`, dpi >= 300 ? "" : "warn")
        : badge(`${dpi} dpi · niedrige Auflösung`, "low"));
      if (!j.cloud) b.appendChild(badge("nicht in Nextcloud", "warn"));
      const approve = el.querySelector(".approve");
      approve.textContent = j.status === "approved" ? "✓ Freigegeben" : "Freigeben";
      approve.classList.toggle("btn-quiet", j.status !== "approved");
      approve.addEventListener("click", () => patch(j, { status: j.status === "approved" ? "new" : "approved" }));
      el.querySelectorAll(".size-toggle button").forEach((sb) => {
        sb.setAttribute("aria-pressed", String(sb.dataset.size === j.size));
        sb.addEventListener("click", () => { if (sb.dataset.size !== j.size) patch(j, { size: sb.dataset.size }); });
      });
      const copies = el.querySelector(".copies");
      copies.value = j.copies;
      el.querySelector(".minus").addEventListener("click", () => patch(j, { copies: Math.max(0, j.copies - 1) }));
      el.querySelector(".plus").addEventListener("click", () => patch(j, { copies: Math.min(999, j.copies + 1) }));
      copies.addEventListener("focus", () => { editing = true; });
      copies.addEventListener("change", () => { editing = false; patch(j, { copies: Math.max(0, Math.min(999, parseInt(copies.value, 10) || 0)) }); });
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
      const r = await api("PATCH", `/api/admin/jobs/${j.id}`, body);
      Object.assign(j, r.job);
      render();
    } catch (e) { status($("list-status"), "Ändern fehlgeschlagen: " + e.message, true); }
  }

  document.querySelectorAll(".tab[data-filter]").forEach((t) => t.addEventListener("click", () => { filter = t.dataset.filter; render(); }));
  $("start-slot").addEventListener("change", render);
  $("size").addEventListener("change", () => { fillSlots(); render(); });
  $("search").addEventListener("input", render);

  $("make-pdf").addEventListener("click", async () => {
    const btn = $("make-pdf"), st = $("pdf-status");
    btn.disabled = true;
    status(st, "PDF wird erstellt …");
    try {
      const r = await fetch("/api/admin/pdf", {
        method: "POST", headers: H, credentials: "same-origin",
        body: JSON.stringify({ size: $("size").value, start_slot: Number($("start-slot").value),
          dx: Number($("dx").value) || 0, dy: Number($("dy").value) || 0 }),
      });
      if (!r.ok) { let j = null; try { j = await r.json(); } catch (_) { /* */ } throw new Error((j && j.error) || `HTTP ${r.status}`); }
      const blob = await r.blob();
      const name = (/filename="([^"]+)"/.exec(r.headers.get("content-disposition") || "") || [])[1] || "buttoc.pdf";
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: name });
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      status(st, `${name} heruntergeladen: ${r.headers.get("x-buttoc-buttons")} Buttons à ${r.headers.get("x-buttoc-size")} mm auf ${r.headers.get("x-buttoc-pages")} Seite(n).`);
    } catch (e) {
      status(st, "PDF fehlgeschlagen: " + e.message, true);
    }
    load();
  });

  $("cloud-retry").addEventListener("click", async () => {
    try {
      const r = await api("POST", "/api/admin/cloud-retry");
      status($("list-status"), `Nextcloud: ${r.done} nachgeholt, ${r.failed} fehlgeschlagen.`, r.failed > 0);
    } catch (e) { status($("list-status"), "Nextcloud: " + e.message, true); }
    load();
  });

  fillSlots();
  load();
  setInterval(() => { if (!editing && !document.hidden && document.activeElement !== $("search")) load(); }, 15000);
})();
