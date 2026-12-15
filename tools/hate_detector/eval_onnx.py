"""Prüft das exportierte ONNX-Modell genau so, wie die App es benutzt (app.detect.Detector).

Bildweise Auswertung auf dem Test-/Val-Split: Treffer = vorhergesagte Klassen ∩ echte Klassen,
verglichen **nach Namen** gegen die Labels des Original-Datensatzes (data/hate-symbol-v3). Damit fallen
Fehler in Vorverarbeitung oder bei den Klassennamen auf, die die ultralytics-Metriken nicht sehen
(15.12.2026: so wurde entdeckt, dass das erste Modell verschobene Namen trug und Antifa gemeldet hätte).
Klassen in detect.IGNORED (Antifa) zählen nicht als Symbol: Bilder nur mit Antifa dürfen nicht markiert werden.

    .venv/bin/python -I eval_onnx.py data/hate-symbol-v3 [--split test] [--conf 0.35]
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

import yaml
from PIL import Image

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))

from app import detect  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("--split", default="test")
    ap.add_argument("--conf", type=float, default=detect.CONF)
    ap.add_argument("--model", type=Path, default=detect.DEFAULT_MODEL)
    args = ap.parse_args()
    detect.CONF = args.conf

    names = yaml.safe_load((args.data / "data.yaml").read_text())["names"]
    if isinstance(names, dict):
        names = [names[i] for i in sorted(names)]
    det = detect.Detector(args.model)
    assert det.enabled, "Modell nicht geladen"
    unknown = set(det.names) - set(names)
    assert not unknown, f"Modell kennt Klassen, die der Datensatz nicht hat: {unknown}"
    print("Modellklassen:", ", ".join(det.names))
    missing = [n for n in names if n not in det.names and n.lower() not in detect.IGNORED]
    if missing:
        print("Fehlen im Modell:", ", ".join(missing))

    split = {"val": "valid"}.get(args.split, args.split)
    tp, fp, fn = Counter(), Counter(), Counter()
    imgs_with = imgs_hit = imgs_empty = imgs_empty_fp = 0
    for img_path in sorted((args.data / split / "images").iterdir()):
        lab = args.data / split / "labels" / (img_path.stem + ".txt")
        truth = {names[int(line.split()[0])] for line in lab.read_text().splitlines() if line.strip()} if lab.exists() else set()
        truth = {t for t in truth if t.lower() not in detect.IGNORED}
        with Image.open(img_path) as im:
            found = {d["label"] for d in detect.postprocess(_raw(det, im), det.names, conf=args.conf)}
        for c in truth & found:
            tp[c] += 1
        for c in found - truth:
            fp[c] += 1
        for c in truth - found:
            fn[c] += 1
        if truth:
            imgs_with += 1
            imgs_hit += bool(truth & found)
        else:
            imgs_empty += 1
            imgs_empty_fp += bool(found)

    print(f"Split {split}, Schwelle {args.conf}")
    print(f"Bilder mit Symbol: {imgs_with}, davon erkannt (mind. eine richtige Klasse): {imgs_hit} "
          f"({imgs_hit / max(1, imgs_with):.0%})")
    print(f"Bilder ohne Symbol (z. B. nur Antifa): {imgs_empty}, davon fälschlich markiert: {imgs_empty_fp}")
    for c in names:
        if c.lower() in detect.IGNORED:
            continue
        if tp[c] + fn[c] + fp[c]:
            r = tp[c] / max(1, tp[c] + fn[c])
            print(f"  {c:18s} erkannt {tp[c]:3d}/{tp[c] + fn[c]:3d} ({r:.0%})  Fehlalarme {fp[c]}")


def _raw(det, im):
    import numpy as np

    x = im.convert("RGB").resize((det._size, det._size), Image.Resampling.BILINEAR)
    arr = np.asarray(x, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    return det._session.run(None, {det._input: arr})[0]


if __name__ == "__main__":
    main()
