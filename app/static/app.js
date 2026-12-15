(() => {
  "use strict";
  const MAX_MB = 30;
  const $ = (id) => document.getElementById(id);
  const form = $("form"), nameInput = $("name"), fileInput = $("file"), drop = $("drop");
  const preview = $("preview"), dropText = $("drop-text"), fileInfo = $("file-info");
  const submit = $("submit"), progress = $("progress"), bar = $("bar"), status = $("status");
  const done = $("done"), doneName = $("done-name"), again = $("again"), dropTitle = $("drop-title");
  let previewUrl = null;
  let busy = false;

  const setStatus = (msg, isErr = false) => {
    status.textContent = msg;
    status.classList.toggle("err", isErr);
  };

  const fmtSize = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");

  function showFile(file) {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    preview.hidden = true;
    dropTitle.textContent = file ? "Anderes Bild wählen" : "Bild auswählen";
    if (!file) {
      drop.classList.remove("has-file");
      fileInfo.hidden = true;
      return;
    }
    drop.classList.add("has-file");
    fileInfo.hidden = false;
    fileInfo.textContent = `${file.name} · ${fmtSize(file.size)}`;
    // HEIC kann der Browser meist nicht anzeigen – dann eben nur Dateiname.
    previewUrl = URL.createObjectURL(file);
    preview.onload = () => { preview.hidden = false; };
    preview.onerror = () => { preview.hidden = true; };
    preview.src = previewUrl;
    setStatus("");
  }

  fileInput.addEventListener("change", () => showFile(fileInput.files[0]));

  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => {
    e.preventDefault(); drop.classList.add("over");
  }));
  ["dragleave", "dragend", "drop"].forEach((ev) => drop.addEventListener(ev, () => drop.classList.remove("over")));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    const files = e.dataTransfer && e.dataTransfer.files;
    if (files && files.length) {
      const dt = new DataTransfer();
      dt.items.add(files[0]);
      fileInput.files = dt.files;
      showFile(files[0]);
    }
  });
  // Seitenweit ablegen soll nicht die Datei im Browser öffnen
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (busy) return;
    const name = nameInput.value.trim();
    const file = fileInput.files[0];
    if (!name) { setStatus("Bitte einen Wunschnamen angeben / please enter a name", true); nameInput.focus(); return; }
    if (!file) { setStatus("Bitte eine Grafik auswählen / please choose an image", true); return; }
    if (file.size > MAX_MB * 1048576) { setStatus(`Datei zu groß (max. ${MAX_MB} MB) / file too large`, true); return; }

    const data = new FormData();
    data.append("name", name);
    data.append("file", file);

    busy = true;
    submit.disabled = true;
    progress.hidden = false;
    progress.classList.remove("busy");
    bar.style.width = "0";
    setStatus("Lade hoch … / uploading …");

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.setRequestHeader("Accept", "application/json");
    xhr.timeout = 600000; // volles Congress-WLAN: 30 MB können dauern
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) bar.style.width = Math.round((ev.loaded / ev.total) * 100) + "%";
    };
    xhr.upload.onload = () => {
      progress.classList.add("busy");
      setStatus("Wandle um … / converting …");
    };
    const finish = () => {
      busy = false;
      submit.disabled = false;
      progress.hidden = true;
      progress.classList.remove("busy");
    };
    xhr.onload = () => {
      finish();
      let res = null;
      try { res = JSON.parse(xhr.responseText); } catch (_) { /* z. B. Proxy-Fehlerseite */ }
      if (xhr.status === 200 && res && res.ok) {
        doneName.textContent = res.filename;
        form.hidden = true;
        done.hidden = false;
        done.focus();
        done.scrollIntoView({ behavior: "smooth", block: "start" });
      } else if (xhr.status === 413) {
        setStatus(`Datei zu groß (max. ${MAX_MB} MB) / file too large`, true);
      } else {
        setStatus((res && res.error) || `Fehler ${xhr.status} – bitte nochmal versuchen / please try again`, true);
      }
    };
    xhr.onerror = () => { finish(); setStatus("Keine Verbindung – bitte nochmal versuchen / connection failed, please retry", true); };
    xhr.ontimeout = () => { finish(); setStatus("Zeitüberschreitung – bitte nochmal versuchen / timed out, please retry", true); };
    xhr.send(data);
  });

  again.addEventListener("click", () => {
    form.reset();
    showFile(null);
    setStatus("");
    done.hidden = true;
    form.hidden = false;
    nameInput.focus();
  });
})();
