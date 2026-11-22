import cv2
import json
import os
from pathlib import Path

# =========================
# 1. 路径配置
# =========================
INPUT_DIR = r"E:\defect_project\datasets\images"
PRODUCT_JSON_DIR = r"E:\defect_project\roi_debug\product_jsons"

OUT_DIR = r"E:\defect_project\roi_debug"
EAR_JSON_DIR = os.path.join(OUT_DIR, "ear_jsons")
VIS_DIR = os.path.join(OUT_DIR, "ear_vis")
YOLO_LABEL_DIR = os.path.join(OUT_DIR, "yolo_labels")

os.makedirs(EAR_JSON_DIR, exist_ok=True)
os.makedirs(VIS_DIR, exist_ok=True)
os.makedirs(YOLO_LABEL_DIR, exist_ok=True)

# =========================
# 2. 类别定义
# =========================
CLASS_NAMES = ["product", "LT_EAR", "LB_EAR", "RT_EAR", "RB_EAR"]
CLASS_TO_ID = {name: i for i, name in enumerate(CLASS_NAMES)}

# =========================
# 3. 关键参数：改成“比例”
# =========================
# 这些值不是绝对值，是相对产品框的比例
TOP_SHIFT_RATIO = 0.20      # 上边两个框往下移动的比例
BOTTOM_SHIFT_RATIO = 0.03    # 下边两个框往上留一点
LEFT_SHIFT_RATIO = 0.05      # 左边框往右一点
RIGHT_SHIFT_RATIO = 0.01     # 右边框往左一点
OUTER_GAP_RATIO = 0.00       # 离产品边缘的外扩比例

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

def clamp_box(x1, y1, bw, bh, max_w, max_h):
    x1 = int(round(x1))
    y1 = int(round(y1))
    bw = int(round(bw))
    bh = int(round(bh))

    if x1 < 0:
        x1 = 0
    if y1 < 0:
        y1 = 0

    if x1 + bw > max_w:
        bw = max_w - x1
    if y1 + bh > max_h:
        bh = max_h - y1

    bw = max(1, bw)
    bh = max(1, bh)
    return x1, y1, bw, bh

def xywh_to_yolo(x, y, w, h, img_w, img_h):
    xc = (x + w / 2.0) / img_w
    yc = (y + h / 2.0) / img_h
    nw = w / img_w
    nh = h / img_h
    return xc, yc, nw, nh

def load_product_json(stem):
    json_path = os.path.join(PRODUCT_JSON_DIR, f"{stem}.json")
    if not os.path.exists(json_path):
        return None, json_path
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data, json_path

def process_one_image(img_path):
    img = cv2.imread(str(img_path))
    if img is None:
        print(f"[跳过] 无法读取图片: {img_path.name}")
        return False

    img_h, img_w = img.shape[:2]
    stem = img_path.stem

    data, product_json_path = load_product_json(stem)
    if data is None:
        print(f"[跳过] 没有产品框 JSON: {img_path.name}")
        return False

    x = int(data["bbox"]["x"])
    y = int(data["bbox"]["y"])
    w = int(data["bbox"]["w"])
    h = int(data["bbox"]["h"])

    # =========================
    # 1) 先扩展参考框
    # =========================
    pad_x = max(10, int(w * 0.02))
    pad_y = max(10, int(h * 0.03))

    ref_x1 = max(0, x - pad_x)
    ref_y1 = max(0, y - pad_y)
    ref_x2 = min(img_w, x + w + pad_x)
    ref_y2 = min(img_h, y + h + pad_y)

    ref_w = ref_x2 - ref_x1
    ref_h = ref_y2 - ref_y1

    # =========================
    # 2) ROI 尺寸：按比例
    # =========================
    roi_w = max(40, int(ref_w * 0.035))
    roi_h = max(70, int(ref_h * 0.18))

    # =========================
    # 3) ROI 位置：按比例
    # =========================
    outer_gap_x = int(ref_w * OUTER_GAP_RATIO)

    left_x = ref_x1 - roi_w + int(ref_w * LEFT_SHIFT_RATIO)
    right_x = ref_x2 - int(ref_w * RIGHT_SHIFT_RATIO) - roi_w

    top_y = ref_y1 + int(ref_h * TOP_SHIFT_RATIO)
    bottom_y = ref_y2 - roi_h - int(ref_h * BOTTOM_SHIFT_RATIO)

    roi_list = [
        {"name": "LT_EAR", "x": left_x,  "y": top_y,    "w": roi_w, "h": roi_h},
        {"name": "LB_EAR", "x": left_x,  "y": bottom_y, "w": roi_w, "h": roi_h},
        {"name": "RT_EAR", "x": right_x, "y": top_y,    "w": roi_w, "h": roi_h},
        {"name": "RB_EAR", "x": right_x, "y": bottom_y, "w": roi_w, "h": roi_h},
    ]

    vis = img.copy()
    red = (0, 0, 255)
    white = (255, 255, 255)

    # ===== product YOLO 框 =====
    yolo_lines = []
    px, py, pw, ph = clamp_box(x, y, w, h, img_w, img_h)
    pxc, pyc, pwn, phn = xywh_to_yolo(px, py, pw, ph, img_w, img_h)
    yolo_lines.append(f"{CLASS_TO_ID['product']} {pxc:.6f} {pyc:.6f} {pwn:.6f} {phn:.6f}")

    cv2.rectangle(vis, (px, py), (px + pw, py + ph), white, 1)

    roi_data = []

    # ===== 4 个耳朵框 =====
    for roi in roi_list:
        rx, ry, rw, rh = clamp_box(roi["x"], roi["y"], roi["w"], roi["h"], img_w, img_h)

        roi_data.append({
            "name": roi["name"],
            "x": rx,
            "y": ry,
            "w": rw,
            "h": rh
        })

        xc, yc, nw, nh = xywh_to_yolo(rx, ry, rw, rh, img_w, img_h)
        cls_id = CLASS_TO_ID[roi["name"]]
        yolo_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {nw:.6f} {nh:.6f}")

        cv2.rectangle(vis, (rx, ry), (rx + rw, ry + rh), red, 2)
        cv2.putText(
            vis,
            roi["name"],
            (rx, max(20, ry - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            red,
            2,
            cv2.LINE_8
        )

    # ===== 保存结果 =====
    save_vis = os.path.join(VIS_DIR, f"{stem}_roi4_ear_vis.jpg")
    save_json = os.path.join(EAR_JSON_DIR, f"{stem}.json")
    save_label = os.path.join(YOLO_LABEL_DIR, f"{stem}.txt")

    cv2.imwrite(save_vis, vis)

    with open(save_json, "w", encoding="utf-8") as f:
        json.dump({
            "image_name": img_path.name,
            "image_path": str(img_path),
            "params": {
                "TOP_SHIFT_RATIO": TOP_SHIFT_RATIO,
                "BOTTOM_SHIFT_RATIO": BOTTOM_SHIFT_RATIO,
                "LEFT_SHIFT_RATIO": LEFT_SHIFT_RATIO,
                "RIGHT_SHIFT_RATIO": RIGHT_SHIFT_RATIO,
                "OUTER_GAP_RATIO": OUTER_GAP_RATIO
            },
            "product_bbox": {
                "x": x,
                "y": y,
                "w": w,
                "h": h
            },
            "ref_bbox": {
                "x1": ref_x1,
                "y1": ref_y1,
                "x2": ref_x2,
                "y2": ref_y2,
                "w": ref_w,
                "h": ref_h
            },
            "rois": roi_data
        }, f, ensure_ascii=False, indent=2)

    with open(save_label, "w", encoding="utf-8") as f:
        f.write("\n".join(yolo_lines))

    print(f"[OK] {img_path.name}")
    print(f"  VIS  -> {save_vis}")
    print(f"  JSON -> {save_json}")
    print(f"  TXT  -> {save_label}")

    return True

def main():
    input_dir = Path(INPUT_DIR)
    if not input_dir.exists():
        raise FileNotFoundError(f"输入目录不存在: {INPUT_DIR}")

    imgs = [p for p in input_dir.rglob("*") if p.suffix.lower() in IMG_EXTS]
    if not imgs:
        raise RuntimeError(f"在目录中没有找到图片: {INPUT_DIR}")

    ok = 0
    fail = 0
    for img_path in imgs:
        try:
            if process_one_image(img_path):
                ok += 1
            else:
                fail += 1
        except Exception as e:
            print(f"[异常] {img_path.name}: {e}")
            fail += 1

    print("\n===== 02 完成 =====")
    print(f"成功: {ok}")
    print(f"失败: {fail}")
    print(f"耳朵 JSON 输出: {EAR_JSON_DIR}")
    print(f"YOLO 标签输出: {YOLO_LABEL_DIR}")
    print(f"可视化输出: {VIS_DIR}")

if __name__ == "__main__":
    main()