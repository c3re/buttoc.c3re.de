# Hate-Symbol-Modell

`hate-symbols.onnx` – YOLO11n (Ultralytics), Eingabe 640×640 RGB, läuft in der App über onnxruntime
(`app/detect.py`). Fehlt die Datei, startet die App ohne Prüfung (Admin zeigt „Prüfung aus“).

- **Daten:** Roboflow Universe, [„hate symbol“ von SeraCV](https://universe.roboflow.com/seracv/hate-symbol),
  Version 3, Lizenz **CC BY 4.0**. Der Datensatz liegt nicht im Repo.
- **Klassen (aktuelles Modell, 15.12.2026):** Antifa, black_sun, broken_sun_cross, celtic_cross, doppelsiegrune,
  happy_merchant, isis, siegrune, ss_skull, swastika. **Antifa** wird mitgelernt, aber in der App verworfen
  (`app/detect.py` IGNORED, Vorgabe c3RE: bleibt erlaubt). **wolfsangel fehlt** in diesem Modell (Trainingsfehler,
  siehe unten); ein Modell mit allen 11 Klassen ist in Arbeit.
- **Training:** `tools/hate_detector/train.py` (eigene venv mit ultralytics/torch), Prüfung des exportierten
  Modells genau wie in der App: `tools/hate_detector/eval_onnx.py`.
- **Lizenz-Hinweis:** Ultralytics YOLO steht unter AGPL-3.0; ein damit trainiertes Modell fällt nach
  Auffassung von Ultralytics ebenfalls darunter. Für dieses öffentliche Repo passt das.

Treffer sind nur ein Hinweis für die Crew. Entschieden wird im Admin, gedruckt wird nur Freigegebenes.

## Messwerte (aktuelles Modell)

YOLO11n, 20 Epochen, gemessen mit `tools/hate_detector/eval_onnx.py` – also genau wie in der App
(ONNX, 640×640, Schwelle 0,35), bildweise gegen die Original-Labels:

| Split | Bilder mit Symbol erkannt | Bilder nur mit Antifa fälschlich markiert |
|---|---|---|
| test (159 Bilder) | 126 / 142 (89 %) | 1 / 17 |
| valid (187 Bilder) | 136 / 156 (87 %) | 0 / 31 |

Je Klasse (test): ss_skull 53/53, happy_merchant 15/16, swastika 22/26, celtic_cross 9/11, black_sun 26/32,
siegrune 19/25, doppelsiegrune 25/34, broken_sun_cross 2/4, wolfsangel 0/6 (fehlt). ultralytics-mAP50 (test): 0,890.

## Fehler beim ersten Training (15.12.2026)

`train.py` hatte Antifa herausgefiltert, die Labels umnummeriert und den Bilderordner per Symlink eingebunden.
Ultralytics löst den Symlink auf und liest die Labels neben den **Original**-Bildern – trainiert wurde also auf
der Original-Nummerierung, aber mit den verschobenen Namen (Antifa hieß „black_sun“, wolfsangel fehlte).
Die ultralytics-Metriken sahen trotzdem gut aus; erst `eval_onnx.py` über die App-Pipeline zeigte es. Für das
ausgelieferte Modell wurden die Namen in den ONNX-Metadaten auf die tatsächlich gelernten Klassen gesetzt
(Original 0–9). `train.py` trainiert inzwischen ohne Umnummerierung auf allen Klassen.
