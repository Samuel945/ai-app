import os
import json
from pathlib import Path
from typing import Optional, Dict, Any, List

# =========================
# 1. 基础路径
# =========================
DEFAULT_ANALYTICS_NAME = "analytics"
DEFAULT_BUNDLE_NAME = "agent_analysis_bundle.json"
DEFAULT_REPORT_JSON_NAME = "analysis_report.json"
DEFAULT_REPORT_MD_NAME = "analysis_report.md"

# =========================
# 2. 工具函数
# =========================
def _to_path(p) -> Path:
    return p if isinstance(p, Path) else Path(str(p))

def _load_json(path: str) -> Dict[str, Any]:
    p = _to_path(path)
    if not p.exists():
        raise FileNotFoundError(f"JSON 文件不存在: {path}")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)

def _find_latest_run_dir(run_root: str) -> str:
    root = _to_path(run_root)
    if not root.exists():
        raise FileNotFoundError(f"run_root 不存在: {run_root}")

    candidates = [p for p in root.iterdir() if p.is_dir()]
    if not candidates:
        raise RuntimeError(f"run_root 下没有运行目录: {run_root}")

    candidates = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)
    return str(candidates[0])

def _resolve_run_dir(run_dir: str = "", run_root: str = "") -> str:
    if run_dir and str(run_dir).strip():
        return str(run_dir)
    if run_root and str(run_root).strip():
        return _find_latest_run_dir(run_root)
    raise ValueError("必须提供 run_dir 或 run_root")

def _bundle_path(run_dir: str) -> str:
    return str(_to_path(run_dir) / DEFAULT_ANALYTICS_NAME / DEFAULT_BUNDLE_NAME)

def _report_json_path(run_dir: str) -> str:
    return str(_to_path(run_dir) / DEFAULT_ANALYTICS_NAME / DEFAULT_REPORT_JSON_NAME)

def _report_md_path(run_dir: str) -> str:
    return str(_to_path(run_dir) / DEFAULT_ANALYTICS_NAME / DEFAULT_REPORT_MD_NAME)

def _load_bundle(run_dir: str) -> Dict[str, Any]:
    bundle_file = _bundle_path(run_dir)
    return _load_json(bundle_file)

# =========================
# 3. 对外工具：Agent 可调用
# =========================
def get_agent_bundle(run_dir: str = "", run_root: str = "") -> Dict[str, Any]:
    """
    返回整个 agent_analysis_bundle.json 的内容。
    """
    rd = _resolve_run_dir(run_dir, run_root)
    return _load_bundle(rd)

def get_run_summary(run_dir: str = "", run_root: str = "") -> Dict[str, Any]:
    """
    返回一次运行的摘要信息：
    - 总数
    - 结果分布
    - 来源模式分布
    - 平均置信度
    - GT 指标（如果有）
    - ROI 统计概览
    """
    rd = _resolve_run_dir(run_dir, run_root)
    bundle = _load_bundle(rd)

    summary = bundle.get("summary", {})
    gt_metrics = bundle.get("gt_metrics", {})
    roi_stats = bundle.get("roi_stats", [])

    return {
        "run_dir": rd,
        "summary": summary,
        "gt_metrics": gt_metrics,
        "roi_stats": roi_stats,
        "recommendations": bundle.get("recommendations", []),
        "charts": bundle.get("charts", {}),
        "report_files": {
            "analysis_report_json": _report_json_path(rd),
            "analysis_report_md": _report_md_path(rd),
            "agent_bundle_json": _bundle_path(rd),
        }
    }

def get_wrong_cases(run_dir: str = "", run_root: str = "", top_n: int = 20) -> Dict[str, Any]:
    """
    返回误判样本 TopN。
    如果有 GT，则来自 gt_metrics.wrong_cases。
    """
    rd = _resolve_run_dir(run_dir, run_root)
    bundle = _load_bundle(rd)
    gt_metrics = bundle.get("gt_metrics", {})
    wrong_cases = gt_metrics.get("wrong_cases", []) or []

    return {
        "run_dir": rd,
        "count": min(top_n, len(wrong_cases)),
        "wrong_cases": wrong_cases[:top_n]
    }

def get_fp_cases(run_dir: str = "", run_root: str = "", top_n: int = 20) -> Dict[str, Any]:
    """
    假阳性：GT=OK, Pred=NG
    """
    rd = _resolve_run_dir(run_dir, run_root)
    bundle = _load_bundle(rd)
    gt_metrics = bundle.get("gt_metrics", {})
    fp_cases = gt_metrics.get("fp_cases", []) or []

    return {
        "run_dir": rd,
        "count": min(top_n, len(fp_cases)),
        "fp_cases": fp_cases[:top_n]
    }

def get_fn_cases(run_dir: str = "", run_root: str = "", top_n: int = 20) -> Dict[str, Any]:
    """
    假阴性：GT=NG, Pred=OK
    """
    rd = _resolve_run_dir(run_dir, run_root)
    bundle = _load_bundle(rd)
    gt_metrics = bundle.get("gt_metrics", {})
    fn_cases = gt_metrics.get("fn_cases", []) or []

    return {
        "run_dir": rd,
        "count": min(top_n, len(fn_cases)),
        "fn_cases": fn_cases[:top_n]
    }

def get_roi_stats(run_dir: str = "", run_root: str = "", roi_name: Optional[str] = None) -> Dict[str, Any]:
    """
    返回 ROI 统计。
    roi_name=None 时返回全部四个耳朵的统计。
    """
    rd = _resolve_run_dir(run_dir, run_root)
    bundle = _load_bundle(rd)
    roi_stats = bundle.get("roi_stats", []) or []

    if roi_name:
        roi_stats = [x for x in roi_stats if x.get("roi_name") == roi_name]

    return {
        "run_dir": rd,
        "roi_stats": roi_stats
    }

def get_charts(run_dir: str = "", run_root: str = "") -> Dict[str, Any]:
    """
    返回图表路径。
    """
    rd = _resolve_run_dir(run_dir, run_root)
    bundle = _load_bundle(rd)
    charts = bundle.get("charts", {}) or {}

    # 只保留实际存在的路径
    valid_charts = {}
    for k, v in charts.items():
        if v and os.path.exists(v):
            valid_charts[k] = v

    return {
        "run_dir": rd,
        "charts": valid_charts
    }

def get_recommendations(run_dir: str = "", run_root: str = "") -> Dict[str, Any]:
    """
    返回建议列表。
    """
    rd = _resolve_run_dir(run_dir, run_root)
    bundle = _load_bundle(rd)

    return {
        "run_dir": rd,
        "recommendations": bundle.get("recommendations", []) or []
    }

def get_report_files(run_dir: str = "", run_root: str = "") -> Dict[str, Any]:
    """
    返回报告文件路径，供 Agent 或前端直接打开。
    """
    rd = _resolve_run_dir(run_dir, run_root)
    return {
        "run_dir": rd,
        "analysis_report_json": _report_json_path(rd),
        "analysis_report_md": _report_md_path(rd),
        "agent_bundle_json": _bundle_path(rd),
    }

def list_available_runs(run_root: str) -> Dict[str, Any]:
    """
    列出 run_root 下所有可用运行目录。
    """
    root = _to_path(run_root)
    if not root.exists():
        raise FileNotFoundError(f"run_root 不存在: {run_root}")

    runs = []
    for p in sorted([x for x in root.iterdir() if x.is_dir()], key=lambda x: x.stat().st_mtime, reverse=True):
        runs.append({
            "run_dir": str(p),
            "agent_bundle": str(p / DEFAULT_ANALYTICS_NAME / DEFAULT_BUNDLE_NAME),
            "analysis_report_md": str(p / DEFAULT_ANALYTICS_NAME / DEFAULT_REPORT_MD_NAME),
            "analysis_report_json": str(p / DEFAULT_ANALYTICS_NAME / DEFAULT_REPORT_JSON_NAME),
            "exists": (p / DEFAULT_ANALYTICS_NAME / DEFAULT_BUNDLE_NAME).exists()
        })

    return {
        "run_root": str(root),
        "count": len(runs),
        "runs": runs
    }

# =========================
# 4. 本地调试入口
# =========================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Agent SDK 工具调试")
    parser.add_argument("--run_dir", type=str, default="", help="指定运行目录")
    parser.add_argument("--run_root", type=str, default=r"E:\defect_project\gui_runs", help="运行根目录")
    parser.add_argument("--show", type=str, default="summary", choices=["summary", "wrong", "roi", "charts", "reco", "files", "runs", "bundle"], help="展示哪种信息")
    parser.add_argument("--roi_name", type=str, default="", help="ROI 名称")
    parser.add_argument("--top_n", type=int, default=20, help="TopN")
    args = parser.parse_args()

    rd = _resolve_run_dir(args.run_dir, args.run_root)

    if args.show == "summary":
        print(json.dumps(get_run_summary(run_dir=rd), ensure_ascii=False, indent=2))
    elif args.show == "wrong":
        print(json.dumps(get_wrong_cases(run_dir=rd, top_n=args.top_n), ensure_ascii=False, indent=2))
    elif args.show == "roi":
        print(json.dumps(get_roi_stats(run_dir=rd, roi_name=args.roi_name or None), ensure_ascii=False, indent=2))
    elif args.show == "charts":
        print(json.dumps(get_charts(run_dir=rd), ensure_ascii=False, indent=2))
    elif args.show == "reco":
        print(json.dumps(get_recommendations(run_dir=rd), ensure_ascii=False, indent=2))
    elif args.show == "files":
        print(json.dumps(get_report_files(run_dir=rd), ensure_ascii=False, indent=2))
    elif args.show == "runs":
        print(json.dumps(list_available_runs(args.run_root), ensure_ascii=False, indent=2))
    elif args.show == "bundle":
        print(json.dumps(get_agent_bundle(run_dir=rd), ensure_ascii=False, indent=2))