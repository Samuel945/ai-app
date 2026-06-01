import os
import json
import csv
import argparse
from pathlib import Path
from collections import Counter, defaultdict

import numpy as np
import matplotlib.pyplot as plt

# =========================
# 1. 全局配置
# =========================
DEFAULT_RUN_ROOT = os.getenv("DEFECT_RUN_ROOT", r"/mnt/e/defect_project/gui_runs")

plt.rcParams["font.sans-serif"] = [
    "Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"
]
plt.rcParams["axes.unicode_minus"] = False

# =========================
# 2. 工具函数
# =========================
def ensure_dir(p):
    os.makedirs(p, exist_ok=True)
    return p

def infer_gt_from_path(image_path: str):
    """
    根据文件名推断 GT：
    - 包含 ng_ / 以 ng 开头 / 含 _ng -> NG
    - 包含 ok_ / 以 ok 开头 / 含 _ok -> OK
    - 否则返回 None
    """
    name = Path(image_path).name.lower()
    if "ng_" in name or name.startswith("ng") or "_ng" in name:
        return "NG"
    if "ok_" in name or name.startswith("ok") or "_ok" in name:
        return "OK"
    return None

def _agent_json_candidates(run_dir: str):
    """
    兼容多种目录结构：
    1) <run_dir>/agent/agent_result.json
    2) <run_dir>/analytics/agent/agent_result.json
    3) <run_dir>/agent_result.json
    """
    run_dir = Path(run_dir)
    return [
        run_dir / "agent" / "agent_result.json",
        run_dir / "analytics" / "agent" / "agent_result.json",
        run_dir / "agent_result.json",
    ]

def resolve_run_dir(input_path: str):
    """
    把传入路径解析成真正的 run_dir。

    兼容以下情况：
    - 直接传 run_dir，例如 /mnt/e/defect_project/gui_runs/2026_05_21_17_19_33
    - 传 run_root，例如 /mnt/e/defect_project/gui_runs
    - 传的是 agent 子目录
    - 传的是 agent_result.json 文件本身
    """
    if not input_path:
        raise ValueError("input_path 不能为空")

    p = Path(input_path)

    if not p.exists():
        raise FileNotFoundError(f"路径不存在: {input_path}")

    # 如果传进来的是 agent_result.json 文件，直接回退到 run_dir
    if p.is_file() and p.name == "agent_result.json":
        if p.parent.name == "agent":
            return str(p.parent.parent)
        if p.parent.name == "analytics" and p.parent.parent.name == "agent":
            return str(p.parent.parent.parent)
        return str(p.parent)

    # 如果当前目录本身就能找到 agent_result.json，说明它就是 run_dir
    if any(c.exists() for c in _agent_json_candidates(str(p))):
        return str(p)

    # 如果当前目录本身是 agent 目录
    if p.name == "agent" and (p / "agent_result.json").exists():
        return str(p.parent)

    # 如果当前目录下有很多 run 子目录，找最新且包含 agent_result.json 的那个
    candidates = [x for x in p.iterdir() if x.is_dir()]
    if not candidates:
        raise RuntimeError(f"路径下没有可用的 run 目录: {input_path}")

    candidates = sorted(candidates, key=lambda x: x.stat().st_mtime, reverse=True)

    for cand in candidates:
        if any(c.exists() for c in _agent_json_candidates(str(cand))):
            return str(cand)

    raise FileNotFoundError(
        f"在路径下找不到可分析的 run 目录，也找不到 agent_result.json: {input_path}"
    )

def find_latest_run_dir(run_root):
    """
    找 run_root 下最新的 run 目录。
    如果 run_root 本身就是一个可分析的 run_dir，则直接返回它。
    """
    root = Path(run_root)
    if not root.exists():
        raise FileNotFoundError(f"run_root 不存在: {run_root}")

    # 如果 root 自己就是 run_dir
    if any(c.exists() for c in _agent_json_candidates(str(root))):
        return str(root)

    candidates = [p for p in root.iterdir() if p.is_dir()]
    if not candidates:
        raise RuntimeError(f"run_root 下没有运行目录: {run_root}")

    # 按修改时间找最新
    candidates = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)

    for cand in candidates:
        if any(c.exists() for c in _agent_json_candidates(str(cand))):
            return str(cand)

    # 如果最新子目录都没有，直接报错
    raise FileNotFoundError(
        f"run_root 下找不到包含 agent_result.json 的运行目录: {run_root}"
    )

def load_agent_pack(run_dir):
    """
    从 run_dir 里加载 agent_result.json。
    兼容：
    - run_dir/agent/agent_result.json
    - run_dir/analytics/agent/agent_result.json
    - run_dir/agent_result.json
    """
    run_dir = Path(run_dir)

    for agent_json in _agent_json_candidates(str(run_dir)):
        if agent_json.exists():
            with open(agent_json, "r", encoding="utf-8") as f:
                pack = json.load(f)
            return pack, str(agent_json)

    raise FileNotFoundError(
        f"找不到 agent_result.json，已检查路径："
        f"{[str(p) for p in _agent_json_candidates(str(run_dir))]}"
    )

def safe_float(v, default=0.0):
    try:
        return float(v)
    except:
        return default

def write_csv(path, header, rows):
    ensure_dir(Path(path).parent)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)

# =========================
# 3. 统计分析
# =========================
def compute_operational_stats(pack):
    """
    只根据推理结果做运行统计，不依赖 GT
    """
    results = pack.get("results", [])
    total = len(results)

    result_counter = Counter()
    source_mode_counter = Counter()
    abnormal_ear_counter = Counter()
    reason_counter = Counter()
    conf_by_result = defaultdict(list)
    ear_class_counter = defaultdict(Counter)

    for r in results:
        pred = r.get("final_result", "UNKNOWN")
        source_mode = r.get("source_mode", "UNKNOWN")
        abnormal_ears = r.get("abnormal_ears", "")
        reason = r.get("reason", "")
        conf = safe_float(r.get("final_confidence", 0.0))

        result_counter[pred] += 1
        source_mode_counter[source_mode] += 1
        conf_by_result[pred].append(conf)

        if abnormal_ears:
            for ear in abnormal_ears.split(","):
                ear = ear.strip()
                if ear:
                    abnormal_ear_counter[ear] += 1

        if reason:
            reason_counter[reason] += 1

        # ROI 内的类别统计
        for roi in r.get("roi_results", []):
            roi_name = roi.get("roi_name", "UNKNOWN")
            cls = roi.get("top1_class", "UNKNOWN")
            ear_class_counter[roi_name][cls] += 1

    def avg(vals):
        return float(sum(vals) / len(vals)) if vals else 0.0

    op = {
        "total": total,
        "result_distribution": dict(result_counter),
        "source_mode_distribution": dict(source_mode_counter),
        "abnormal_ear_distribution": dict(abnormal_ear_counter),
        "reason_distribution": dict(reason_counter),
        "avg_conf_by_result": {
            k: avg(v) for k, v in conf_by_result.items()
        },
        "ear_class_distribution": {
            k: dict(v) for k, v in ear_class_counter.items()
        },
    }
    return op

def compute_labeled_metrics(pack):
    """
    如果文件名带 ng_/ok_，可做带 GT 的评估
    """
    results = pack.get("results", [])
    labeled = []
    cm = Counter()

    correct = 0
    total = 0

    for r in results:
        gt = infer_gt_from_path(r.get("image_path", ""))
        pred = r.get("final_result", "").strip().upper()
        if gt not in ("OK", "NG"):
            continue
        if pred not in ("OK", "NG"):
            continue

        labeled.append((gt, pred, r))
        cm[(gt, pred)] += 1
        total += 1
        if gt == pred:
            correct += 1

    if total == 0:
        return {
            "available": False,
            "total": 0
        }

    # 以 NG 为正类
    tp_ng = cm[("NG", "NG")]
    fp_ng = cm[("OK", "NG")]
    fn_ng = cm[("NG", "OK")]

    ng_precision = tp_ng / (tp_ng + fp_ng) if (tp_ng + fp_ng) else 0.0
    ng_recall = tp_ng / (tp_ng + fn_ng) if (tp_ng + fn_ng) else 0.0
    ng_f1 = (
        2 * ng_precision * ng_recall / (ng_precision + ng_recall)
        if (ng_precision + ng_recall) else 0.0
    )

    # 以 OK 为正类
    tp_ok = cm[("OK", "OK")]
    fp_ok = cm[("NG", "OK")]
    fn_ok = cm[("OK", "NG")]

    ok_precision = tp_ok / (tp_ok + fp_ok) if (tp_ok + fp_ok) else 0.0
    ok_recall = tp_ok / (tp_ok + fn_ok) if (tp_ok + fn_ok) else 0.0
    ok_f1 = (
        2 * ok_precision * ok_recall / (ok_precision + ok_recall)
        if (ok_precision + ok_recall) else 0.0
    )

    fp_cases = []
    fn_cases = []
    wrong_cases = []

    for gt, pred, r in labeled:
        if gt != pred:
            wrong_cases.append({
                "image_path": r.get("image_path", ""),
                "gt": gt,
                "pred": pred,
                "abnormal_ears": r.get("abnormal_ears", ""),
                "confidence": safe_float(r.get("final_confidence", 0.0)),
                "reason": r.get("reason", ""),
                "summary_vis_path": r.get("summary_vis_path", "")
            })
            if gt == "OK" and pred == "NG":
                fp_cases.append(wrong_cases[-1])
            elif gt == "NG" and pred == "OK":
                fn_cases.append(wrong_cases[-1])

    return {
        "available": True,
        "total": total,
        "correct": correct,
        "accuracy": correct / total if total else 0.0,
        "confusion_matrix": {
            "OK_OK": cm[("OK", "OK")],
            "OK_NG": cm[("OK", "NG")],
            "NG_OK": cm[("NG", "OK")],
            "NG_NG": cm[("NG", "NG")]
        },
        "ok_metrics": {
            "precision": ok_precision,
            "recall": ok_recall,
            "f1": ok_f1
        },
        "ng_metrics": {
            "precision": ng_precision,
            "recall": ng_recall,
            "f1": ng_f1
        },
        "wrong_cases": wrong_cases,
        "fp_cases": fp_cases,
        "fn_cases": fn_cases
    }

def build_roi_stats(pack):
    """
    统计每个耳朵的异常次数、类别分布
    """
    results = pack.get("results", [])
    roi_ng_counter = Counter()
    roi_class_counter = defaultdict(Counter)
    roi_conf_list = defaultdict(list)

    for r in results:
        for roi in r.get("roi_results", []):
            roi_name = roi.get("roi_name", "UNKNOWN")
            cls = roi.get("top1_class", "UNKNOWN")
            conf = safe_float(roi.get("top1_conf", 0.0))

            roi_class_counter[roi_name][cls] += 1
            roi_conf_list[roi_name].append(conf)

            if cls != "OK":
                roi_ng_counter[roi_name] += 1

    roi_stats = []
    all_count = len(results)

    for roi_name in ["LT_EAR", "LB_EAR", "RT_EAR", "RB_EAR"]:
        ng_count = roi_ng_counter.get(roi_name, 0)
        roi_stats.append({
            "roi_name": roi_name,
            "ng_count": ng_count,
            "ng_rate": ng_count / all_count if all_count else 0.0,
            "class_distribution": dict(roi_class_counter.get(roi_name, {})),
            "avg_conf": float(np.mean(roi_conf_list[roi_name])) if roi_conf_list[roi_name] else 0.0
        })

    return roi_stats

def build_recommendations(op_stats, labeled_metrics, roi_stats):
    recs = []

    # ROI 异常集中
    roi_sorted = sorted(roi_stats, key=lambda x: x["ng_count"], reverse=True)
    if roi_sorted and roi_sorted[0]["ng_count"] > 0:
        top_roi = roi_sorted[0]
        recs.append(
            f"异常主要集中在 {top_roi['roi_name']}，建议优先检查该位置的治具、光照、ROI 参数和样本一致性。"
        )

    # 如果能算性能，再给模型建议
    if labeled_metrics.get("available"):
        acc = labeled_metrics.get("accuracy", 0.0)
        ng_recall = labeled_metrics.get("ng_metrics", {}).get("recall", 0.0)
        if acc < 0.98:
            recs.append("当前准确率偏低，建议补充难例样本并检查标注/规则是否存在系统性偏差。")
        if ng_recall < 0.95:
            recs.append("NG 召回偏低，建议重点增加缺陷样本和边界样本，降低漏检风险。")

    # 置信度建议
    avg_ng_conf = op_stats.get("avg_conf_by_result", {}).get("NG", 0.0)
    avg_ok_conf = op_stats.get("avg_conf_by_result", {}).get("OK", 0.0)
    if avg_ok_conf and avg_ng_conf and avg_ok_conf - avg_ng_conf < 0.02:
        recs.append("OK/NG 置信度区分不够明显，建议优化训练样本质量或重新检查分类边界。")

    if not recs:
        recs.append("当前结果较稳定，建议持续积累误判样本并做周期性复盘。")

    return recs

# =========================
# 4. 图表生成
# =========================
def _save_fig(path):
    plt.tight_layout()
    plt.savefig(path, dpi=160, bbox_inches="tight")
    plt.close()

def generate_charts(run_dir, pack, op_stats, labeled_metrics, roi_stats):
    analytics_dir = ensure_dir(Path(run_dir) / "analytics")
    charts_dir = ensure_dir(analytics_dir / "charts")

    chart_paths = {}

    # 1) 结果占比饼图
    result_dist = op_stats["result_distribution"]
    labels = list(result_dist.keys())
    sizes = list(result_dist.values())
    if labels:
        plt.figure(figsize=(6, 6))
        plt.pie(sizes, labels=labels, autopct="%1.1f%%", startangle=90)
        plt.title("结果分布")
        chart_paths["result_pie"] = str(charts_dir / "result_pie.png")
        _save_fig(chart_paths["result_pie"])

    # 2) 异常耳朵柱状图
    ear_dist = op_stats["abnormal_ear_distribution"]
    if ear_dist:
        items = sorted(ear_dist.items(), key=lambda x: x[1], reverse=True)
        xs = [k for k, _ in items]
        ys = [v for _, v in items]
        plt.figure(figsize=(8, 5))
        plt.bar(xs, ys, color="#d9534f")
        plt.title("异常耳朵分布")
        plt.ylabel("次数")
        plt.grid(axis="y", alpha=0.3)
        chart_paths["abnormal_ears_bar"] = str(charts_dir / "abnormal_ears_bar.png")
        _save_fig(chart_paths["abnormal_ears_bar"])

    # 3) 置信度分布
    results = pack.get("results", [])
    ok_conf = [safe_float(r.get("final_confidence", 0.0)) for r in results if r.get("final_result") == "OK"]
    ng_conf = [safe_float(r.get("final_confidence", 0.0)) for r in results if r.get("final_result") == "NG"]

    if ok_conf or ng_conf:
        plt.figure(figsize=(8, 5))
        if ok_conf:
            plt.hist(ok_conf, bins=20, alpha=0.65, label="OK", color="#5cb85c")
        if ng_conf:
            plt.hist(ng_conf, bins=20, alpha=0.65, label="NG", color="#d9534f")
        plt.title("置信度分布")
        plt.xlabel("confidence")
        plt.ylabel("count")
        plt.legend()
        plt.grid(alpha=0.2)
        chart_paths["confidence_hist"] = str(charts_dir / "confidence_hist.png")
        _save_fig(chart_paths["confidence_hist"])

    # 4) 原因 TopN
    reason_counter = Counter(op_stats.get("reason_distribution", {}))
    if reason_counter:
        items = reason_counter.most_common(10)
        xs = [k for k, _ in items]
        ys = [v for _, v in items]
        plt.figure(figsize=(10, 5))
        plt.barh(xs[::-1], ys[::-1], color="#0275d8")
        plt.title("Top 10 结果原因")
        plt.xlabel("次数")
        plt.grid(axis="x", alpha=0.2)
        chart_paths["reason_top"] = str(charts_dir / "reason_top.png")
        _save_fig(chart_paths["reason_top"])

    # 5) 混淆矩阵
    if labeled_metrics.get("available"):
        cm = labeled_metrics["confusion_matrix"]
        mat = np.array([
            [cm["OK_OK"], cm["OK_NG"]],
            [cm["NG_OK"], cm["NG_NG"]],
        ])
        plt.figure(figsize=(6, 5))
        plt.imshow(mat, cmap="Blues")
        plt.title("混淆矩阵")
        plt.xticks([0, 1], ["Pred OK", "Pred NG"])
        plt.yticks([0, 1], ["GT OK", "GT NG"])
        plt.colorbar()
        for i in range(2):
            for j in range(2):
                plt.text(j, i, int(mat[i, j]), ha="center", va="center", color="black", fontsize=12)
        chart_paths["confusion_matrix"] = str(charts_dir / "confusion_matrix.png")
        _save_fig(chart_paths["confusion_matrix"])

    # 6) ROI 异常率柱状图
    if roi_stats:
        xs = [x["roi_name"] for x in roi_stats]
        ys = [x["ng_count"] for x in roi_stats]
        plt.figure(figsize=(8, 5))
        plt.bar(xs, ys, color="#f0ad4e")
        plt.title("ROI 异常次数")
        plt.ylabel("次数")
        plt.grid(axis="y", alpha=0.25)
        chart_paths["roi_ng_bar"] = str(charts_dir / "roi_ng_bar.png")
        _save_fig(chart_paths["roi_ng_bar"])

    return chart_paths, str(charts_dir)

# =========================
# 5. 报告生成
# =========================
def generate_report_md(pack, op_stats, labeled_metrics, roi_stats, chart_paths, recommendations):
    lines = []
    lines.append("# 视觉结果分析报告\n")

    lines.append("## 1. 运行概况")
    lines.append(f"- 总样本数：{op_stats['total']}")
    lines.append(f"- 结果分布：{op_stats['result_distribution']}")
    lines.append(f"- 来源模式分布：{op_stats['source_mode_distribution']}")
    lines.append("")

    if labeled_metrics.get("available"):
        lines.append("## 2. 带 GT 的性能评估")
        lines.append(f"- 标注样本数：{labeled_metrics['total']}")
        lines.append(f"- 正确数：{labeled_metrics['correct']}")
        lines.append(f"- 准确率：{labeled_metrics['accuracy']:.4f}")
        lines.append(f"- OK 指标：{labeled_metrics['ok_metrics']}")
        lines.append(f"- NG 指标：{labeled_metrics['ng_metrics']}")
        lines.append("")

    lines.append("## 3. 异常耳朵统计")
    for item in roi_stats:
        lines.append(
            f"- {item['roi_name']}: ng_count={item['ng_count']}, ng_rate={item['ng_rate']:.4f}, avg_conf={item['avg_conf']:.4f}"
        )
    lines.append("")

    lines.append("## 4. 主要原因 Top")
    reason_dist = Counter(op_stats.get("reason_distribution", {}))
    for reason, cnt in reason_dist.most_common(10):
        lines.append(f"- {reason}: {cnt}")
    lines.append("")

    lines.append("## 5. 图表")
    for k, v in chart_paths.items():
        lines.append(f"- {k}: {v}")
    lines.append("")

    lines.append("## 6. 建议")
    for rec in recommendations:
        lines.append(f"- {rec}")
    lines.append("")

    return "\n".join(lines)

def save_bundle_json(run_dir, pack, op_stats, labeled_metrics, roi_stats, chart_paths, recommendations):
    bundle = {
        "run_dir": str(run_dir),
        "summary": {
            "total": op_stats["total"],
            "result_distribution": op_stats["result_distribution"],
            "source_mode_distribution": op_stats["source_mode_distribution"],
            "avg_conf_by_result": op_stats["avg_conf_by_result"],
        },
        "gt_metrics": labeled_metrics,
        "roi_stats": roi_stats,
        "charts": chart_paths,
        "recommendations": recommendations,
        "results": [
            {
                "image_path": r.get("image_path", ""),
                "source_mode": r.get("source_mode", ""),
                "final_result": r.get("final_result", ""),
                "abnormal_ears": r.get("abnormal_ears", ""),
                "final_confidence": safe_float(r.get("final_confidence", 0.0)),
                "reason": r.get("reason", ""),
                "roi_results": r.get("roi_results", []),
                "summary_vis_path": r.get("summary_vis_path", "")
            }
            for r in pack.get("results", [])
        ]
    }

    analytics_dir = ensure_dir(Path(run_dir) / "analytics")
    bundle_path = analytics_dir / "agent_analysis_bundle.json"
    with open(bundle_path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, ensure_ascii=False, indent=2)
    return str(bundle_path), bundle

def save_wrong_cases_csv(run_dir, labeled_metrics):
    analytics_dir = ensure_dir(Path(run_dir) / "analytics")
    wrong_csv = analytics_dir / "wrong_cases.csv"

    wrong_cases = labeled_metrics.get("wrong_cases", [])
    with open(wrong_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow([
            "image_path", "gt", "pred", "abnormal_ears",
            "confidence", "reason", "summary_vis_path"
        ])
        for r in wrong_cases:
            writer.writerow([
                r.get("image_path", ""),
                r.get("gt", ""),
                r.get("pred", ""),
                r.get("abnormal_ears", ""),
                f"{safe_float(r.get('confidence', 0.0)):.6f}",
                r.get("reason", ""),
                r.get("summary_vis_path", "")
            ])
    return str(wrong_csv)

def save_roi_stats_csv(run_dir, roi_stats):
    analytics_dir = ensure_dir(Path(run_dir) / "analytics")
    roi_csv = analytics_dir / "roi_stats.csv"

    with open(roi_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["roi_name", "ng_count", "ng_rate", "avg_conf", "class_distribution"])
        for item in roi_stats:
            writer.writerow([
                item["roi_name"],
                item["ng_count"],
                f"{item['ng_rate']:.6f}",
                f"{item['avg_conf']:.6f}",
                json.dumps(item["class_distribution"], ensure_ascii=False)
            ])
    return str(roi_csv)

# =========================
# 6. 对外工具函数（给 Agent SDK 用）
# =========================
def get_run_summary(run_dir):
    pack, _ = load_agent_pack(run_dir)
    op_stats = compute_operational_stats(pack)
    labeled_metrics = compute_labeled_metrics(pack)
    roi_stats = build_roi_stats(pack)
    return {
        "run_dir": str(run_dir),
        "summary": {
            "total": op_stats["total"],
            "result_distribution": op_stats["result_distribution"],
            "source_mode_distribution": op_stats["source_mode_distribution"],
            "abnormal_ear_distribution": op_stats["abnormal_ear_distribution"],
            "avg_conf_by_result": op_stats["avg_conf_by_result"]
        },
        "gt_metrics": labeled_metrics,
        "roi_stats": roi_stats
    }

def get_wrong_cases(run_dir, top_n=20):
    pack, _ = load_agent_pack(run_dir)
    labeled_metrics = compute_labeled_metrics(pack)
    wrong_cases = labeled_metrics.get("wrong_cases", [])[:top_n]
    return {
        "run_dir": str(run_dir),
        "count": len(wrong_cases),
        "wrong_cases": wrong_cases
    }

def get_roi_stats(run_dir, roi_name=None):
    pack, _ = load_agent_pack(run_dir)
    roi_stats = build_roi_stats(pack)
    if roi_name:
        roi_stats = [x for x in roi_stats if x["roi_name"] == roi_name]
    return {
        "run_dir": str(run_dir),
        "roi_stats": roi_stats
    }

def get_charts(run_dir):
    analytics_dir = Path(run_dir) / "analytics" / "charts"
    if not analytics_dir.exists():
        raise FileNotFoundError(f"charts 目录不存在: {analytics_dir}")
    chart_files = sorted([str(p) for p in analytics_dir.glob("*.png")])
    return {
        "run_dir": str(run_dir),
        "charts": chart_files
    }

def generate_analysis_report(run_dir):
    return analyze_run(run_dir)

# =========================
# 7. 主流程
# =========================
def analyze_run(run_dir):
    run_dir = resolve_run_dir(run_dir)
    pack, agent_json_path = load_agent_pack(run_dir)

    op_stats = compute_operational_stats(pack)
    labeled_metrics = compute_labeled_metrics(pack)
    roi_stats = build_roi_stats(pack)
    recommendations = build_recommendations(op_stats, labeled_metrics, roi_stats)

    # 输出目录
    analytics_dir = ensure_dir(Path(run_dir) / "analytics")

    # 图表
    chart_paths, charts_dir = generate_charts(run_dir, pack, op_stats, labeled_metrics, roi_stats)

    # 报告
    md_report = generate_report_md(pack, op_stats, labeled_metrics, roi_stats, chart_paths, recommendations)
    md_path = analytics_dir / "analysis_report.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_report)

    # JSON 报告
    json_report = {
        "run_dir": str(run_dir),
        "agent_json_path": agent_json_path,
        "operational_stats": op_stats,
        "gt_metrics": labeled_metrics,
        "roi_stats": roi_stats,
        "recommendations": recommendations,
        "charts": chart_paths
    }
    json_path = analytics_dir / "analysis_report.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_report, f, ensure_ascii=False, indent=2)

    # Agent 绑定包
    bundle_path, bundle = save_bundle_json(
        run_dir, pack, op_stats, labeled_metrics, roi_stats, chart_paths, recommendations
    )

    # 误判样本
    wrong_csv = save_wrong_cases_csv(run_dir, labeled_metrics)
    roi_csv = save_roi_stats_csv(run_dir, roi_stats)

    print("\n===== 分析完成 =====")
    print(f"Run目录: {run_dir}")
    print(f"Agent输入: {agent_json_path}")
    print(f"Markdown报告: {md_path}")
    print(f"JSON报告: {json_path}")
    print(f"Agent绑定包: {bundle_path}")
    print(f"误判样本: {wrong_csv}")
    print(f"ROI统计: {roi_csv}")
    print(f"图表目录: {charts_dir}")

    return {
        "run_dir": str(run_dir),
        "agent_json_path": agent_json_path,
        "analysis_report_md": str(md_path),
        "analysis_report_json": str(json_path),
        "agent_bundle_json": str(bundle_path),
        "wrong_cases_csv": str(wrong_csv),
        "roi_stats_csv": str(roi_csv),
        "charts_dir": str(charts_dir),
        "summary": op_stats,
        "gt_metrics": labeled_metrics,
        "roi_stats": roi_stats,
        "recommendations": recommendations
    }

def main():
    parser = argparse.ArgumentParser(description="视觉结果分析 + Agent 桥接工具")
    parser.add_argument(
        "--run_dir",
        type=str,
        default="",
        help="指定一次运行目录，例如 /mnt/e/defect_project/gui_runs/2025_01_08_15_30_00"
    )
    parser.add_argument(
        "--run_root",
        type=str,
        default=DEFAULT_RUN_ROOT,
        help="运行根目录，用于自动找最新 run"
    )
    args = parser.parse_args()

    if args.run_dir:
        run_dir = resolve_run_dir(args.run_dir)
    else:
        run_dir = find_latest_run_dir(args.run_root)

    analyze_run(run_dir)

if __name__ == "__main__":
    main()