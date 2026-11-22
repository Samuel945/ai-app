import cv2
import json
import os
from pathlib import Path

# =========================
# 1. 路径配置
# =========================
INPUT_DIR = r"E:\defect_project\datasets\images"
OUT_DIR = r"E:\defect_project\roi_debug"
PRODUCT_JSON_DIR = os.path.join(OUT_DIR, "product_jsons")
VIS_DIR = os.path.join(OUT_DIR, "product_vis")

os.makedirs(PRODUCT_JSON_DIR, exist_ok=True)
os.makedirs(VIS_DIR, exist_ok=True)

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}

def find_product_bbox(img):
    """返回 (x, y, w, h, binary)；找不到则返回 None, binary"""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)

    # 反向二值化：黑色产品变白
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # 形态学闭运算：连通断裂区域
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=2)

    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None, binary

    largest = max(contours, key=cv2.contourArea)
    x, y, bw, bh = cv2.boundingRect(largest)

    # 可选：过滤很小的框
    if bw < 50 or bh < 50:
        return None, binary

    return (int(x), int(y), int(bw), int(bh)), binary

def process_one_image(img_path):
    img = cv2.imread(str(img_path))
    if img is None:
        print(f"[跳过] 无法读取图片: {img_path.name}")
        return False

    h, w = img.shape[:2]
    bbox, binary = find_product_bbox(img)

    stem = img_path.stem
    vis_path = os.path.join(VIS_DIR, f"{stem}_bbox.jpg")
    bin_path = os.path.join(OUT_DIR, f"{stem}_binary.jpg")
    json_path = os.path.join(PRODUCT_JSON_DIR, f"{stem}.json")

    # 保存二值图，方便你排查阈值问题
    cv2.imwrite(bin_path, binary)

    if bbox is None:
        print(f"[失败] 没找到产品框: {img_path.name}")
        return False

    x, y, bw, bh = bbox

    vis = img.copy()
    cv2.rectangle(vis, (x, y), (x + bw, y + bh), (0, 0, 255), 3)
    cv2.putText(
        vis,
        f"BBox x={x}, y={y}, w={bw}, h={bh}",
        (x, max(30, y - 10)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (0, 0, 255),
        2
    )

    cv2.imwrite(vis_path, vis)

    bbox_data = {
        "image_name": img_path.name,
        "image_path": str(img_path),
        "image_size": {"width": w, "height": h},
        "bbox": {"x": x, "y": y, "w": bw, "h": bh}
    }

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(bbox_data, f, ensure_ascii=False, indent=2)

    print(f"[OK] {img_path.name} -> product bbox saved")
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

    print("\n===== 01 完成 =====")
    print(f"成功: {ok}")
    print(f"失败: {fail}")
    print(f"产品框 JSON 输出: {PRODUCT_JSON_DIR}")
    print(f"可视化输出: {VIS_DIR}")

if __name__ == "__main__":
    main()