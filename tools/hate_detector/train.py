"""Trainiert den Hate-Symbol-Detektor für buttoc und exportiert ihn nach models/hate-symbols.onnx.

Datensatz: Roboflow Universe „hate symbol“ von SeraCV, Version 3, CC BY 4.0
(https://universe.roboflow.com/seracv/hate-symbol/dataset/3), Format „YOLOv11“.
Die Klasse „Antifa“ wird entfernt (Vorgabe c3RE: bleibt erlaubt); Bilder, die nur sie zeigen,
bleiben als Hintergrundbilder im Training.

    uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python ultralytics onnx onnxslim onnxruntime
    .venv/bin/python train.py data/hate-symbol-v3            # ZIP vorher dorthin entpacken
"""

import argparse
import shutil
from pathlib import Path

import yaml

DROP = {"Antifa"}
HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent


def prepare(src: Path, dst: Path) -> list[str]:
    cfg = yaml.safe_load((src / "data.yaml").read_text())
    names = list(cfg["names"])
    keep = [n for n in names if n not in DROP]
    remap = {i: keep.index(n) for i, n in enumerate(names) if n not in DROP}
    if dst.exists():
        shutil.rmtree(dst)
    for split in ("train", "valid", "test"):
        (dst / split / "labels").mkdir(parents=True)
        (dst / split / "images").symlink_to((src / split / "images").resolve())
        for lab in (src / split / "labels").glob("*.txt"):
            lines = []
            for line in lab.read_text().splitlines():
                parts = line.split()
                if parts and int(parts[0]) in remap:
                    lines.append(" ".join([str(remap[int(parts[0])])] + parts[1:]))
            (dst / split / "labels" / lab.name).write_text("\n".join(lines) + ("\n" if lines else ""))
    (dst / "data.yaml").write_text(yaml.safe_dump({
        "path": str(dst), "train": "train/images", "val": "valid/images", "test": "test/images",
        "nc": len(keep), "names": keep,
    }, allow_unicode=True))
    return keep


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
        for i, n in enumerate(names):
            if i < len(m.box.ap50):
                print(f"   {n:18s} AP50={m.box.ap50[i]:.3f}")
    onnx_path = Path(best.export(format="onnx", imgsz=args.imgsz, opset=17, simplify=True, dynamic=False))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(onnx_path, args.out)
    print("exportiert:", args.out, args.out.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
