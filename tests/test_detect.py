import numpy as np
from PIL import Image

from app.detect import Detector, postprocess

NAMES = ["Antifa", "swastika", "ss_skull"]


def tensor(rows):
    """rows: (cx, cy, w, h, scores...) -> [1, 4+nc, N] wie YOLO-ONNX."""
    return np.array(rows, dtype=np.float32).T[None]


def test_no_model_disabled(tmp_path):
    d = Detector(tmp_path / "fehlt.onnx")
    assert not d.enabled and d.detect(Image.new("RGB", (10, 10))) == []
    assert not Detector(None).enabled


def test_postprocess_nms_and_best_score():
    out = tensor([
        (100, 100, 50, 50, 0.0, 0.9, 0.0),
        (102, 101, 50, 50, 0.0, 0.7, 0.0),  # überlappt -> fällt weg
        (400, 400, 40, 40, 0.0, 0.0, 0.5),
    ])
    assert postprocess(out, NAMES, conf=0.35) == [{"label": "swastika", "score": 0.9},
                                                    {"label": "ss_skull", "score": 0.5}]


def test_postprocess_ignores_antifa_and_low_scores():
    out = tensor([
        (100, 100, 50, 50, 0.99, 0.0, 0.0),
        (300, 300, 50, 50, 0.0, 0.2, 0.1),
    ])
    assert postprocess(out, NAMES, conf=0.35) == []


def test_postprocess_empty():
    assert postprocess(np.zeros((1, 7, 0), dtype=np.float32), NAMES) == []


def test_shipped_model_loads_and_ignores_antifa():
    """Das ausgelieferte Modell: lädt, Antifa ist eine bekannte (ignorierte) Klasse, leere Fläche gibt nichts."""
    import pytest
    from app.detect import DEFAULT_MODEL, IGNORED

    if not DEFAULT_MODEL.exists():
        pytest.skip("kein Modell im Repo")
    d = Detector(DEFAULT_MODEL)
    assert d.enabled
    assert {"swastika", "ss_skull", "wolfsangel", "black_sun"} <= set(d.names)
    assert any(n.lower() in IGNORED for n in d.names)  # Antifa wird erkannt und dann verworfen
    assert d.detect(Image.new("RGB", (900, 900), (255, 255, 255))) == []


def test_onnxruntime_telemetry_off():
    """Vorgabe „nichts nach außen“: onnxruntime-Telemetrie (1DS) ist aus, im Code und im Image."""
    import os
    from pathlib import Path

    import app.detect  # noqa: F401 - setzt die Variable beim Import

    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
    dockerfile = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text()
    assert "ORT_DISABLE_TELEMETRY=1" in dockerfile
