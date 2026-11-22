#!/usr/bin/env python3
import argparse
import importlib.util
import io
import json
import os
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent

def load_module_from_path(module_name: str, file_path: Path):
    if not file_path.exists():
        raise FileNotFoundError(f"模块文件不存在: {file_path}")

    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载模块: {file_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def find_latest_valid_run_dir(bridge_mod, run_root: str):
    """
    优先用 bridge 自带逻辑；
    失败时再做一次兜底扫描。
    """
    if hasattr(bridge_mod, "find_latest_run_dir"):
        try:
            return bridge_mod.find_latest_run_dir(run_root)
        except Exception:
            pass

    root = Path(run_root)
    if not root.exists():
        raise FileNotFoundError(f"run_root 不存在: {run_root}")

    # root 自己就是 run_dir 的情况
    candidates = [
        root / "agent" / "agent_result.json",
        root / "analytics" / "agent" / "agent_result.json",
        root / "agent_result.json",
    ]
    if any(p.exists() for p in candidates):
        return str(root)

    # 找最新子目录
    dirs = [p for p in root.iterdir() if p.is_dir()]
    if not dirs:
        raise RuntimeError(f"run_root 下没有运行目录: {run_root}")

    dirs = sorted(dirs, key=lambda p: p.stat().st_mtime, reverse=True)
    for cand in dirs:
        cands = [
            cand / "agent" / "agent_result.json",
            cand / "analytics" / "agent" / "agent_result.json",
            cand / "agent_result.json",
        ]
        if any(p.exists() for p in cands):
            return str(cand)

    raise FileNotFoundError(f"run_root 下找不到可分析的运行目录: {run_root}")

def main():
    parser = argparse.ArgumentParser(description="视觉系统 Agent 桥接入口")
    parser.add_argument("--question", "--prompt", dest="question", default="", help="给 Agent 的问题/任务")
    parser.add_argument("--run_dir", "--run-dir", dest="run_dir", default="", help="指定一次运行目录")
    parser.add_argument("--run_root", "--run-root", dest="run_root", default="", help="运行根目录")
    parser.add_argument("--result_json", "--result-json", dest="result_json", default="", help="可选：结果 JSON 文件输出路径")
    parser.add_argument("--project_root", "--project-root", dest="project_root", default="", help="项目根目录")
    args = parser.parse_args()

    bridge_path = SCRIPT_DIR / "12_analysis_agent_bridge.py"
    tools_path = SCRIPT_DIR / "13_agent_sdk_tools.py"

    bridge_mod = load_module_from_path("analysis_bridge", bridge_path)
    tools_mod = load_module_from_path("agent_sdk_tools", tools_path)

    project_root = args.project_root.strip() or str(SCRIPT_DIR)
    run_root = args.run_root.strip() or os.getenv("DEFECT_RUN_ROOT", str(SCRIPT_DIR / "gui_runs"))
    run_dir = args.run_dir.strip()

    if not run_dir:
        run_dir = find_latest_valid_run_dir(bridge_mod, run_root)

    # 防止 bridge 的打印污染 stdout：把过程日志收集起来
    logs_buf = io.StringIO()
    with redirect_stdout(logs_buf):
        analysis_result = bridge_mod.analyze_run(run_dir)

    # 读取完整结构化信息，给 agent 直接消费
    summary = tools_mod.get_run_summary(run_dir=run_dir)
    wrong_cases = tools_mod.get_wrong_cases(run_dir=run_dir, top_n=20)
    roi_stats = tools_mod.get_roi_stats(run_dir=run_dir)
    charts = tools_mod.get_charts(run_dir=run_dir)
    recommendations = tools_mod.get_recommendations(run_dir=run_dir)
    report_files = tools_mod.get_report_files(run_dir=run_dir)
    bundle = tools_mod.get_agent_bundle(run_dir=run_dir)

    output = {
        "ok": True,
        "started_at": datetime.utcnow().isoformat() + "Z",
        "question": args.question,
        "project_root": project_root,
        "run_root": run_root,
        "run_dir": run_dir,
        "analysis_result": analysis_result,
        "summary": summary,
        "wrong_cases": wrong_cases,
        "roi_stats": roi_stats,
        "charts": charts,
        "recommendations": recommendations,
        "report_files": report_files,
        "bundle": bundle,
        "analysis_logs": logs_buf.getvalue(),
    }

    # 可选：也写一份结果文件，方便你人工查看
    if args.result_json.strip():
        result_path = Path(args.result_json)
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    # 注意：stdout 只输出 JSON，便于 agent 解析
    print(json.dumps(output, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()