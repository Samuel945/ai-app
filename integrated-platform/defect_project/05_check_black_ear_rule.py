import cv2
import json
import csv
import os
import re
from pathlib import Path
import numpy as np

# =========================
# 1. 路径配置
# =========================
CROP_DIR = r"E:\defect_project\defect_dataset\images_raw"
MANIFEST_PATH = r"E:\defect_project\defect_dataset\manifest.jsonl"

OUT_DIR = r"E:\defect_project\defect_dataset\rule_result"
VIS_DIR = os.path.join(OUT_DIR, "vis")
NG_DIR = os.path.join(OUT_DIR, "ng")
os.makedirs(VIS_DIR, exist_ok=True)
os.makedirs(NG_DIR, exist_ok=True)

RESULT_JSONL = os.path.join(OUT_DIR, "crop_results.jsonl")
SUMMARY_CSV = os.path.join(OUT_DIR, "summary.csv")

# 人工修正表
MANUAL_OVERRIDE_CSV = os.path.join(OUT_DIR, "manual_override.csv")

IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp"}

# =========================
# 2. 阈值参数
# =========================
# 灰度值小于这个值，认为是“黑色”
# 如果你的耳朵偏深灰，可以适当调大，比如 90~110
BLACK_THRESH = 40

# 先保留你现在这套全局阈值
BLACK_RATIO_THRESHOLD = 0.072
MIN_BLACK_AREA = 40
MIN_LARGEST_COMPONENT_AREA = 100

# 形态学去噪
KERNEL_SIZE = 3

EXPECTED_ROIS = ["LT_EAR", "LB_EAR", "RT_EAR", "RB_EAR"]

# =========================
# 3. 4个 ROI 分开阈值
#    其他 3 个 ROI 先保持不变
#    RB 单独加严
# =========================
ROI_RULES = {
    "LT_EAR": {
        "black_ratio_threshold": BLACK_RATIO_THRESHOLD,
        "min_black_area": MIN_BLACK_AREA,
        "min_largest_component_area": MIN_LARGEST_COMPONENT_AREA,
        "left_strip_ratio": None,
    },
    "LB_EAR": {
        "black_ratio_threshold": BLACK_RATIO_THRESHOLD,
        "min_black_area": MIN_BLACK_AREA,
        "min_largest_component_area": MIN_LARGEST_COMPONENT_AREA,
        "left_strip_ratio": None,
    },
    "RT_EAR": {
        "black_ratio_threshold": BLACK_RATIO_THRESHOLD,
        "min_black_area": MIN_BLACK_AREA,
        "min_largest_component_area": MIN_LARGEST_COMPONENT_AREA,
        "left_strip_ratio": None,
    },
    "RB_EAR": {
        # RB 单独加严
        "black_ratio_threshold": BLACK_RATIO_THRESHOLD,
        "min_black_area": 180,
        "min_largest_component_area": 100,
        # RB 左侧黑带占比要求
        "left_strip_ratio": 0.23,
    }
}

def load_manifest(manifest_path):
    """
    从 manifest.jsonl 读取：
    crop_path -> source_image, roi_name
    """
    mapping = {}
    if not os.path.exists(manifest_path):
        return mapping

    with open(manifest_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                crop_path = obj.get("crop_path", "")
                if crop_path:
                    mapping[os.path.abspath(crop_path)] = {
                        "source_image": obj.get("source_image", ""),
                        "roi_name": obj.get("roi_name", "")
                    }
            except Exception:
                continue
    return mapping

def load_manual_override(csv_path):
    """
    读取人工修正表：
    crop_name,result
    xxx.jpg,NG
    yyy.jpg,OK
    """
    mapping = {}
    if not os.path.exists(csv_path):
        return mapping

    with open(csv_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            crop_name = row.get("crop_name", "").strip()
            result = row.get("result", "").strip().upper()
            if crop_name and result in ("OK", "NG"):
                mapping[crop_name] = result
    return mapping

def parse_filename(name):
    """
    兼容 crop 文件名格式：
    xxx_LT_EAR.jpg / xxx_LB_EAR.jpg / xxx_RT_EAR.jpg / xxx_RB_EAR.jpg
    """
    stem = Path(name).stem
    for roi in EXPECTED_ROIS:
        suffix = "_" + roi
        if stem.endswith(suffix):
            source_stem = stem[:-len(suffix)]
            return source_stem, roi
    return stem, "UNKNOWN"

def analyze_black_region(img):
    """
    返回：
    black_area, black_ratio, largest_component_area, left_strip_ratio, mask
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # 黑色提取：灰度越小越黑
    mask = (gray < BLACK_THRESH).astype(np.uint8) * 255

    # 去噪
    kernel = np.ones((KERNEL_SIZE, KERNEL_SIZE), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    black_area = cv2.countNonZero(mask)
    h, w = mask.shape[:2]
    black_ratio = black_area / float(h * w)

    # 最大连通域面积
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    largest_component_area = 0
    if num_labels > 1:
        # stats[0] 是背景
        areas = stats[1:, cv2.CC_STAT_AREA]
        if len(areas) > 0:
            largest_component_area = int(np.max(areas))

    # 左边 20% 区域黑色占比
    left_w = max(3, w // 5)
    left_strip = mask[:, :left_w]
    left_strip_ratio = cv2.countNonZero(left_strip) / float(left_strip.size)

    return black_area, black_ratio, largest_component_area, left_strip_ratio, mask

def judge_ok_ng(black_area, black_ratio, largest_component_area, left_strip_ratio, roi_name):
    """
    按 ROI 分开判断：
    - LT/LB/RT：沿用原来的全局阈值
    - RB：单独加严，增加左侧黑带占比判断
    """
    rule = ROI_RULES.get(roi_name, {
        "black_ratio_threshold": BLACK_RATIO_THRESHOLD,
        "min_black_area": MIN_BLACK_AREA,
        "min_largest_component_area": MIN_LARGEST_COMPONENT_AREA,
        "left_strip_ratio": None,
    })

    ok = (
        black_ratio >= rule["black_ratio_threshold"] and
        black_area >= rule["min_black_area"] and
        largest_component_area >= rule["min_largest_component_area"]
    )

    # RB 额外规则：左边黑带要够明显
    if roi_name == "RB_EAR" and rule.get("left_strip_ratio") is not None:
        ok = ok and (left_strip_ratio >= rule["left_strip_ratio"])

    return "OK" if ok else "NG"

def draw_result(img, roi_name, result, black_area, black_ratio, largest_component_area, left_strip_ratio=None):
    vis = img.copy()
    color = (0, 255, 0) if result == "OK" else (0, 0, 255)

    text1 = f"{roi_name} {result}"
    text2 = f"area={black_area}, ratio={black_ratio:.3f}, largest={largest_component_area}"

    if roi_name == "RB_EAR" and left_strip_ratio is not None:
        text2 += f", left={left_strip_ratio:.3f}"

    cv2.rectangle(vis, (2, 2), (vis.shape[1] - 2, vis.shape[0] - 2), color, 2)
    cv2.putText(vis, text1, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA)
    cv2.putText(vis, text2, (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2, cv2.LINE_AA)
    return vis

def main():
    manifest_map = load_manifest(MANIFEST_PATH)
    manual_override_map = load_manual_override(MANUAL_OVERRIDE_CSV)

    crop_dir = Path(CROP_DIR)
    if not crop_dir.exists():
        raise FileNotFoundError(f"裁剪图目录不存在: {CROP_DIR}")

    crop_files = sorted([p for p in crop_dir.iterdir() if p.suffix.lower() in IMG_EXTS])
    if not crop_files:
        raise RuntimeError(f"没有找到裁剪图: {CROP_DIR}")

    # 结果容器
    per_image = {}
    total = 0
    ng_count = 0

    # 清空旧结果
    if os.path.exists(RESULT_JSONL):
        os.remove(RESULT_JSONL)
    if os.path.exists(SUMMARY_CSV):
        os.remove(SUMMARY_CSV)

    with open(RESULT_JSONL, "a", encoding="utf-8") as jf:
        for crop_path in crop_files:
            total += 1

            img = cv2.imread(str(crop_path))
            if img is None:
                print(f"[跳过] 无法读取: {crop_path.name}")
                continue

            abs_path = os.path.abspath(str(crop_path))
            if abs_path in manifest_map:
                source_image = manifest_map[abs_path].get("source_image", "")
                roi_name = manifest_map[abs_path].get("roi_name", "")
            else:
                source_image, roi_name = parse_filename(crop_path.name)

            black_area, black_ratio, largest_area, left_strip_ratio, mask = analyze_black_region(img)
            rule_result = judge_ok_ng(black_area, black_ratio, largest_area, left_strip_ratio, roi_name)

            # 人工修正：如果 manual_override.csv 里配置了，就以人工结果为准
            final_result = manual_override_map.get(crop_path.name, rule_result)

            if final_result == "NG":
                ng_count += 1

            # 保存可视化图
            vis = draw_result(img, roi_name, final_result, black_area, black_ratio, largest_area, left_strip_ratio)
            vis_path = os.path.join(VIS_DIR, crop_path.name)
            cv2.imwrite(vis_path, vis)

            # NG 单独拷贝一份方便查看
            if final_result == "NG":
                ng_path = os.path.join(NG_DIR, crop_path.name)
                cv2.imwrite(ng_path, img)

            record = {
                "crop_name": crop_path.name,
                "source_image": source_image,
                "roi_name": roi_name,
                "black_area": int(black_area),
                "black_ratio": float(black_ratio),
                "largest_component_area": int(largest_area),
                "left_strip_ratio": float(left_strip_ratio),
                "rule_result": rule_result,
                "result": final_result
            }
            jf.write(json.dumps(record, ensure_ascii=False) + "\n")

            if source_image not in per_image:
                per_image[source_image] = {}
            per_image[source_image][roi_name] = final_result

            print(f"[{final_result}] {crop_path.name} | area={black_area}, ratio={black_ratio:.4f}, "
                  f"largest={largest_area}, left={left_strip_ratio:.4f}")

    # 汇总到 CSV
    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["source_image", "LT_EAR", "LB_EAR", "RT_EAR", "RB_EAR", "final_result"])

        for source_image, roi_map in sorted(per_image.items(), key=lambda x: x[0]):
            roi_results = []
            for roi in EXPECTED_ROIS:
                roi_results.append(roi_map.get(roi, "MISS"))

            # 只要有一个不是 OK，就判 NG
            final_result = "OK" if all(r == "OK" for r in roi_results) else "NG"
            writer.writerow([source_image] + roi_results + [final_result])

    print("\n===== 规则判定完成 =====")
    print(f"总裁剪图数量: {total}")
    print(f"NG 数量: {ng_count}")
    print(f"可视化结果: {VIS_DIR}")
    print(f"NG 图片目录: {NG_DIR}")
    print(f"单图结果: {RESULT_JSONL}")
    print(f"汇总 CSV: {SUMMARY_CSV}")
    print("\n当前阈值：")
    print(f"  BLACK_THRESH = {BLACK_THRESH}")
    print(f"  BLACK_RATIO_THRESHOLD = {BLACK_RATIO_THRESHOLD}")
    print(f"  MIN_BLACK_AREA = {MIN_BLACK_AREA}")
    print(f"  MIN_LARGEST_COMPONENT_AREA = {MIN_LARGEST_COMPONENT_AREA}")
    print("\n分 ROI 阈值：")
    for roi, rule in ROI_RULES.items():
        print(f"  {roi}: ratio={rule['black_ratio_threshold']}, "
              f"area={rule['min_black_area']}, "
              f"largest={rule['min_largest_component_area']}, "
              f"left={rule['left_strip_ratio']}")

if __name__ == "__main__":
    main()