import os
import json
import csv
from pathlib import Path

import cv2
from PIL import Image, ImageDraw, ImageFont
from ultralytics import YOLO

# =========================
# 1. 路径配置
# =========================
INPUT_DIR = r"E:\defect_project\datasets\images"
CLS_MODEL_PATH = r"E:\defect_project\cls_runs\yolov8n_cls_ok_crack\weights\best.pt"
EAR_JSON_DIR = r"E:\defect_project\roi_debug\ear_jsons"

OUT_DIR = r"E:\defect_project\final_ok_ng_results_detail_vis"
SUMMARY_VIS_DIR = os.path.join(OUT_DIR, "summary_vis")
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(SUMMARY_VIS_DIR, exist_ok=True)

SUMMARY_CSV = os.path.join(OUT_DIR, "full_image_ok_ng_detail.csv")
SUMMARY_JSONL = os.path.join(OUT_DIR, "full_image_ok_ng_detail.jsonl")

# =========================
# 2. 参数
# =========================
IMGSZ = 224
DEVICE = 0          # 没有 GPU 就改成 "cpu"
CONF_THRES = 0.25

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

# =========================
# 3. ROI 生成参数
#    与你的 02_define_4_ear_rois.py 保持一致
# =========================
TOP_SHIFT_RATIO = 0.20
BOTTOM_SHIFT_RATIO = 0.03
LEFT_SHIFT_RATIO = 0.05
RIGHT_SHIFT_RATIO = 0.01
OUTER_GAP_RATIO = 0.00

EXPECTED_ROIS = ["LT_EAR", "LB_EAR", "RT_EAR", "RB_EAR"]

def collect_images(source_dir):
    source = Path(source_dir)
    if not source.exists():
        raise FileNotFoundError(f"输入目录不存在: {source_dir}")

    imgs = [p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in IMG_EXTS]
    if not imgs:
        raise RuntimeError(f"目录中没有找到图片: {source_dir}")
    return imgs

def clamp_box(x1, y1, bw, bh, max_w, max_h):
    x1 = int(round(x1))
    y1 = int(round(y1))
    bw = int(round(bw))
    bh = int(round(bh))

    x1 = max(0, x1)
    y1 = max(0, y1)

    if x1 + bw > max_w:
        bw = max_w - x1
    if y1 + bh > max_h:
        bh = max_h - y1

    bw = max(1, bw)
    bh = max(1, bh)
    return x1, y1, bw, bh

def find_product_bbox(img_bgr):
    """返回 (x, y, w, h, binary)；找不到则返回 None, binary"""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)

    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=2)

    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None, binary

    largest = max(contours, key=cv2.contourArea)
    x, y, w, h = cv2.boundingRect(largest)

    if w < 50 or h < 50:
        return None, binary

    return (int(x), int(y), int(w), int(h)), binary

def build_roi_boxes(product_bbox, img_w, img_h):
    x, y, w, h = product_bbox

    pad_x = max(10, int(w * 0.02))
    pad_y = max(10, int(h * 0.03))

    ref_x1 = max(0, x - pad_x)
    ref_y1 = max(0, y - pad_y)
    ref_x2 = min(img_w, x + w + pad_x)
    ref_y2 = min(img_h, y + h + pad_y)

    ref_w = ref_x2 - ref_x1
    ref_h = ref_y2 - ref_y1

    roi_w = max(40, int(ref_w * 0.035))
    roi_h = max(70, int(ref_h * 0.18))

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

    fixed = []
    for roi in roi_list:
        rx, ry, rw, rh = clamp_box(roi["x"], roi["y"], roi["w"], roi["h"], img_w, img_h)
        fixed.append({"name": roi["name"], "x": rx, "y": ry, "w": rw, "h": rh})

    return fixed

def load_roi_json(stem):
    json_path = os.path.join(EAR_JSON_DIR, f"{stem}.json")
    if not os.path.exists(json_path):
        return None
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)

def crop_roi_pil(img_pil, roi):
    x = int(roi["x"])
    y = int(roi["y"])
    w = int(roi["w"])
    h = int(roi["h"])

    img_w, img_h = img_pil.size
    x1 = max(0, min(x, img_w))
    y1 = max(0, min(y, img_h))
    x2 = max(0, min(x + w, img_w))
    y2 = max(0, min(y + h, img_h))

    if x2 <= x1 or y2 <= y1:
        return None, (x1, y1, x2, y2)

    return img_pil.crop((x1, y1, x2, y2)), (x1, y1, x2, y2)

def classify_roi(model, class_names, crop_img):
    results = model.predict(
        source=crop_img,
        imgsz=IMGSZ,
        device=DEVICE,
        conf=CONF_THRES,
        verbose=False
    )

    r = results[0]
    probs = r.probs

    top1_id = int(probs.top1)
    top1_conf = float(probs.top1conf)
    top1_name = class_names[top1_id]

    top5_ids = probs.top5
    top5_confs = [float(x) for x in probs.top5conf]
    top5_str = ", ".join(
        f"{class_names[int(cid)]}:{conf:.4f}"
        for cid, conf in zip(top5_ids, top5_confs)
    )

    return top1_name, top1_conf, top5_str

def judge_final_result(roi_results):
    for r in roi_results:
        if r["status"] != "OK":
            return "NG"
        if r["top1_class"] != "OK":
            return "NG"
    return "OK"

def build_reason_and_confidence(roi_results, final_result):
    if final_result == "OK":
        ok_confs = [r["top1_conf"] for r in roi_results if r["status"] == "OK"]
        final_conf = min(ok_confs) if ok_confs else 0.0
        return "", "all_rois_ok", final_conf

    abnormal_parts = []
    ng_confs = []

    for r in roi_results:
        if r["status"] != "OK":
            abnormal_parts.append(f"{r['roi_name']}={r['status']}")
            ng_confs.append(0.0)
        elif r["top1_class"] != "OK":
            abnormal_parts.append(f"{r['roi_name']}={r['top1_class']}({r['top1_conf']:.4f})")
            ng_confs.append(r["top1_conf"])

    abnormal_ears = ",".join([p.split("=")[0] for p in abnormal_parts if "=" in p])
    reason = "; ".join(abnormal_parts) if abnormal_parts else "unknown_ng"
    final_conf = max(ng_confs) if ng_confs else 0.0
    return abnormal_ears, reason, final_conf

def get_font(size=24):
    try:
        return ImageFont.truetype("arial.ttf", size=size)
    except:
        return ImageFont.load_default()

def draw_summary_image(img_pil, roi_results, final_result, abnormal_ears, final_conf, reason):
    """
    在原图上画 4 个 ROI 框，并加顶部信息栏
    """
    draw = ImageDraw.Draw(img_pil)
    font1 = get_font(24)
    font2 = get_font(20)
    font3 = get_font(18)

    # 先画 ROI 框
    roi_map = {r["roi_name"]: r for r in roi_results}

    color_ok = (0, 200, 0)
    color_ng = (255, 0, 0)
    color_miss = (255, 180, 0)

    for r in roi_results:
        roi_name = r["roi_name"]
        x, y, w, h = r["roi_box"]
        if r["status"] != "OK":
            color = color_miss
        elif r["top1_class"] == "OK":
            color = color_ok
        else:
            color = color_ng

        draw.rectangle([x, y, x + w, y + h], outline=color, width=4)

        label = f"{roi_name}:{r['top1_class']} {r['top1_conf']:.3f}" if r["status"] == "OK" else f"{roi_name}:{r['status']}"
        text_bbox = draw.textbbox((0, 0), label, font=font3)
        tw = text_bbox[2] - text_bbox[0]
        th = text_bbox[3] - text_bbox[1]
        tx1 = x
        ty1 = max(0, y - th - 6)
        tx2 = min(img_pil.size[0], tx1 + tw + 10)
        ty2 = ty1 + th + 6
        draw.rectangle([tx1, ty1, tx2, ty2], fill=(0, 0, 0))
        draw.text((tx1 + 5, ty1 + 2), label, fill=color, font=font3)

    # 顶部信息栏
    banner_h = 110
    banner = Image.new("RGB", (img_pil.size[0], img_pil.size[1] + banner_h), (255, 255, 255))
    banner.paste(img_pil, (0, banner_h))
    draw = ImageDraw.Draw(banner)

    # 背景色
    header_color = (0, 180, 0) if final_result == "OK" else (220, 0, 0)
    draw.rectangle([0, 0, banner.size[0], banner_h], fill=(20, 20, 20))
    draw.rectangle([0, 0, 12, banner_h], fill=header_color)

    title = f"FINAL: {final_result}"
    sub1 = f"abnormal: {abnormal_ears if abnormal_ears else '-'}"
    sub2 = f"confidence: {final_conf:.4f}"
    sub3 = f"reason: {reason}"

    draw.text((25, 12), title, fill=header_color, font=font1)
    draw.text((25, 44), sub1, fill=(255, 255, 255), font=font2)
    draw.text((25, 69), sub2, fill=(255, 255, 255), font=font2)
    draw.text((280, 44), sub3, fill=(200, 200, 200), font=font2)

    return banner

def main():
    if not os.path.exists(CLS_MODEL_PATH):
        raise FileNotFoundError(f"分类模型不存在: {CLS_MODEL_PATH}")

    model = YOLO(CLS_MODEL_PATH)
    class_names = model.names

    image_list = collect_images(INPUT_DIR)
    rows = []

    # 清空旧 jsonl
    if os.path.exists(SUMMARY_JSONL):
        os.remove(SUMMARY_JSONL)

    print(f"\n共找到 {len(image_list)} 张图片，开始批量整图判定...\n")

    for i, img_path in enumerate(image_list, 1):
        stem = img_path.stem
        img_bgr = cv2.imread(str(img_path))
        if img_bgr is None:
            print(f"[{i}/{len(image_list)}] 跳过，无法读取: {img_path.name}")
            rows.append([
                str(img_path), "FAIL", "", "", "", "",
                "", "", "", "", "", "", "", "无法读取图片", ""
            ])
            continue

        img_h, img_w = img_bgr.shape[:2]
        img_pil = Image.open(img_path).convert("RGB")

        # 1) 优先读已有 ROI JSON
        roi_json = load_roi_json(stem)
        if roi_json and "rois" in roi_json:
            rois = roi_json["rois"]
            source_mode = "json"
        else:
            product_bbox, binary = find_product_bbox(img_bgr)
            if product_bbox is None:
                rows.append([
                    str(img_path), "NG", "", "", "", "",
                    "", "", "", "", "", "", "", "NO_PRODUCT_BBOX", ""
                ])
                print(f"[{i}/{len(image_list)}] {img_path.name} -> NG (未找到产品框)")
                continue

            rois = build_roi_boxes(product_bbox, img_w, img_h)
            source_mode = "auto"

        roi_results = []

        # 2) 逐个 ROI 分类
        for roi in rois:
            roi_name = roi["name"]
            crop_img, crop_box = crop_roi_pil(img_pil, roi)

            if crop_img is None:
                roi_results.append({
                    "roi_name": roi_name,
                    "roi_box": (roi["x"], roi["y"], roi["w"], roi["h"]),
                    "status": "MISS",
                    "top1_class": "MISS",
                    "top1_conf": 0.0,
                    "top5": ""
                })
                continue

            try:
                top1_name, top1_conf, top5_str = classify_roi(model, class_names, crop_img)
                roi_results.append({
                    "roi_name": roi_name,
                    "roi_box": (roi["x"], roi["y"], roi["w"], roi["h"]),
                    "status": "OK",
                    "top1_class": top1_name,
                    "top1_conf": top1_conf,
                    "top5": top5_str
                })
            except Exception as e:
                roi_results.append({
                    "roi_name": roi_name,
                    "roi_box": (roi["x"], roi["y"], roi["w"], roi["h"]),
                    "status": "FAIL",
                    "top1_class": "FAIL",
                    "top1_conf": 0.0,
                    "top5": "",
                    "error": str(e)
                })

        # 3) 汇总整图结果
        final_result = judge_final_result(roi_results)
        abnormal_ears, reason, final_conf = build_reason_and_confidence(roi_results, final_result)

        roi_map = {r["roi_name"]: r for r in roi_results}
        lt = roi_map.get("LT_EAR", {}).get("top1_class", "MISS")
        lb = roi_map.get("LB_EAR", {}).get("top1_class", "MISS")
        rt = roi_map.get("RT_EAR", {}).get("top1_class", "MISS")
        rb = roi_map.get("RB_EAR", {}).get("top1_class", "MISS")

        lt_conf = roi_map.get("LT_EAR", {}).get("top1_conf", 0.0)
        lb_conf = roi_map.get("LB_EAR", {}).get("top1_conf", 0.0)
        rt_conf = roi_map.get("RT_EAR", {}).get("top1_conf", 0.0)
        rb_conf = roi_map.get("RB_EAR", {}).get("top1_conf", 0.0)

        # 4) 保存汇总图
        summary_img = draw_summary_image(
            img_pil.copy(),
            roi_results,
            final_result,
            abnormal_ears,
            final_conf,
            reason
        )
        summary_vis_path = os.path.join(SUMMARY_VIS_DIR, f"{stem}_summary.jpg")
        summary_img.save(summary_vis_path)

        # 5) 保存表格记录
        rows.append([
            str(img_path),
            source_mode,
            lt, f"{lt_conf:.6f}",
            lb, f"{lb_conf:.6f}",
            rt, f"{rt_conf:.6f}",
            rb, f"{rb_conf:.6f}",
            final_result,
            abnormal_ears,
            f"{final_conf:.6f}",
            reason,
            summary_vis_path
        ])

        # 6) JSONL 记录
        with open(SUMMARY_JSONL, "a", encoding="utf-8") as jf:
            jf.write(json.dumps({
                "image_path": str(img_path),
                "source_mode": source_mode,
                "roi_results": roi_results,
                "final_result": final_result,
                "abnormal_ears": abnormal_ears,
                "final_confidence": final_conf,
                "reason": reason,
                "summary_vis_path": summary_vis_path
            }, ensure_ascii=False) + "\n")

        print(
            f"[{i}/{len(image_list)}] {img_path.name} -> {final_result} | "
            f"abnormal: {abnormal_ears if abnormal_ears else '-'} | "
            f"conf: {final_conf:.4f}"
        )

    # 7) 保存 CSV
    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "image_path",
            "source_mode",
            "LT_EAR_class", "LT_EAR_conf",
            "LB_EAR_class", "LB_EAR_conf",
            "RT_EAR_class", "RT_EAR_conf",
            "RB_EAR_class", "RB_EAR_conf",
            "final_result",
            "abnormal_ears",
            "final_confidence",
            "reason",
            "summary_vis_path"
        ])
        writer.writerows(rows)

    print("\n===== 批量整图判断完成 =====")
    print(f"结果表: {SUMMARY_CSV}")
    print(f"JSONL: {SUMMARY_JSONL}")
    print(f"汇总图目录: {SUMMARY_VIS_DIR}")
    print(f"输出目录: {OUT_DIR}")

if __name__ == "__main__":
    main()