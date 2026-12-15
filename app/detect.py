"""Lokale Erkennung von Hate-Symbolen (YOLO-Modell als ONNX, läuft im Container, nichts geht nach außen).

Modell: models/hate-symbols.onnx, trainiert mit tools/hate_detector/train.py auf dem Roboflow-Datensatz
„hate symbol“ (SeraCV, CC BY 4.0). Treffer werden nur markiert, nie automatisch gelöscht:
Die Crew gibt jedes Motiv vor dem Druck frei.
"""

import ast
import logging
import os
import threading
from pathlib import Path

import numpy as np
from PIL import Image

log = logging.getLogger("buttoc.detect")

# onnxruntime (ab 1.2x) enthält Microsofts 1DS-Telemetrie (mobile.events.data.microsoft.com). Vorgabe c3RE:
# nichts nach außen. Die Variable muss gesetzt sein, BEVOR onnxruntime geladen wird (Import erst in _load);
# das Dockerfile setzt sie zusätzlich. Bewusst erzwungen, nicht setdefault.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"

DEFAULT_MODEL = Path(__file__).resolve().parent.parent / "models" / "hate-symbols.onnx"
IGNORED = {"antifa"}  # Vorgabe c3RE: bleibt erlaubt
CONF = float(os.environ.get("DETECT_CONF", "0.35"))
IOU = 0.5


def postprocess(output: np.ndarray, names: list[str], conf: float = CONF) -> list[dict]:
    """YOLOv8/11-Ausgabe [1, 4+nc, N] -> [{label, score}], je Klasse nur der beste Treffer nach NMS."""
    pred = np.asarray(output)[0].T  # N × (4+nc)
    if pred.size == 0:
        return []
    boxes, scores = pred[:, :4], pred[:, 4:]
    cls = scores.argmax(1)
    best = scores[np.arange(len(scores)), cls]
    keep = best >= conf
    boxes, cls, best = boxes[keep], cls[keep], best[keep]
    found: dict[str, float] = {}
    for c in np.unique(cls):
        label = names[c] if c < len(names) else str(c)
        if label.lower() in IGNORED:
            continue
        idx = np.where(cls == c)[0]
        kept = _nms(boxes[idx], best[idx])
        if kept:
            found[label] = max(found.get(label, 0.0), float(best[idx][kept].max()))
    return [{"label": k, "score": round(v, 3)} for k, v in sorted(found.items(), key=lambda kv: -kv[1])]


def _nms(boxes: np.ndarray, scores: np.ndarray, iou: float = IOU) -> list[int]:
    x1, y1 = boxes[:, 0] - boxes[:, 2] / 2, boxes[:, 1] - boxes[:, 3] / 2
    x2, y2 = boxes[:, 0] + boxes[:, 2] / 2, boxes[:, 1] + boxes[:, 3] / 2
    area = np.maximum(0, x2 - x1) * np.maximum(0, y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1, yy1 = np.maximum(x1[i], x1[order[1:]]), np.maximum(y1[i], y1[order[1:]])
        xx2, yy2 = np.minimum(x2[i], x2[order[1:]]), np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        ov = inter / (area[i] + area[order[1:]] - inter + 1e-9)
        order = order[1:][ov < iou]
    return keep


class Detector:
    def __init__(self, model_path: Path | None = DEFAULT_MODEL):
        self.enabled = bool(model_path) and Path(model_path).is_file()
        self.names: list[str] = []
        self._session = None
        self._lock = threading.Lock()
        self._path = model_path
        if self.enabled:
            try:
                self._load()
            except Exception:
                log.exception("Erkennungsmodell konnte nicht geladen werden – Prüfung aus")
                self.enabled = False

    def _load(self):
        import onnxruntime as ort

        ort.disable_telemetry_events()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(os.environ.get("DETECT_THREADS", "2"))
        opts.inter_op_num_threads = 1
        self._session = ort.InferenceSession(str(self._path), opts, providers=["CPUExecutionProvider"])
        meta = self._session.get_modelmeta().custom_metadata_map
        names = ast.literal_eval(meta.get("names", "{}"))
        self.names = [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)
        inp = self._session.get_inputs()[0]
        self._input = inp.name
        self._size = int(inp.shape[2]) if isinstance(inp.shape[2], int) else 640
        log.info("Erkennung aktiv: %d Klassen (%s)", len(self.names), ", ".join(self.names))

    def detect(self, square: Image.Image) -> list[dict]:
        """Bild (quadratisch, wird gestreckt wie im Training) -> Treffer."""
        if not self.enabled:
            return []
        x = square.convert("RGB").resize((self._size, self._size), Image.Resampling.BILINEAR)
        arr = np.asarray(x, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        with self._lock:  # Session ist thread-sicher, aber so bleibt der Speicher klein
            out = self._session.run(None, {self._input: arr})[0]
        return postprocess(out, self.names)
