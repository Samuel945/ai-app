from ultralytics import YOLO
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import os
import csv

# =========================
# 1. 路径配置
# =========================
MODEL_PATH = r"E:\defect_project\cls_runs\yolov8n_cls_ok_crack\weights\best.pt"

# 可以是单张图片，也可以是文件夹
SOURCE_PATH = r"E:\defect_project\predict_images"

# 输出目录
OUTPUT_DIR = r"E:\defect_project\predict_results"

# =========================
# 2. 参数
# =========================
IMGSZ = 224
DEVICE = 0   # 没有 GPU 可改成 "cpu"
CONF_THRES = 0.25

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

def get_font(size=24):
    """获取字体，失败则使用默认字体"""
    try:
        # Windows 常见字体
        return ImageFont.truetype("arial.ttf", size=size)
    except:
        return ImageFont.load_default()

def annotate_image(img_path, label_text, save_path):
    """给图片加上预测文字并保存"""
    image = Image.open(img_path).convert("RGB")
    draw = ImageDraw.Draw(image)
    font = get_font(24)

    # 文本背景
    text_bbox = draw.textbbox((0, 0), label_text, font=font)
    text_w = text_bbox[2] - text_bbox[0]
    text_h = text_bbox[3] - text_bbox[1]

    padding = 10
    rect_x1, rect_y1 = 0, 0
    rect_x2, rect_y2 = text_w + padding * 2, text_h + padding * 2

    # 背景框
    draw.rectangle([rect_x1, rect_y1, rect_x2, rect_y2], fill=(0, 0, 0))
    # 文字
    draw.text((padding, padding), label_text, fill=(255, 255, 0), font=font)

    os.makedirs(os.path.dirname(save_path), exist_ok=True)
    image.save(save_path)

def collect_images(source_path):
    """收集图片文件"""
    source = Path(source_path)

    if not source.exists():
        raise FileNotFoundError(f"输入路径不存在: {source_path}")

    if source.is_file():
        if source.suffix.lower() in IMG_EXTS:
            return [source]
        else:
            raise ValueError(f"输入文件不是支持的图片格式: {source_path}")

    # 文件夹：递归收集
    imgs = []
    for p in source.rglob("*"):
        if p.is_file() and p.suffix.lower() in IMG_EXTS:
            imgs.append(p)

    if not imgs:
        raise FileNotFoundError(f"文件夹中未找到图片: {source_path}")

    return imgs

def main():
    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError(f"模型文件不存在: {MODEL_PATH}")

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    model = YOLO(MODEL_PATH)
    class_names = model.names  # 例如 {0: 'OK', 1: 'crack'}

    image_list = collect_images(SOURCE_PATH)

    csv_path = os.path.join(OUTPUT_DIR, "prediction_results.csv")
    rows = []

    print(f"\n共找到 {len(image_list)} 张图片，开始推理...\n")

    for i, img_path in enumerate(image_list, 1):
        # 单张预测
        results = model.predict(
            source=str(img_path),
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

        # top5
        top5_ids = probs.top5
        top5_confs = [float(x) for x in probs.top5conf]
        top5_str = ", ".join(
            f"{class_names[int(cid)]}:{conf:.4f}"
            for cid, conf in zip(top5_ids, top5_confs)
        )

        label_text = f"{top1_name}  {top1_conf:.4f}"

        # 保存图片
        save_name = img_path.stem + "_pred.jpg"
        save_path = os.path.join(OUTPUT_DIR, save_name)
        annotate_image(str(img_path), label_text, save_path)

        rows.append([
            str(img_path),
            top1_name,
            f"{top1_conf:.6f}",
            top5_str,
            save_path
        ])

        print(f"[{i}/{len(image_list)}] {img_path.name} -> {top1_name} ({top1_conf:.4f})")

    # 保存 CSV
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["image_path", "top1_class", "top1_conf", "top5", "saved_image"])
        writer.writerows(rows)

    print("\n===== 推理完成 =====")
    print(f"结果图片保存到: {OUTPUT_DIR}")
    print(f"结果表保存到: {csv_path}")

if __name__ == "__main__":
    main()