/* Button Operation Center – Kreis-Editor.
 *
 * Koordinaten (Vertrag mit app/crop.py):
 * - Zustand in Pixeln der GEDREHTEN Arbeitskopie: Bild liegt mit linker oberer Ecke bei (ox, oy)
 *   in Bühnen-Pixeln (CSS), Maßstab s = Bühnen-Pixel pro Arbeitskopie-Pixel.
 * - Die Bühne zeigt den Druckkreis Ø 72 mm (70 mm Rand + 1 mm Beschnitt) mit Durchmesser D.
 * - Abgeschickt wird das Quadrat um diesen Kreis: x = (S/2 - D/2 - ox) / s, size = D / s.
 * - rot = Drehung im Uhrzeigersinn in 90°-Schritten.
 */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const announce = $("announce"); // abgelaufene Ankündigung ausblenden
  if (announce && Date.now() >= Date.parse(announce.dataset.until)) announce.hidden = true;
  const BLEED = 72, CUT = 70, VISIBLE = 55, MIN_FILL = 0.25, MAX_UPLOAD = 30 * 1024 * 1024;
  const STAGE_FILL = 0.86; // Anteil der Bühne, den der Ø-72-Kreis einnimmt
  const SWATCHES = ["#ffffff", "#031202", "#dfeed5", "#75b54b", "#13aea3", "#999fcd", "#b78fbf", "#eb5d9d",
    "#eb6f83", "#f28931", "#fab93e", "#3b5831"];

  const stage = $("stage"), ctx = stage.getContext("2d");
  const zoom = $("zoom"), quality = $("quality"), nameInput = $("name"), submitBtn = $("submit");
  const qDpi = $("q-dpi"), qLabel = $("q-label"), qText = $("q-text"), qFill = $("q-fill");
  const lowNote = $("low-res-note"), lowNoteDpi = $("low-res-dpi"), submitLabel = $("submit-label");
  const copiesInput = $("copies"), publicBox = $("public"), nameStatus = $("name-status");
  const SMALL = 32 / 70; // 25-mm-Button: dasselbe Motiv verkleinert (app/pdf.py), dadurch entsprechend schärfer
  const METER_MAX = 450; // dpi am rechten Ende des Balkens

  let work = null;      // {token, w, h, alpha, min_dpi, good_dpi, min_crop_px, preview}
  let img = null;       // Vorschaubild
  let st = null;        // {rot, s, ox, oy, bg}
  let S = 0;            // Bühnengröße (CSS-Pixel)
  let busy = false;
  let size = "59";      // Button-Größe: "59" oder "25"

  // ---------- Geometrie ----------
  const D = () => S * STAGE_FILL;
  const rotW = () => (st.rot % 2 ? work.h : work.w);
  const rotH = () => (st.rot % 2 ? work.w : work.h);
  const dpiFor = (sizePx) => sizePx / (BLEED / 25.4) / (size === "25" ? SMALL : 1);
  function scaleLimits() {
    const cover = D() / Math.min(rotW(), rotH());
    const min = D() * MIN_FILL / Math.max(rotW(), rotH());
    // Hineinzoomen bis 12-fach, aber der Ausschnitt bleibt ≥ min_crop_px (Server prüft dasselbe).
    // Niedrige Auflösung sperrt nicht mehr, sie wird nur deutlich angezeigt.
    const max = Math.max(cover, Math.min(cover * 12, D() / (work.min_crop_px || 64)));
    return { min: Math.min(min, max), max, cover };
  }

  function clampScale() {
    const lim = scaleLimits();
    st.s = Math.min(Math.max(st.s, lim.min), lim.max);
  }

  // Füllt das Bild den Kreis? Sonst (oder bei Transparenz) scheint die Hintergrundfarbe durch.
  const filled = () => st.s >= scaleLimits().cover * 0.999;
  const showsBg = () => work.alpha || !filled();

  function clampPan() {
    const iw = rotW() * st.s, ih = rotH() * st.s, d = D(), c = S / 2;
    if (showsBg()) { // Kreismitte muss auf dem Bild liegen, Rest füllt die Hintergrundfarbe
      st.ox = Math.min(Math.max(st.ox, c - iw), c);
      st.oy = Math.min(Math.max(st.oy, c - ih), c);
    } else { // Kreis muss ganz im Bild liegen: bis zum äußeren Rand gefüllt
      st.ox = Math.min(Math.max(st.ox, c + d / 2 - iw), c - d / 2);
      st.oy = Math.min(Math.max(st.oy, c + d / 2 - ih), c - d / 2);
    }
  }

  function zoomAt(px, py, factor) {
    const before = st.s;
    st.s *= factor;
    clampScale();
    const k = st.s / before;
    st.ox = px - (px - st.ox) * k;
    st.oy = py - (py - st.oy) * k;
    update();
  }

  function fill() {
    st.s = scaleLimits().cover;
    st.ox = S / 2 - rotW() * st.s / 2;
    st.oy = S / 2 - rotH() * st.s / 2;
    update();
  }

  function crop() {
    const d = D();
    return { x: (S / 2 - d / 2 - st.ox) / st.s, y: (S / 2 - d / 2 - st.oy) / st.s, size: d / st.s };
  }

  // ---------- Zeichnen ----------
  function resize() {
    const newS = Math.max(200, Math.floor(stage.parentElement.getBoundingClientRect().width));
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    if (st && S) { const k = newS / S; st.s *= k; st.ox *= k; st.oy *= k; }
    S = newS;
    stage.style.width = stage.style.height = S + "px";
    stage.width = stage.height = Math.round(S * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (st) update();
  }

  function drawImage(c) {
    c.save();
    c.translate(st.ox, st.oy);
    c.scale(st.s, st.s);
    if (st.rot === 1) { c.translate(work.h, 0); c.rotate(Math.PI / 2); }
    else if (st.rot === 2) { c.translate(work.w, work.h); c.rotate(Math.PI); }
    else if (st.rot === 3) { c.translate(0, work.w); c.rotate(-Math.PI / 2); }
    c.imageSmoothingQuality = "high";
    c.drawImage(img, 0, 0, work.w, work.h);
    c.restore();
  }

  function draw() {
    const c = S / 2, r72 = D() / 2, r70 = r72 * CUT / BLEED, r55 = r72 * VISIBLE / BLEED;
    ctx.fillStyle = showsBg() ? st.bg : "#0b2208";
    ctx.fillRect(0, 0, S, S);
    drawImage(ctx);
    ctx.beginPath(); // außerhalb des Druckkreises abdunkeln
    ctx.rect(0, 0, S, S);
    ctx.arc(c, c, r72, 0, Math.PI * 2, true);
    ctx.fillStyle = "rgba(3,18,2,.8)";
    ctx.fill();
    ctx.beginPath(); // Umschlag-Zone leicht abdunkeln
    ctx.arc(c, c, r72, 0, Math.PI * 2);
    ctx.arc(c, c, r55, 0, Math.PI * 2, true);
    ctx.fillStyle = "rgba(3,18,2,.3)";
    ctx.fill();
    ctx.save();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#75b54b";
    ctx.beginPath(); ctx.arc(c, c, r70, 0, Math.PI * 2); ctx.stroke();
    ctx.setLineDash([7, 6]);
    ctx.strokeStyle = "#dfeed5";
    ctx.beginPath(); ctx.arc(c, c, r55, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }

  function update() {
    clampScale();
    clampPan();
    draw();
    $("bg-row").hidden = !showsBg();
    const lim = scaleLimits();
    zoom.disabled = lim.max <= lim.min * 1.001;
    zoom.value = zoom.disabled ? 0 : Math.round(1000 * Math.log(st.s / lim.min) / Math.log(lim.max / lim.min));
    showQuality(Math.round(dpiFor(crop().size)), st.s > lim.cover * 1.02);
    submitBtn.disabled = busy;
  }

  /* Auflösung groß unter dem Kreis; unter min_dpi zusätzlich Warnung am Absenden-Knopf. */
  function showQuality(dpi, zoomedIn) {
    let cls, label, text;
    if (dpi >= work.good_dpi) {
      cls = "ok"; label = "✓ Scharf";
      text = `Passt gut für den Druck. <span class="en">sharp – good for printing</span>`;
    } else if (dpi >= work.min_dpi) {
      cls = "warn"; label = "◐ Geht noch";
      text = `Druckt etwas weich, ein größeres Bild wäre schärfer. <span class="en">a bit soft – a bigger image would be sharper</span>`;
    } else {
      cls = "bad"; label = "⚠ Niedrige Auflösung";
      const de = dpi < 100 ? "Der Button wird sehr wahrscheinlich pixelig." : "Der Button wird vermutlich unscharf.";
      const en = dpi < 100 ? "will very likely look pixelated" : "will probably look blurry";
      text = zoomedIn
        ? `${de} Weniger hineinzoomen, ein größeres Bild wählen – oder trotzdem abschicken. <span class="en">${en} – zoom out, pick a bigger image, or send anyway</span>`
        : `${de} Ein größeres Bild wäre besser – du kannst aber trotzdem abschicken. <span class="en">${en} – a bigger image would be better, but you can send anyway</span>`;
    }
    quality.className = "quality " + cls;
    qText.className = "q-text " + cls;
    qDpi.textContent = dpi;
    if (qLabel.textContent !== label) qLabel.textContent = label; // nur bei Wechsel vorlesen lassen
    const key = `${cls}|${dpi < 100}|${zoomedIn}`;
    if (qText.dataset.key !== key) { qText.innerHTML = text; qText.dataset.key = key; }
    qFill.style.width = Math.min(100, dpi / METER_MAX * 100) + "%";
    const low = cls === "bad";
    lowNote.hidden = !low;
    lowNoteDpi.textContent = dpi;
    submitBtn.classList.toggle("btn-warn", low);
    submitLabel.innerHTML = low
      ? `Trotzdem abschicken <span class="en-inline">/ send anyway</span>`
      : `Abschicken <span class="en-inline">/ send</span>`;
  }

  // ---------- Gesten: ziehen, zwei Finger zoomen, Mausrad, Tastatur ----------
  const pointers = new Map();
  let last = null; // {x, y, dist}

  function pos(e) {
    const r = stage.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function gesture() {
    const pts = [...pointers.values()];
    if (pts.length === 1) return { x: pts[0].x, y: pts[0].y, dist: 0 };
    const [a, b] = pts;
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, dist: Math.hypot(a.x - b.x, a.y - b.y) };
  }

  stage.addEventListener("pointerdown", (e) => {
    if (!st) return;
    stage.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, pos(e));
    last = gesture();
    e.preventDefault();
  });
  stage.addEventListener("pointermove", (e) => {
    if (!st || !pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, pos(e));
    const g = gesture();
    if (last) {
      if (g.dist && last.dist) {
        const before = st.s;
        st.s *= g.dist / last.dist;
        clampScale();
        const k = st.s / before;
        st.ox = last.x - (last.x - st.ox) * k;
        st.oy = last.y - (last.y - st.oy) * k;
      }
      st.ox += g.x - last.x;
      st.oy += g.y - last.y;
      update();
    }
    last = g;
  });
  const lift = (e) => { pointers.delete(e.pointerId); last = pointers.size ? gesture() : null; };
  ["pointerup", "pointercancel", "lostpointercapture"].forEach((t) => stage.addEventListener(t, lift));

  stage.addEventListener("wheel", (e) => {
    if (!st) return;
    e.preventDefault();
    const p = pos(e);
    zoomAt(p.x, p.y, Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0015)));
  }, { passive: false });

  stage.addEventListener("keydown", (e) => {
    if (!st) return;
    const step = e.shiftKey ? 40 : 10;
    const keys = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] };
    if (keys[e.key]) { st.ox += keys[e.key][0]; st.oy += keys[e.key][1]; update(); }
    else if (e.key === "+" || e.key === "=") zoomAt(S / 2, S / 2, 1.1);
    else if (e.key === "-") zoomAt(S / 2, S / 2, 1 / 1.1);
    else return;
    e.preventDefault();
  });

  zoom.addEventListener("input", () => {
    const lim = scaleLimits();
    let s = lim.min * Math.pow(lim.max / lim.min, zoom.value / 1000);
    if (Math.abs(s / lim.cover - 1) < 0.03) s = lim.cover; // bei „füllt den Kreis“ einrasten, sonst bleibt ein dünner Rand
    zoomAt(S / 2, S / 2, s / st.s);
  });

  $("rotate").addEventListener("click", () => {
    // Punkt in der Bühnenmitte bleibt fest: (u, v) -> (H_alt - v, u) bei 90° im Uhrzeigersinn
    const u = (S / 2 - st.ox) / st.s, v = (S / 2 - st.oy) / st.s, h = rotH();
    st.rot = (st.rot + 1) % 4;
    st.ox = S / 2 - (h - v) * st.s;
    st.oy = S / 2 - u * st.s;
    update();
  });
  $("fit").addEventListener("click", fill);

  // ---------- Hintergrundfarben (bei transparenten oder verkleinerten Bildern) ----------
  const swatches = $("swatches");
  for (const col of SWATCHES) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "swatch";
    b.style.background = col;
    b.setAttribute("role", "radio");
    b.setAttribute("aria-label", col);
    b.dataset.color = col;
    b.addEventListener("click", () => { st.bg = col; markSwatch(); update(); });
    swatches.appendChild(b);
  }
  function markSwatch() {
    for (const b of swatches.children) b.setAttribute("aria-checked", String(b.dataset.color === st.bg));
  }

  // ---------- Netz ----------
  function status(el, msg, err) {
    el.textContent = msg || "";
    el.classList.toggle("err", !!err);
  }

  function post(url, body, onProgress) {
    return new Promise((resolve) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", url);
      xhr.timeout = 600000;
      xhr.setRequestHeader("Accept", "application/json");
      if (!(body instanceof FormData)) xhr.setRequestHeader("Content-Type", "application/json");
      if (onProgress) xhr.upload.addEventListener("progress", onProgress);
      xhr.onload = () => {
        let j = null;
        try { j = JSON.parse(xhr.responseText); } catch (_) { /* kein JSON */ }
        resolve({ status: xhr.status, json: j });
      };
      xhr.onerror = () => resolve({ status: 0, json: null });
      xhr.ontimeout = () => resolve({ status: 0, json: { error: "Zeitüberschreitung / timeout" } });
      xhr.send(body);
    });
  }

  // ---------- Schritt 1: Bild hochladen ----------
  const fileInput = $("file"), drop = $("drop"), progress = $("progress"), bar = $("bar"), pickStatus = $("pick-status");

  async function choose(file) {
    if (!file || busy) return;
    if (file.size > MAX_UPLOAD) { status(pickStatus, "Datei zu groß (max. 30 MB) / file too large (max 30 MB)", true); return; }
    busy = true;
    status(pickStatus, "Lädt hoch … / uploading …");
    progress.hidden = false;
    progress.classList.remove("busy");
    bar.style.width = "0";
    const fd = new FormData();
    fd.append("file", file, file.name || "bild");
    const res = await post("/api/prepare", fd, (e) => {
      if (!e.lengthComputable) return;
      bar.style.width = Math.round(100 * e.loaded / e.total) + "%";
      if (e.loaded >= e.total) { progress.classList.add("busy"); status(pickStatus, "Wird aufbereitet … / processing …"); }
    });
    progress.hidden = true;
    busy = false;
    fileInput.value = "";
    openEditor(res, "Upload fehlgeschlagen, bitte nochmal / upload failed, please retry");
  }

  /* Antwort von /api/prepare oder /api/library/…/prepare: Vorschau laden, Editor zeigen. */
  function openEditor(res, failText) {
    if (res.status !== 200 || !res.json || !res.json.ok) {
      status(pickStatus, (res.json && res.json.error) || failText, true);
      return;
    }
    const w = res.json;
    const pic = new Image();
    pic.onload = () => {
      work = w;
      img = pic;
      status(pickStatus, "");
      $("step-pick").hidden = true;
      $("step-place").hidden = false;
      $("public-row").hidden = work.library; // steht schon in der Bibliothek
      copiesInput.max = work.max_copies;
      setCopies(copiesInput.value);
      st = { rot: 0, s: 1, ox: 0, oy: 0, bg: "#ffffff" };
      markSwatch();
      resize();
      fill();
      $("step-place").scrollIntoView({ behavior: "smooth", block: "start" });
    };
    pic.onerror = () => status(pickStatus, "Vorschau konnte nicht geladen werden / preview failed", true);
    pic.src = w.preview;
  }

  /* Aus der Bibliothek: /?design=ID öffnet das Motiv im Editor, als wäre es hochgeladen worden. */
  async function chooseDesign(id) {
    busy = true;
    status(pickStatus, "Design wird geladen … / loading design …");
    const res = await post(`/api/library/${encodeURIComponent(id)}/prepare`, "{}");
    busy = false;
    openEditor(res, "Design konnte nicht geladen werden / could not load design");
  }

  fileInput.addEventListener("change", () => choose(fileInput.files[0]));
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
  drop.addEventListener("drop", (e) => { e.preventDefault(); choose(e.dataTransfer.files[0]); });

  function reset() {
    work = img = st = null;
    $("step-place").hidden = true;
    $("done").hidden = true;
    $("step-pick").hidden = false;
    status($("place-status"), "");
  }
  $("other").addEventListener("click", reset);
  $("again").addEventListener("click", () => {
    reset();
    nameInput.value = "";
    publicBox.checked = false;
    setSize("59");
    setCopies(1);
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  // ---------- Schritt 3: Größe und Anzahl ----------
  const sizeButtons = $("size").querySelectorAll("button");
  function setSize(v) {
    size = v;
    sizeButtons.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.size === v)));
    if (st) update(); // die Auflösung hängt an der Druckgröße
  }
  sizeButtons.forEach((b) => b.addEventListener("click", () => setSize(b.dataset.size)));

  function setCopies(v) {
    copiesInput.value = Math.min(Number(copiesInput.max), Math.max(1, parseInt(v, 10) || 1));
  }
  $("less").addEventListener("click", () => setCopies(Number(copiesInput.value) - 1));
  $("more").addEventListener("click", () => setCopies(Number(copiesInput.value) + 1));
  copiesInput.addEventListener("change", () => setCopies(copiesInput.value));

  // ---------- Schritt 4: Name (verbindlich prüft der Server beim Abschicken) ----------
  nameInput.addEventListener("input", () => { nameStatus.textContent = ""; });
  nameInput.addEventListener("change", async () => {
    const name = nameInput.value.trim();
    if (!name) return;
    try {
      const r = await fetch("/api/status?name=" + encodeURIComponent(name));
      if (r.ok && nameInput.value.trim() === name) {
        nameStatus.textContent = `„${name}“ ist schon vergeben, bitte nimm einen anderen Namen. / already taken`;
      }
    } catch (_) { /* offline: dann meldet es das Abschicken */ }
  });

  /* Eigene Namen nur auf diesem Gerät merken, damit die Status-Seite sie ohne Tippen zeigt. */
  function remember(name) {
    try {
      const names = JSON.parse(localStorage.getItem("buttoc-names") || "[]").filter((n) => n !== name);
      localStorage.setItem("buttoc-names", JSON.stringify([name, ...names].slice(0, 20)));
    } catch (_) { /* Speicher gesperrt: Status geht auch per Eingabe */ }
  }

  // ---------- abschicken ----------
  async function send() {
    if (busy || !st) return;
    const placeStatus = $("place-status");
    const name = nameInput.value.trim();
    if (!name) { status(placeStatus, "Bitte einen Namen eingeben / please enter a name", true); nameInput.focus(); return; }
    busy = true;
    submitBtn.disabled = true;
    status(placeStatus, "Wird gesendet … / sending …");
    setCopies(copiesInput.value);
    const copies = Number(copiesInput.value);
    const res = await post("/api/submit", JSON.stringify({
      token: work.token, name, crop: crop(), rot: st.rot * 90, bg: st.bg,
      size, copies, public: publicBox.checked && !work.library,
    }));
    busy = false;
    update();
    if (res.status !== 200 || !res.json || !res.json.ok) {
      status(placeStatus, (res.json && res.json.error) || (res.status
        ? `Der Server hat nicht richtig geantwortet (Fehler ${res.status}), bitte gleich nochmal / server error, please retry`
        : "Keine Verbindung zum Server, bitte Internet prüfen und nochmal / no connection, please check and retry"), true);
      if (res.status === 409) nameInput.focus();
      if (res.status === 410) setTimeout(reset, 3000);
      return;
    }
    $("done-preview").src = snapshot();
    $("done-name").textContent = res.json.name;
    $("done-order").textContent = `${copies} × ${size === "25" ? "klein (25 mm)" : "groß (59 mm)"}`;
    $("done-status").href = "/status?name=" + encodeURIComponent(res.json.name);
    remember(res.json.name);
    $("step-place").hidden = true;
    $("done").hidden = false;
    $("done").focus();
    $("done").scrollIntoView({ behavior: "smooth", block: "start" });
  }
  submitBtn.addEventListener("click", send);

  // ---------- Spende: Kopierknöpfe, GiroCode am Rechner gleich offen ----------
  document.querySelectorAll(".copy[data-copy]").forEach((btn) => {
    const label = btn.textContent;
    btn.addEventListener("click", async () => {
      let ok = false;
      try { await navigator.clipboard.writeText(btn.dataset.copy); ok = true; } catch (e) { ok = false; }
      if (!ok) {  // ohne Zwischenablage-API: Text markieren, dann kann man ihn selbst kopieren
        const code = btn.parentElement.querySelector("code");
        const r = document.createRange(); r.selectNodeContents(code);
        const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
      }
      btn.textContent = ok ? "Kopiert ✓" : "Markiert";
      btn.classList.toggle("ok", ok);
      setTimeout(() => { btn.textContent = label; btn.classList.remove("ok"); }, 2000);
    });
  });
  if (window.matchMedia("(hover: hover) and (pointer: fine)").matches) $("girocode").open = true;
  nameInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); send(); } });

  /* Kleine Button-Vorschau (Ø 70 = Perforation) ohne Ringe, für die Bestätigung. */
  function snapshot() {
    const n = 240, c = document.createElement("canvas");
    c.width = c.height = n;
    const x = c.getContext("2d"), k = n / (D() * CUT / BLEED);
    x.beginPath();
    x.arc(n / 2, n / 2, n / 2, 0, Math.PI * 2);
    x.clip();
    x.fillStyle = showsBg() ? st.bg : "#0b2208";
    x.fillRect(0, 0, n, n);
    x.translate(n / 2, n / 2);
    x.scale(k, k);
    x.translate(-S / 2, -S / 2);
    drawImage(x);
    return c.toDataURL("image/png");
  }

  const design = new URLSearchParams(location.search).get("design");
  if (design) {
    history.replaceState(null, "", "/"); // Neuladen soll nicht wieder dasselbe Design öffnen
    chooseDesign(design);
  }

  let rz = 0;
  window.addEventListener("resize", () => { cancelAnimationFrame(rz); rz = requestAnimationFrame(() => { if (st) resize(); }); });
})();
