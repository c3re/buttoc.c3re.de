"""Trainiert den Hate-Symbol-Detektor für buttoc und exportiert ihn nach models/hate-symbols.onnx.

Datensatz: Roboflow Universe „hate symbol“ von SeraCV, Version 3, CC BY 4.0
(https://universe.roboflow.com/seracv/hate-symbol/dataset/3), Format „YOLOv11“.
Trainiert wird auf allen Klassen, auch „Antifa“; die App verwirft diese Klasse (Vorgabe c3RE: bleibt
erlaubt, app/detect.py IGNORED). Danach immer wie in der App prüfen (eval_onnx.py) und erst dann nach
models/ kopieren und committen – Messwerte in models/README.md nachtragen.

    uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python ultralytics onnx onnxslim onnxruntime
    .venv/bin/python -I train.py data/hate-symbol-v3 --model yolo11n.pt --epochs 20 --out runs/neu.onnx
    .venv/bin/python -I eval_onnx.py data/hate-symbol-v3 --split test --model runs/neu.onnx
    # Datensatz-ZIP vorher nach data/hate-symbol-v3 entpacken; data/, runs/, .venv sind git-ignoriert
"""

import argparse
import shutil
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent

# Trainiert wird auf ALLEN Klassen des Datensatzes, auch „Antifa“: das Modell lernt so, Antifa-Logos von
# anderen Zeichen zu unterscheiden, und die App verwirft die Klasse (app/detect.py IGNORED).
# Früher wurde Antifa hier herausgefiltert und umnummeriert – mit einem Symlink auf den Bilderordner. Ultralytics
# löst den Symlink auf und liest dann die ORIGINAL-Labels: das Modell trug verschobene Namen (Antifa hieß
# „black_sun“) und die letzte Klasse fehlte. Deshalb: keine Umnummerierung, keine Symlinks.


def prepare(src: Path, dst: Path) -> list[str]:
    """Schreibt nur eine data.yaml mit absolutem Pfad auf den unveränderten Datensatz."""
    cfg = yaml.safe_load((src / "data.yaml").read_text())
    names = cfg["names"]
    names = [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "data.yaml").write_text(yaml.safe_dump({
        "path": str(src), "train": "train/images", "val": "valid/images", "test": "test/images",
        "nc": len(names), "names": names,
    }, allow_unicode=True))
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("--model", default="yolo11s.pt")
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default="mps")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", type=Path, default=REPO / "models" / "hate-symbols.onnx")
    args = ap.parse_args()

    from ultralytics import YOLO
    from ultralytics.utils import events as yolo_events

    # ultralytics schickt sonst Nutzungsdaten an Google Analytics (Einstellung „sync“). Nur für diesen Lauf aus,
    # ohne die Nutzereinstellung (~/Library/Application Support/Ultralytics/settings.json) zu ändern.
    yolo_events.events.enabled = False

    prepared = HERE / "data" / "prepared"
    names = prepare(args.data.resolve(), prepared)
    print("Klassen:", names)

    model = YOLO(args.model)
    # ultralytics schaltet auf MPS die Dataloader-Prozesse ab (workers=0); hier ist aber das Laden
    # und Augmentieren der Engpass, nicht die GPU -> wieder einschalten.
    model.add_callback("on_pretrain_routine_start", lambda tr: setattr(tr.args, "workers", args.workers))
    model.train(data=str(prepared / "data.yaml"), epochs=args.epochs, imgsz=args.imgsz, device=args.device,
                patience=15, batch=16, workers=args.workers, project=str(HERE / "runs"), name="hate", exist_ok=True,
                fliplr=0.0,  # gespiegelte Hakenkreuze/Runen sind andere Zeichen – nicht spiegeln
                plots=True)
    best = YOLO(str(HERE / "runs" / "hate" / "weights" / "best.pt"))
    for split in ("val", "test"):
        m = best.val(data=str(prepared / "data.yaml"), split=split, imgsz=args.imgsz, device=args.device,
                     project=str(HERE / "runs"), name=f"eval-{split}", exist_ok=True)
        print(f"[{split}] mAP50={m.box.map50:.3f} mAP50-95={m.box.map:.3f} P={m.box.mp:.3f} R={m.box.mr:.3f}")
        for i, c in enumerate(m.box.ap_class_index):  # ap50 ist nach ap_class_index sortiert, nicht nach names
            print(f"   {names[int(c)]:18s} AP50={m.box.ap50[i]:.3f}")
    # Export auf der CPU: MPS stürzte hier einmal ab (MTLCompilerService weg)
    onnx_path = Path(best.export(format="onnx", imgsz=args.imgsz, opset=17, simplify=True, dynamic=False, device="cpu"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(onnx_path, args.out)
    print("exportiert:", args.out, args.out.stat().st_size // 1024, "KB")
    print("Jetzt wie in der App prüfen: .venv/bin/python -I eval_onnx.py", args.data, "--split test --model", args.out)


if __name__ == "__main__":
    main()
