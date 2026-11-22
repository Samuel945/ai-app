import cv2
import json
import os
from pathlib import Path

# =========================
# 1. 路径配置
# =========================
INPUT_DIR = r"E:\defect_project\datasets\images"
EAR_JSON_DIR = r"E:\defect_project\roi_debug\ear_jsons"

OUT_DIR = r"E:\defect_project\defect_dataset"
CROP_DIR = os.path.join(OUT_DIR, "images_raw")
VIS_DIR = os.path.join(OUT_DIR, "crop_vis")
MANIFEST_PATH = os.path.join(OUT_DIR, "manifest.jsonl")

os.makedirs(CROP_DIR, exist_ok=True)
os.makedirs(VIS_DIR, exist_ok=True)

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

# =========================
# 2. 裁剪参数
# =========================
# 给 ROI 四周加一点边界，避免缺陷刚好贴边被裁掉
PAD_RATIO = 0.08   # 8% padding，可按需要改成 0.05 / 0.1

def clamp(v, lo, hi):
    return max(lo, min(v, hi))

def crop_with_padding(img, x, y, w, h, pad_ratio=0.08):
    img_h, img_w = img.shape[:2]

    pad_x = int(w * pad_ratio)
    pad_y = int(h * pad_ratio)

    x1 = clamp(x - pad_x, 0, img_w - 1)
    y1 = clamp(y - pad_y, 0, img_h - 1)
    x2 = clamp(x + w + pad_x, 0, img_w)
    y2 = clamp(y + h + pad_y, 0, img_h)

    if x2 <= x1 or y2 <= y1:
        return None, (x1, y1, x2, y2)

    crop = img[y1:y2, x1:x2].copy()
    return crop, (x1, y1, x2, y2)

def load_json(json_path):
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)

def process_one_json(json_path):
    data = load_json(json_path)

    image_path = data.get("image_path", "")
    image_name = data.get("image_name", Path(image_path).name)

    if not os.path.exists(image_path):
        print(f"[跳过] 原图不存在: {image_path}")
        return 0

    img = cv2.imread(image_path)
    if img is None:
        print(f"[跳过] 无法读取图片: {image_path}")
        return 0

    stem = Path(image_name).stem
    rois = data.get("rois", [])
    if not rois:
        print(f"[跳过] 没有 ROI: {json_path}")
        return 0

    vis = img.copy()
    saved_count = 0

    with open(MANIFEST_PATH, "a", encoding="utf-8") as mf:
        for roi in rois:
            name = roi["name"]
            x = int(roi["x"])
            y = int(roi["y"])
            w = int(roi["w"])
            h = int(roi["h"])

            crop, (x1, y1, x2, y2) = crop_with_padding(img, x, y, w, h, PAD_RATIO)
            if crop is None:
                print(f"[失败] 裁剪失败: {image_name} - {name}")
                continue

            crop_name = f"{stem}_{name}.jpg"
            crop_path = os.path.join(CROP_DIR, crop_name)
            cv2.imwrite(crop_path, crop)

            # 记录 manifest，后面你做标注/训练时很有用
            record = {
                "source_image": image_name,
                "source_path": image_path,
                "roi_name": name,
                "roi_bbox": {"x": x, "y": y, "w": w, "h": h},
                "crop_bbox_with_pad": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                "crop_path": crop_path
            }
            mf.write(json.dumps(record, ensure_ascii=False) + "\n")

            # 可视化：在原图上画出 ROI 框
            cv2.rectangle(vis, (x, y), (x + w, y + h), (0, 0, 255), 2)
            cv2.putText(
                vis,
                name,
                (x, max(20, y - 5)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 0, 255),
                2,
                cv2.LINE_AA
            )

            saved_count += 1

    # 保存检查图
    vis_path = os.path.join(VIS_DIR, f"{stem}_roi_vis.jpg")
    cv2.imwrite(vis_path, vis)

    print(f"[OK] {image_name} -> 裁剪 {saved_count} 个 ROI")
    return saved_count

def main():
    json_dir = Path(EAR_JSON_DIR)
    if not json_dir.exists():
        raise FileNotFoundError(f"ROI JSON 目录不存在: {EAR_JSON_DIR}")

    json_files = sorted([p for p in json_dir.glob("*.json")])
    if not json_files:
        raise RuntimeError(f"没有找到任何 ROI JSON: {EAR_JSON_DIR}")

    # 清空旧 manifest，避免重复追加
    if os.path.exists(MANIFEST_PATH):
        os.remove(MANIFEST_PATH)

    total = 0
    for json_path in json_files:
        try:
            total += process_one_json(json_path)
        except Exception as e:
            print(f"[异常] {json_path.name}: {e}")

    print("\n===== 04 完成 =====")
    print(f"总裁剪 ROI 数量: {total}")
    print(f"裁剪图输出: {CROP_DIR}")
    print(f"可视化输出: {VIS_DIR}")
    print(f"清单文件: {MANIFEST_PATH}")

if __name__ == "__main__":
    main()