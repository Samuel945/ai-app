import os
import csv
import json
import shutil
import random
from pathlib import Path
from collections import defaultdict

# =========================
# 1. 路径配置
# =========================
DEFECT_DIR = r"E:\defect_project\defect_dataset"
CROP_DIR = os.path.join(DEFECT_DIR, "images_raw")
RESULT_JSONL = os.path.join(DEFECT_DIR, "rule_result", "crop_results.jsonl")
SUMMARY_CSV = os.path.join(DEFECT_DIR, "rule_result", "summary.csv")

OUT_ROOT = r"E:\defect_project\cls_dataset"

TRAIN_RATIO = 0.8
VAL_RATIO = 0.1
TEST_RATIO = 0.1
RANDOM_SEED = 42

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

# 分类名：YOLOv8 分类模型会识别这两个类
CLASS_MAP = {
    "OK": "OK",
    "NG": "crack"
}

SPLITS = ["train", "val", "test"]
CLASSES = ["OK", "crack"]

def ensure_dirs():
    for split in SPLITS:
        for cls in CLASSES:
            os.makedirs(os.path.join(OUT_ROOT, split, cls), exist_ok=True)

def load_crop_results(jsonl_path):
    """
    从 05 的 crop_results.jsonl 中读取：
    crop_name -> {source_image, roi_name, result}
    """
    records = []
    if not os.path.exists(jsonl_path):
        raise FileNotFoundError(f"找不到结果文件: {jsonl_path}")

    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                crop_name = obj.get("crop_name", "").strip()
                source_image = obj.get("source_image", "").strip()
                roi_name = obj.get("roi_name", "").strip()
                result = obj.get("result", "").strip().upper()
                if crop_name and source_image and roi_name and result in ("OK", "NG"):
                    records.append({
                        "crop_name": crop_name,
                        "source_image": source_image,
                        "roi_name": roi_name,
                        "result": result,
                        "cls_name": CLASS_MAP[result]
                    })
            except Exception:
                continue
    return records

def group_by_source_image(records):
    """
    同一张原图的 4 个 ROI 不能拆到不同集合里，避免数据泄漏。
    """
    groups = defaultdict(list)
    for r in records:
        groups[r["source_image"]].append(r)
    return groups

def split_source_images(source_images):
    """
    按 source_image 分组切分 train/val/test
    """
    source_images = list(source_images)
    random.shuffle(source_images)

    n = len(source_images)
    n_train = int(n * TRAIN_RATIO)
    n_val = int(n * VAL_RATIO)

    train_sources = source_images[:n_train]
    val_sources = source_images[n_train:n_train + n_val]
    test_sources = source_images[n_train + n_val:]

    return train_sources, val_sources, test_sources

def copy_record(record, split_name):
    crop_name = record["crop_name"]
    src_path = os.path.join(CROP_DIR, crop_name)
    if not os.path.exists(src_path):
        print(f"[跳过] 找不到裁剪图: {crop_name}")
        return False

    cls_name = record["cls_name"]
    dst_path = os.path.join(OUT_ROOT, split_name, cls_name, crop_name)
    shutil.copy2(src_path, dst_path)
    return True

def write_dataset_summary(stats):
    summary_path = os.path.join(OUT_ROOT, "dataset_summary.csv")
    with open(summary_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["split", "class", "count"])
        for split in SPLITS:
            for cls in CLASSES:
                writer.writerow([split, cls, stats[split][cls]])
    return summary_path

def write_readme():
    readme_path = os.path.join(OUT_ROOT, "README.txt")
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write("YOLOv8 classification dataset\n")
        f.write("class 0: OK\n")
        f.write("class 1: crack\n")
        f.write("\nDirectory structure:\n")
        f.write("train/OK\ntrain/crack\n")
        f.write("val/OK\nval/crack\n")
        f.write("test/OK\ntest/crack\n")
    return readme_path

def main():
    random.seed(RANDOM_SEED)
    ensure_dirs()

    records = load_crop_results(RESULT_JSONL)
    if not records:
        raise RuntimeError("没有读取到任何裁剪结果，请先运行 04 和 05。")

    # 按 source_image 分组
    groups = group_by_source_image(records)
    source_images = list(groups.keys())

    if not source_images:
        raise RuntimeError("没有找到 source_image 分组数据。")

    train_sources, val_sources, test_sources = split_source_images(source_images)

    split_map = {}
    for s in train_sources:
        split_map[s] = "train"
    for s in val_sources:
        split_map[s] = "val"
    for s in test_sources:
        split_map[s] = "test"

    # 复制文件并统计
    stats = {
        "train": {"OK": 0, "crack": 0},
        "val": {"OK": 0, "crack": 0},
        "test": {"OK": 0, "crack": 0},
    }

    total = 0
    copied = 0

    for source_image, recs in groups.items():
        split_name = split_map[source_image]
        for record in recs:
            total += 1
            if copy_record(record, split_name):
                copied += 1
                stats[split_name][record["cls_name"]] += 1

    summary_csv = write_dataset_summary(stats)
    readme_path = write_readme()

    print("\n===== 06 完成 =====")
    print(f"总样本记录数: {total}")
    print(f"成功复制数: {copied}")
    print(f"输出目录: {OUT_ROOT}")
    print("\n数据分布：")
    for split in SPLITS:
        print(f"  {split}: OK={stats[split]['OK']}, crack={stats[split]['crack']}")
    print(f"\n统计表: {summary_csv}")
    print(f"说明文件: {readme_path}")

if __name__ == "__main__":
    main()