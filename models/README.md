# Hate-Symbol-Modell

`hate-symbols.onnx` – YOLO11n (Ultralytics), Eingabe 640×640 RGB, läuft in der App über onnxruntime
(`app/detect.py`). Fehlt die Datei, startet die App ohne Prüfung (Admin zeigt „Prüfung aus“).

- **Daten:** Roboflow Universe, [„hate symbol“ von SeraCV](https://universe.roboflow.com/seracv/hate-symbol),
  Version 3, Lizenz **CC BY 4.0**. Der Datensatz liegt nicht im Repo.
- **Klassen:** black_sun, broken_sun_cross, celtic_cross, doppelsiegrune, happy_merchant, isis, siegrune,
  ss_skull, swastika, wolfsangel. Die Klasse „Antifa“ des Datensatzes ist bewusst entfernt (Vorgabe c3RE).
- **Training:** `tools/hate_detector/train.py` (eigene venv mit ultralytics/torch), Prüfung des exportierten
  Modells genau wie in der App: `tools/hate_detector/eval_onnx.py`.
- **Lizenz-Hinweis:** Ultralytics YOLO steht unter AGPL-3.0; ein damit trainiertes Modell fällt nach
  Auffassung von Ultralytics ebenfalls darunter. Für dieses öffentliche Repo passt das.

Treffer sind nur ein Hinweis für die Crew. Entschieden wird im Admin, gedruckt wird nur Freigegebenes.

## Messwerte

Folgen mit dem ersten trainierten Modell.
