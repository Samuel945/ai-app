import os
import json
import csv
import threading
from pathlib import Path
from datetime import datetime

import cv2
from PIL import Image, ImageDraw, ImageFont, ImageTk
from ultralytics import YOLO

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

# =========================
# 1. 路径配置
# =========================
DEFAULT_INPUT_DIR = r"E:\defect_project\datasets\images"
CLS_MODEL_PATH = r"E:\defect_project\cls_runs\yolov8n_cls_ok_crack\weights\best.pt"
EAR_JSON_DIR = r"E:\defect_project\roi_debug\ear_jsons"
DEFAULT_OUT_ROOT = r"E:\defect_project\gui_runs"

# =========================
# 2. 参数
# =========================
IMGSZ = 224
DEVICE = 0
CONF_THRES = 0.25

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

# ROI 参数，和你现有脚本保持一致
TOP_SHIFT_RATIO = 0.20
BOTTOM_SHIFT_RATIO = 0.03
LEFT_SHIFT_RATIO = 0.05
RIGHT_SHIFT_RATIO = 0.01
OUTER_GAP_RATIO = 0.00

EXPECTED_ROIS = ["LT_EAR", "LB_EAR", "RT_EAR", "RB_EAR"]

# =========================
# 3. 通用工具函数
# =========================
def now_run_id():
    return datetime.now().strftime("%Y_%m_%d_%H_%M_%S")

def ensure_dir(p):
    os.makedirs(p, exist_ok=True)
    return p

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

def get_font(size=24):
    try:
        return ImageFont.truetype("arial.ttf", size=size)
    except:
        return ImageFont.load_default()

def find_product_bbox(img_bgr):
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

def get_class_name(class_names, idx):
    if isinstance(class_names, dict):
        return class_names[int(idx)]
    return class_names[int(idx)]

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
    top1_name = get_class_name(class_names, top1_id)

    top5_ids = probs.top5
    top5_confs = [float(x) for x in probs.top5conf]
    top5_str = ", ".join(
        f"{get_class_name(class_names, int(cid))}:{conf:.4f}"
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

def draw_summary_image(img_pil, roi_results, final_result, abnormal_ears, final_conf, reason):
    draw = ImageDraw.Draw(img_pil)
    font1 = get_font(24)
    font2 = get_font(20)
    font3 = get_font(18)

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

    banner_h = 110
    banner = Image.new("RGB", (img_pil.size[0], img_pil.size[1] + banner_h), (255, 255, 255))
    banner.paste(img_pil, (0, banner_h))
    draw = ImageDraw.Draw(banner)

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

def infer_one_image(model, image_path):
    stem = Path(image_path).stem

    img_bgr = cv2.imread(str(image_path))
    if img_bgr is None:
        return {
            "image_path": str(image_path),
            "status": "FAIL",
            "final_result": "FAIL",
            "reason": "无法读取图片",
            "abnormal_ears": "",
            "final_confidence": 0.0,
            "source_mode": "NA",
            "roi_results": [],
            "summary_vis_path": ""
        }

    img_h, img_w = img_bgr.shape[:2]
    img_pil = Image.open(image_path).convert("RGB")

    roi_json = load_roi_json(stem)
    if roi_json and "rois" in roi_json:
        rois = roi_json["rois"]
        source_mode = "json"
    else:
        product_bbox, binary = find_product_bbox(img_bgr)
        if product_bbox is None:
            return {
                "image_path": str(image_path),
                "status": "NG",
                "final_result": "NG",
                "reason": "NO_PRODUCT_BBOX",
                "abnormal_ears": "",
                "final_confidence": 0.0,
                "source_mode": "auto",
                "roi_results": []
            }
        rois = build_roi_boxes(product_bbox, img_w, img_h)
        source_mode = "auto"

    roi_results = []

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
            top1_name, top1_conf, top5_str = classify_roi(model, model.names, crop_img)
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

    final_result = judge_final_result(roi_results)
    abnormal_ears, reason, final_conf = build_reason_and_confidence(roi_results, final_result)

    summary_img = draw_summary_image(
        img_pil.copy(),
        roi_results,
        final_result,
        abnormal_ears,
        final_conf,
        reason
    )

    return {
        "image_path": str(image_path),
        "status": "OK",
        "source_mode": source_mode,
        "roi_results": roi_results,
        "final_result": final_result,
        "abnormal_ears": abnormal_ears,
        "final_confidence": final_conf,
        "reason": reason,
        "summary_pil": summary_img
    }

# =========================
# 4. 输出目录组织
# =========================
def make_run_dirs(out_root):
    run_id = now_run_id()
    run_dir = os.path.join(out_root, run_id)

    human_dir = ensure_dir(os.path.join(run_dir, "human"))
    agent_dir = ensure_dir(os.path.join(run_dir, "agent"))
    summary_vis_dir = ensure_dir(os.path.join(human_dir, "summary_vis"))
    agent_vis_dir = ensure_dir(os.path.join(agent_dir, "summary_vis"))

    return {
        "run_id": run_id,
        "run_dir": run_dir,
        "human_dir": human_dir,
        "agent_dir": agent_dir,
        "summary_vis_dir": summary_vis_dir,
        "agent_vis_dir": agent_vis_dir,
    }

def save_run_info(run_dir, input_path, mode, image_count):
    info = {
        "run_id": os.path.basename(run_dir),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "input_path": input_path,
        "mode": mode,
        "image_count": image_count,
        "vision_model": "yolov8n_cls_ok_crack",
        "vision_model_path": CLS_MODEL_PATH,
        "device": DEVICE,
        "imgsz": IMGSZ,
        "conf_thres": CONF_THRES,
        "roi_source_dir": EAR_JSON_DIR
    }
    path = os.path.join(run_dir, "agent", "run_info.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    return path, info

def save_outputs(run_dirs, results):
    human_dir = run_dirs["human_dir"]
    agent_dir = run_dirs["agent_dir"]
    summary_vis_dir = run_dirs["summary_vis_dir"]
    agent_vis_dir = run_dirs["agent_vis_dir"]

    human_csv = os.path.join(human_dir, "summary.csv")
    human_md = os.path.join(human_dir, "human_report.md")
    agent_json = os.path.join(agent_dir, "agent_result.json")
    agent_jsonl = os.path.join(agent_dir, "agent_result.jsonl")

    # 汇总统计
    total = len(results)
    ok_count = sum(1 for r in results if r["final_result"] == "OK")
    ng_count = sum(1 for r in results if r["final_result"] == "NG")
    fail_count = sum(1 for r in results if r["final_result"] == "FAIL")

    # 保存图、CSV、JSONL
    rows = []
    for r in results:
        stem = Path(r["image_path"]).stem
        if r.get("summary_pil") is not None:
            vis_path_human = os.path.join(summary_vis_dir, f"{stem}_summary.jpg")
            vis_path_agent = os.path.join(agent_vis_dir, f"{stem}_summary.jpg")
            r["summary_vis_path"] = vis_path_human
            r["summary_vis_path_agent"] = vis_path_agent
            r["summary_pil"].save(vis_path_human)
            r["summary_pil"].save(vis_path_agent)
        else:
            r["summary_vis_path"] = ""
            r["summary_vis_path_agent"] = ""

        rows.append([
            r.get("image_path", ""),
            r.get("source_mode", ""),
            r.get("final_result", ""),
            r.get("abnormal_ears", ""),
            f"{r.get('final_confidence', 0.0):.6f}",
            r.get("reason", ""),
            r.get("summary_vis_path", "")
        ])

    with open(human_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["image_path", "source_mode", "final_result", "abnormal_ears", "final_confidence", "reason", "summary_vis_path"])
        writer.writerows(rows)

    with open(agent_jsonl, "w", encoding="utf-8") as f:
        for r in results:
            obj = {
                "image_path": r.get("image_path", ""),
                "source_mode": r.get("source_mode", ""),
                "roi_results": r.get("roi_results", []),
                "final_result": r.get("final_result", ""),
                "abnormal_ears": r.get("abnormal_ears", ""),
                "final_confidence": r.get("final_confidence", 0.0),
                "reason": r.get("reason", ""),
                "summary_vis_path": r.get("summary_vis_path_agent", "")
            }
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    agent_pack = {
        "summary": {
            "total": total,
            "ok_count": ok_count,
            "ng_count": ng_count,
            "fail_count": fail_count,
        },
        "results": [
            {
                "image_path": r.get("image_path", ""),
                "source_mode": r.get("source_mode", ""),
                "final_result": r.get("final_result", ""),
                "abnormal_ears": r.get("abnormal_ears", ""),
                "final_confidence": r.get("final_confidence", 0.0),
                "reason": r.get("reason", ""),
                "roi_results": r.get("roi_results", []),
                "summary_vis_path": r.get("summary_vis_path_agent", "")
            }
            for r in results
        ]
    }

    with open(agent_json, "w", encoding="utf-8") as f:
        json.dump(agent_pack, f, ensure_ascii=False, indent=2)

    # 人类可读 Markdown 报告
    md_lines = []
    md_lines.append("# 视觉推理结果报告\n")
    md_lines.append(f"- 总数：{total}")
    md_lines.append(f"- OK：{ok_count}")
    md_lines.append(f"- NG：{ng_count}")
    md_lines.append(f"- FAIL：{fail_count}\n")
    md_lines.append("## 明细\n")
    md_lines.append("| image_path | final_result | abnormal_ears | confidence | reason | summary_vis_path |")
    md_lines.append("|---|---|---|---:|---|---|")
    for r in results:
        md_lines.append(
            f"| {r.get('image_path','')} | {r.get('final_result','')} | {r.get('abnormal_ears','')} | "
            f"{r.get('final_confidence',0.0):.6f} | {r.get('reason','')} | {r.get('summary_vis_path','')} |"
        )

    with open(human_md, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))

    return {
        "human_csv": human_csv,
        "human_md": human_md,
        "agent_json": agent_json,
        "agent_jsonl": agent_jsonl,
        "summary_vis_dir": summary_vis_dir,
        "agent_vis_dir": agent_vis_dir,
        "summary": {
            "total": total,
            "ok_count": ok_count,
            "ng_count": ng_count,
            "fail_count": fail_count,
        }
    }

def save_bridge_index(run_dir, out_root, input_path="", mode="", image_count=0, out_files=None, run_info_path=""):
    """
    为 agent / 桥接层写入标准索引文件：
    1) <run_dir>/current.json
    2) <out_root>/latest.json

    作用：
    - 让 agent 不用猜当前最新运行在哪
    - 让 agent 可以稳定找到 bundle / report / charts / results
    """
    out_files = out_files or {}

    current_index = {
        "run_id": os.path.basename(run_dir),
        "run_dir": run_dir,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "input_path": input_path,
        "mode": mode,
        "image_count": image_count,
        "run_info_json": run_info_path,
        "summary": out_files.get("summary", {}),
        "files": {
            "human_csv": out_files.get("human_csv", ""),
            "human_md": out_files.get("human_md", ""),
            "agent_json": out_files.get("agent_json", ""),
            "agent_jsonl": out_files.get("agent_jsonl", ""),
            "bundle_json": os.path.join(run_dir, "analytics", "agent_analysis_bundle.json"),
            "analysis_report_json": os.path.join(run_dir, "analytics", "analysis_report.json"),
            "analysis_report_md": os.path.join(run_dir, "analytics", "analysis_report.md"),
            "wrong_cases_csv": os.path.join(run_dir, "analytics", "wrong_cases.csv"),
            "roi_stats_csv": os.path.join(run_dir, "analytics", "roi_stats.csv"),
            "charts_dir": os.path.join(run_dir, "analytics", "charts"),
            "summary_vis_dir": out_files.get("summary_vis_dir", ""),
            "agent_vis_dir": out_files.get("agent_vis_dir", ""),
        }
    }

    current_path = os.path.join(run_dir, "current.json")
    with open(current_path, "w", encoding="utf-8") as f:
        json.dump(current_index, f, ensure_ascii=False, indent=2)

    latest_index = {
        "latest_run_id": current_index["run_id"],
        "latest_run_dir": current_index["run_dir"],
        "current_json": current_path,
        "bundle_json": current_index["files"]["bundle_json"],
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    latest_path = os.path.join(out_root, "latest.json")
    with open(latest_path, "w", encoding="utf-8") as f:
        json.dump(latest_index, f, ensure_ascii=False, indent=2)

    return current_path, latest_path

# =========================
# 5. GUI
# =========================
class VisionGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("视觉系统批量推理窗口")
        self.root.geometry("1400x900")

        self.input_path = tk.StringVar(value=DEFAULT_INPUT_DIR)
        self.out_root = tk.StringVar(value=DEFAULT_OUT_ROOT)
        self.mode = tk.StringVar(value="folder")
        self.status_var = tk.StringVar(value="就绪")
        self.image_list = []
        self.current_results = []
        self.current_run_dirs = None

        self.preview_imgtk = None

        self._build_ui()
        self._load_model()

    def _build_ui(self):
        main = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(main, padding=10)
        right = ttk.Frame(main, padding=10)
        main.add(left, weight=2)
        main.add(right, weight=3)

        # 左侧控制区
        ctrl = ttk.LabelFrame(left, text="输入与运行", padding=10)
        ctrl.pack(fill=tk.X)

        ttk.Radiobutton(ctrl, text="单张图片", variable=self.mode, value="single", command=self._on_mode_change).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(ctrl, text="批量文件夹", variable=self.mode, value="folder", command=self._on_mode_change).grid(row=0, column=1, sticky="w")

        ttk.Label(ctrl, text="输入路径:").grid(row=1, column=0, sticky="w", pady=5)
        ttk.Entry(ctrl, textvariable=self.input_path, width=60).grid(row=1, column=1, sticky="we", pady=5)
        ttk.Button(ctrl, text="选择...", command=self._browse_input).grid(row=1, column=2, padx=5)

        ttk.Label(ctrl, text="输出根目录:").grid(row=2, column=0, sticky="w", pady=5)
        ttk.Entry(ctrl, textvariable=self.out_root, width=60).grid(row=2, column=1, sticky="we", pady=5)
        ttk.Button(ctrl, text="选择...", command=self._browse_out).grid(row=2, column=2, padx=5)

        self.run_btn = ttk.Button(ctrl, text="开始运行", command=self._start_run_thread)
        self.run_btn.grid(row=3, column=0, columnspan=1, sticky="we", pady=10)

        ttk.Button(ctrl, text="打开输出目录", command=self._open_output_dir).grid(row=3, column=1, sticky="we", pady=10)

        ttk.Label(ctrl, textvariable=self.status_var, foreground="blue").grid(row=4, column=0, columnspan=3, sticky="w")

        ctrl.columnconfigure(1, weight=1)

        # 左侧结果表
        table_frame = ttk.LabelFrame(left, text="结果列表", padding=10)
        table_frame.pack(fill=tk.BOTH, expand=True, pady=10)

        cols = ("image", "result", "abnormal", "conf", "reason")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=20)
        self.tree.heading("image", text="图片")
        self.tree.heading("result", text="结果")
        self.tree.heading("abnormal", text="异常耳朵")
        self.tree.heading("conf", text="置信度")
        self.tree.heading("reason", text="原因")

        self.tree.column("image", width=240)
        self.tree.column("result", width=60)
        self.tree.column("abnormal", width=100)
        self.tree.column("conf", width=90)
        self.tree.column("reason", width=280)

        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<<TreeviewSelect>>", self._on_select_row)

        # 右侧：预览图 + 日志
        preview_frame = ttk.LabelFrame(right, text="总览图预览", padding=10)
        preview_frame.pack(fill=tk.BOTH, expand=False)

        self.preview_label = ttk.Label(preview_frame, text="运行后点击表格查看预览")
        self.preview_label.pack(fill=tk.BOTH, expand=True)

        log_frame = ttk.LabelFrame(right, text="日志", padding=10)
        log_frame.pack(fill=tk.BOTH, expand=True, pady=10)

        self.log_text = scrolledtext.ScrolledText(log_frame, height=25)
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _load_model(self):
        if not os.path.exists(CLS_MODEL_PATH):
            messagebox.showerror("错误", f"分类模型不存在:\n{CLS_MODEL_PATH}")
            self.model = None
            return

        self.log("加载模型中...")
        self.model = YOLO(CLS_MODEL_PATH)
        self.log("模型加载完成。")

    def _on_mode_change(self):
        if self.mode.get() == "single":
            self.log("当前模式：单张图片")
        else:
            self.log("当前模式：批量文件夹")

    def _browse_input(self):
        if self.mode.get() == "single":
            p = filedialog.askopenfilename(
                title="选择一张图片",
                filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp"), ("All", "*.*")]
            )
        else:
            p = filedialog.askdirectory(title="选择图片文件夹")

        if p:
            self.input_path.set(p)

    def _browse_out(self):
        p = filedialog.askdirectory(title="选择输出根目录")
        if p:
            self.out_root.set(p)

    def _open_output_dir(self):
        path = self.out_root.get()
        if os.path.exists(path):
            os.startfile(path)
        else:
            messagebox.showinfo("提示", "输出目录还不存在。")

    def log(self, msg):
        t = datetime.now().strftime("%H:%M:%S")
        line = f"[{t}] {msg}\n"
        self.log_text.insert(tk.END, line)
        self.log_text.see(tk.END)
        self.root.update_idletasks()

    def _start_run_thread(self):
        if self.model is None:
            messagebox.showerror("错误", "模型未加载。")
            return
        th = threading.Thread(target=self._run_pipeline, daemon=True)
        th.start()

    def _run_pipeline(self):
        try:
            self.run_btn.config(state=tk.DISABLED)
            self.status_var.set("运行中...")
            self.log("开始处理任务...")

            input_path = self.input_path.get().strip()
            out_root = self.out_root.get().strip()

            if not input_path:
                raise ValueError("请输入图片路径或文件夹路径")
            if not out_root:
                raise ValueError("请选择输出根目录")

            run_dirs = make_run_dirs(out_root)
            self.current_run_dirs = run_dirs
            self.log(f"本次运行目录: {run_dirs['run_dir']}")

            # 收集图片
            if self.mode.get() == "single":
                p = Path(input_path)
                if not p.exists() or not p.is_file():
                    raise FileNotFoundError(f"单张模式下输入文件不存在: {input_path}")
                if p.suffix.lower() not in IMG_EXTS:
                    raise ValueError("输入文件不是支持的图片格式")
                image_list = [p]
            else:
                image_list = collect_images(input_path)

            self.image_list = image_list
            self.log(f"找到 {len(image_list)} 张图片。")

            # 保存 run_info
            run_info_path, run_info = save_run_info(
                run_dirs["run_dir"],
                input_path=input_path,
                mode=self.mode.get(),
                image_count=len(image_list)
            )
            self.log(f"run_info 已保存: {run_info_path}")

            # 推理
            results = []
            for idx, img_path in enumerate(image_list, 1):
                self.status_var.set(f"处理 {idx}/{len(image_list)}: {img_path.name}")
                self.log(f"处理: {img_path.name}")
                r = infer_one_image(self.model, img_path)
                results.append(r)

                # 右侧表格写入
                self._append_tree_row(r)

            self.current_results = results

            # 保存输出
            out_files = save_outputs(run_dirs, results)
            self.log("输出已保存。")
            self.log(f"人类报告: {out_files['human_md']}")
            self.log(f"Agent JSON: {out_files['agent_json']}")
            self.log(f"Agent JSONL: {out_files['agent_jsonl']}")

            # 新增：写入桥接索引文件（给 agent 直接读）
            current_path, latest_path = save_bridge_index(
                run_dir=run_dirs["run_dir"],
                out_root=out_root,
                input_path=input_path,
                mode=self.mode.get(),
                image_count=len(image_list),
                out_files=out_files,
                run_info_path=run_info_path
            )
            self.log(f"current.json 已保存: {current_path}")
            self.log(f"latest.json 已保存: {latest_path}")

            # 显示汇总信息
            s = out_files["summary"]
            self.log(f"统计：总数={s['total']} OK={s['ok_count']} NG={s['ng_count']} FAIL={s['fail_count']}")
            self.status_var.set("完成")

            messagebox.showinfo(
                "完成",
                f"处理完成！\n\n"
                f"运行目录：{run_dirs['run_dir']}\n"
                f"Human 输出：{out_files['human_md']}\n"
                f"Agent 输出：{out_files['agent_json']}\n"
                f"索引文件：{current_path}\n"
                f"最新索引：{latest_path}"
            )

        except Exception as e:
            self.status_var.set("失败")
            messagebox.showerror("运行失败", str(e))
            self.log(f"错误: {e}")
        finally:
            self.run_btn.config(state=tk.NORMAL)

    def _append_tree_row(self, r):
        image_name = Path(r.get("image_path", "")).name
        self.tree.insert(
            "",
            tk.END,
            values=(
                image_name,
                r.get("final_result", ""),
                r.get("abnormal_ears", ""),
                f"{r.get('final_confidence', 0.0):.4f}",
                r.get("reason", "")
            )
        )

    def _on_select_row(self, event):
        sel = self.tree.selection()
        if not sel:
            return

        idx = self.tree.index(sel[0])
        if idx < 0 or idx >= len(self.current_results):
            return

        r = self.current_results[idx]
        vis_path = r.get("summary_vis_path", "")
        if vis_path and os.path.exists(vis_path):
            self._show_image(vis_path)
        else:
            self.preview_label.config(text="没有可预览的图片")

    def _show_image(self, img_path):
        try:
            img = Image.open(img_path).convert("RGB")
            # 预览区限制尺寸
            max_w, max_h = 650, 450
            img.thumbnail((max_w, max_h))
            self.preview_imgtk = ImageTk.PhotoImage(img)
            self.preview_label.config(image=self.preview_imgtk, text="")
        except Exception as e:
            self.preview_label.config(text=f"预览失败: {e}")

def main():
    root = tk.Tk()
    app = VisionGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()