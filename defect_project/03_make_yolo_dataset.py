import os
import random
import shutil
from pathlib import Path

# =========================
# 配置区
# =========================
IMAGE_DIR = r"E:\defect_project\datasets\images"
LABEL_DIR = r"E:\defect_project\roi_debug\yolo_labels"
OUT_ROOT = r"E:\defect_project\yolo_dataset"

TRAIN_RATIO = 0.8
VAL_RATIO = 0.1
TEST_RATIO = 0.1
RANDOM_SEED = 42

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

CLASS_NAMES = ["product", "LT_EAR", "LB_EAR", "RT_EAR", "RB_EAR"]

def ensure_dirs():
    for split in ["train", "val", "test"]:
        os.makedirs(os.path.join(OUT_ROOT, "images", split), exist_ok=True)
        os.makedirs(os.path.join(OUT_ROOT, "labels", split), exist_ok=True)

def write_yaml():
    yaml_path = os.path.join(OUT_ROOT, "data.yaml")
    out_root_unix = OUT_ROOT.replace(os.sep, "/")
    with open(yaml_path, "w", encoding="utf-8") as f:
        f.write(f"path: {out_root_unix}\n")
        f.write("train: images/train\n")
        f.write("val: images/val\n")
        f.write("test: images/test\n\n")
        f.write("names:\n")
        for i, name in enumerate(CLASS_NAMES):
            f.write(f"  {i}: {name}\n")
    return yaml_path

def main():
    random.seed(RANDOM_SEED)
    ensure_dirs()

    image_dir = Path(IMAGE_DIR)
    label_dir = Path(LABEL_DIR)

    imgs = [p for p in image_dir.rglob("*") if p.suffix.lower() in IMG_EXTS]
    if not imgs:
        raise RuntimeError(f"在图片目录没有找到图片: {IMAGE_DIR}")

    pairs = []
    for img_path in imgs:
        label_path = label_dir / f"{img_path.stem}.txt"
        if label_path.exists():
            pairs.append((img_path, label_path))
        else:
            print(f"[跳过] 没有对应标签: {img_path.name}")

    if not pairs:
        raise RuntimeError("没有找到任何图片-标签对，请先运行 01 和 02。")

    random.shuffle(pairs)
    n = len(pairs)
    n_train = int(n * TRAIN_RATIO)
    n_val = int(n * VAL_RATIO)

    train_pairs = pairs[:n_train]
    val_pairs = pairs[n_train:n_train + n_val]
    test_pairs = pairs[n_train + n_val:]

    def copy_pairs(split_name, pair_list):
        for img_path, label_path in pair_list:
            dst_img = Path(OUT_ROOT) / "images" / split_name / img_path.name
            dst_lbl = Path(OUT_ROOT) / "labels" / split_name / label_path.name
            shutil.copy2(img_path, dst_img)
            shutil.copy2(label_path, dst_lbl)

    copy_pairs("train", train_pairs)
    copy_pairs("val", val_pairs)
    copy_pairs("test", test_pairs)

    yaml_path = write_yaml()

    print("\n===== 03 完成 =====")
    print(f"总样本数: {n}")
    print(f"train: {len(train_pairs)}")
    print(f"val:   {len(val_pairs)}")
    print(f"test:  {len(test_pairs)}")
    print(f"输出目录: {OUT_ROOT}")
    print(f"data.yaml: {yaml_path}")

if __name__ == "__main__":
    main()