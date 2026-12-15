# Hate-Symbol-Modell

`hate-symbols.onnx` – YOLO11n (Ultralytics), Eingabe 640×640 RGB, läuft in der App über onnxruntime
(`app/detect.py`). Fehlt die Datei, startet die App ohne Prüfung (Admin zeigt „Prüfung aus“).

- **Daten:** Roboflow Universe, [„hate symbol“ von SeraCV](https://universe.roboflow.com/seracv/hate-symbol),
  Version 3, Lizenz **CC BY 4.0**. Der Datensatz liegt nicht im Repo.
- **Klassen:** alle 11 des Datensatzes – Antifa, black_sun, broken_sun_cross, celtic_cross, doppelsiegrune,
  happy_merchant, isis, siegrune, ss_skull, swastika, wolfsangel. **Antifa** wird mitgelernt (damit das Modell
  Antifa-Logos von anderen Zeichen unterscheidet), aber in der App verworfen (`app/detect.py` IGNORED,
  Vorgabe c3RE: bleibt erlaubt).
- **Training:** `tools/hate_detector/train.py` (eigene venv mit ultralytics/torch), Prüfung des exportierten
  Modells genau wie in der App: `tools/hate_detector/eval_onnx.py`.
- **Lizenz-Hinweis:** Ultralytics YOLO steht unter AGPL-3.0; ein damit trainiertes Modell fällt nach
  Auffassung von Ultralytics ebenfalls darunter. Für dieses öffentliche Repo passt das.

Treffer sind nur ein Hinweis für die Crew. Entschieden wird im Admin, gedruckt wird nur Freigegebenes.

## Messwerte (aktuelles Modell, 15.12.2026)

YOLO11n, 20 Epochen, gemessen mit `tools/hate_detector/eval_onnx.py` – also genau wie in der App
(ONNX, 640×640, Schwelle 0,35), bildweise gegen die Original-Labels. In Klammern das erste Modell
(10 Klassen, ohne wolfsangel), das bis zum Tausch live war:

| Split | Bilder mit Symbol erkannt | Bilder nur mit Antifa fälschlich markiert |
|---|---|---|
| test (159 Bilder) | 129 / 142, 91 % (89 %) | 1 / 17 (1) |
| valid (187 Bilder) | 140 / 156, 90 % (87 %) | 0 / 31 (0) |

Je Klasse (test): ss_skull 51/53, happy_merchant 15/16, black_sun 28/32, wolfsangel 5/6 (vorher 0/6),
celtic_cross 8/11, doppelsiegrune 26/34, siegrune 19/25, broken_sun_cross 3/4, **swastika 19/26 (vorher 22/26)**.
ultralytics-mAP50 (test): 0,902. `isis` kommt in test/valid nicht vor und ist daher ungemessen.

**Abwägung:** Das neue Modell erkennt Hakenkreuze schlechter (auch bei Schwelle 0,25: 20/26 statt 24/26),
dafür Wolfsangel, Schwarze Sonne und insgesamt mehr. Übernommen, weil jedes Motiv ohnehin durch die Freigabe
geht und ein Hakenkreuz dort sofort auffällt – die Erkennung hilft vor allem bei weniger bekannten Zeichen.
Besser wäre ein längeres Training (mehr Epochen, `yolo11s`), wenn Zeit ist.

## Fehler beim ersten Training (15.12.2026)

`train.py` hatte Antifa herausgefiltert, die Labels umnummeriert und den Bilderordner per Symlink eingebunden.
Ultralytics löst den Symlink auf und liest die Labels neben den **Original**-Bildern – trainiert wurde also auf
der Original-Nummerierung, aber mit den verschobenen Namen (Antifa hieß „black_sun“, wolfsangel fehlte).
Die ultralytics-Metriken sahen trotzdem gut aus; erst `eval_onnx.py` über die App-Pipeline zeigte es. Das erste
ausgelieferte Modell bekam deshalb korrigierte Namen in den ONNX-Metadaten (Original 0–9); `train.py` trainiert
seitdem ohne Umnummerierung auf allen Klassen, daraus stammt das aktuelle Modell.
