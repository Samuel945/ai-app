from typing import Any, Dict, List

def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}

def _as_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return value
    if value is None:
        return []
    return [value]

def _safe_int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default

def _safe_float(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default

def _fmt_float(v, nd=4):
    try:
        return f"{float(v):.{nd}f}"
    except Exception:
        return f"{0.0:.{nd}f}"

def _extract_report_section(report: Dict[str, Any]) -> Dict[str, Any]:
    """
    report 是 analysis_report.json 的整体内容。
    兼容多种字段命名。
    """
    if not isinstance(report, dict):
        return {}

    # 有的报告可能把汇总放在 summary 字段里
    if isinstance(report.get("summary"), dict):
        return report["summary"]

    # 有的报告直接就是 result_distribution / OK NG 计数
    if "result_distribution" in report and isinstance(report["result_distribution"], dict):
        return report["result_distribution"]

    # 兜底：直接返回 report 本体
    return report

def _extract_distribution(summary: Dict[str, Any]) -> Dict[str, int]:
    if not isinstance(summary, dict):
        return {}

    if isinstance(summary.get("result_distribution"), dict):
        d = summary["result_distribution"]
        return {str(k): _safe_int(v) for k, v in d.items()}

    keys = ["OK", "NG", "FAIL", "MISS"]
    if any(k in summary for k in keys):
        return {k: _safe_int(summary.get(k, 0)) for k in keys if k in summary}

    for key in ["ok_count", "ng_count", "fail_count", "miss_count"]:
        if key in summary:
            return {
                "OK": _safe_int(summary.get("ok_count", 0)),
                "NG": _safe_int(summary.get("ng_count", 0)),
                "FAIL": _safe_int(summary.get("fail_count", 0)),
                "MISS": _safe_int(summary.get("miss_count", 0)),
            }

    return {}

def _top_roi_items(roi_stats: Any, top_n: int = 4) -> List[Dict[str, Any]]:
    if not isinstance(roi_stats, list):
        return []

    items = []
    for x in roi_stats:
        if not isinstance(x, dict):
            continue
        items.append({
            "roi_name": x.get("roi_name", ""),
            "ng_count": _safe_int(x.get("ng_count", 0)),
            "ng_rate": _safe_float(x.get("ng_rate", 0.0)),
            "avg_conf": _safe_float(x.get("avg_conf", 0.0)),
        })

    items.sort(key=lambda r: (r["ng_rate"], r["ng_count"]), reverse=True)
    return items[:top_n]

def _normalize_recommendations(recommendations: Any) -> List[str]:
    if isinstance(recommendations, list):
        return [str(x) for x in recommendations if str(x).strip()]
    if isinstance(recommendations, dict):
        return [f"{k}: {v}" for k, v in recommendations.items()]
    if isinstance(recommendations, str) and recommendations.strip():
        return [recommendations.strip()]
    return []

def _normalize_reason_top(reason_top: Any, top_n: int = 5) -> List[str]:
    if isinstance(reason_top, list):
        out = []
        for x in reason_top[:top_n]:
            if isinstance(x, dict):
                name = x.get("name") or x.get("reason") or x.get("key") or "unknown"
                cnt = x.get("count", x.get("n", ""))
                if cnt != "":
                    out.append(f"{name}（{cnt}）")
                else:
                    out.append(str(name))
            else:
                out.append(str(x))
        return out
    if isinstance(reason_top, dict):
        items = sorted(reason_top.items(), key=lambda kv: _safe_int(kv[1]), reverse=True)[:top_n]
        return [f"{k}（{v}）" for k, v in items]
    return []

def _build_overview_text(run_id: str, current: Dict[str, Any], report: Dict[str, Any]) -> str:
    report_summary = _extract_report_section(report)
    dist = _extract_distribution(report_summary)

    total = _safe_int(report_summary.get("total", 0))
    if not total and dist:
        total = sum(dist.values())

    ok_count = _safe_int(report_summary.get("ok_count", dist.get("OK", 0)))
    ng_count = _safe_int(report_summary.get("ng_count", dist.get("NG", 0)))
    fail_count = _safe_int(report_summary.get("fail_count", dist.get("FAIL", 0)))

    lines = []
    lines.append(f"本次 run：{run_id}")
    lines.append("")
    lines.append("【整体结果】")
    lines.append(f"- 总数：{total}")
    lines.append(f"- OK：{ok_count}")
    lines.append(f"- NG：{ng_count}")
    lines.append(f"- FAIL：{fail_count}")

    if dist:
        lines.append(f"- 结果分布：{dist}")

    source_mode_distribution = report_summary.get("source_mode_distribution", {})
    if source_mode_distribution:
        lines.append(f"- 来源模式分布：{source_mode_distribution}")

    abnormal_ear_distribution = report_summary.get("abnormal_ear_distribution", {})
    if abnormal_ear_distribution:
        lines.append(f"- 异常耳朵分布：{abnormal_ear_distribution}")

    avg_conf = report_summary.get("avg_conf_by_result", {})
    if avg_conf:
        lines.append(f"- 平均置信度：{avg_conf}")

    lines.append("")
    lines.append("【当前 run 信息】")
    if current:
        for k in ["run_id", "created_at", "input_path", "mode", "image_count", "vision_model"]:
            if k in current:
                lines.append(f"- {k}: {current.get(k)}")

    return "\n".join(lines)

def _build_metrics_text(report: Dict[str, Any]) -> str:
    report_summary = _extract_report_section(report)
    gt_metrics = _as_dict(report.get("gt_metrics"))

    if not gt_metrics:
        gt_metrics = _as_dict(report_summary.get("gt_metrics"))

    if not gt_metrics:
        return "【GT 评估】\n- 当前没有可用的 GT 指标。"

    lines = []
    lines.append("【GT 评估】")
    lines.append(f"- 标注样本数：{gt_metrics.get('total', 0)}")
    lines.append(f"- 正确数：{gt_metrics.get('correct', 0)}")
    if "accuracy" in gt_metrics:
        lines.append(f"- 准确率：{_fmt_float(gt_metrics.get('accuracy', 0.0), 4)}")

    if "ok_metrics" in gt_metrics:
        lines.append(f"- OK 指标：{gt_metrics.get('ok_metrics', {})}")
    if "ng_metrics" in gt_metrics:
        lines.append(f"- NG 指标：{gt_metrics.get('ng_metrics', {})}")

    return "\n".join(lines)

def _build_roi_text(report: Dict[str, Any]) -> str:
    report_summary = _extract_report_section(report)
    roi_stats = report.get("roi_stats")
    if roi_stats is None:
        roi_stats = report_summary.get("roi_stats", [])

    top_rois = _top_roi_items(roi_stats, top_n=8)
    if not top_rois:
        return "【ROI 统计】\n- 当前没有 ROI 统计数据。"

    lines = []
    lines.append("【ROI 统计】")
    for r in top_rois:
        lines.append(
            f"- {r['roi_name']}: "
            f"ng_count={r['ng_count']}, "
            f"ng_rate={_fmt_float(r['ng_rate'], 4)}, "
            f"avg_conf={_fmt_float(r['avg_conf'], 4)}"
        )
    return "\n".join(lines)

def _build_reason_text(report: Dict[str, Any]) -> str:
    report_summary = _extract_report_section(report)
    reason_top = report.get("reason_top")
    if reason_top is None:
        reason_top = report_summary.get("reason_top", [])

    reasons = _normalize_reason_top(reason_top, top_n=8)
    if not reasons:
        return "【异常原因 Top】\n- 当前没有 reason_top 数据。"

    lines = ["【异常原因 Top】"]
    for x in reasons:
        lines.append(f"- {x}")
    return "\n".join(lines)

def _build_recommendation_text(report: Dict[str, Any]) -> str:
    report_summary = _extract_report_section(report)
    recommendations = report.get("recommendations")
    if recommendations is None:
        recommendations = report_summary.get("recommendations", [])

    recs = _normalize_recommendations(recommendations)
    if not recs:
        return "【建议】\n- 当前没有推荐建议数据。"

    lines = ["【建议】"]
    for r in recs:
        lines.append(f"- {r}")
    return "\n".join(lines)

def _build_chart_text(charts: Any) -> str:
    if not isinstance(charts, list) or not charts:
        return "【图表】\n- 当前没有可用图表。"

    lines = ["【图表】"]
    for c in charts:
        if isinstance(c, dict):
            name = c.get("name", "")
            rel_path = c.get("rel_path", "")
            lines.append(f"- {name}: {rel_path}")
        else:
            lines.append(f"- {c}")
    return "\n".join(lines)

def _answer_question(question: str, overview: str, metrics: str, roi_text: str, reason_text: str, rec_text: str) -> str:
    q = (question or "").strip()
    if not q:
        return (
            "你还没有输入问题。"
            "\n\n你可以直接问："
            "\n- 这批结果为什么 NG 多？"
            "\n- 哪个 ROI 问题最严重？"
            "\n- 给我一个改进建议"
            "\n- 帮我总结本次 run"
        )

    q_low = q.lower()

    if any(k in q for k in ["总结", "概述", "整体", "汇总", "总览"]):
        return f"{overview}\n\n{metrics}\n\n{roi_text}\n\n{reason_text}\n\n{rec_text}"

    if any(k in q for k in ["建议", "优化", "改进", "怎么改", "如何改"]):
        return (
            "根据当前结果，我建议你优先从以下几个方向处理：\n"
            "1. 先看 NG 最高的 ROI，优先检查这些位置的样本质量和标注一致性；\n"
            "2. 检查光照、反光、曝光、焦距、对位偏差；\n"
            "3. 如果某个缺陷类型在原因 Top 中反复出现，优先补充该类训练样本；\n"
            "4. 对高误判 ROI 做专项采样和再训练。\n\n"
            f"{rec_text}"
        )

    if any(k in q for k in ["为什么", "原因", "异常", "ng多", "ng 多", "问题"]):
        return (
            "从当前数据看，NG 主要与以下因素相关：\n"
            f"{roi_text}\n\n"
            f"{reason_text}\n\n"
            "通常这类问题会集中出现在：\n"
            "- 某些 ROI 位置异常率偏高；\n"
            "- 特定原因在 Top 中反复出现；\n"
            "- 置信度虽然很高，但类别偏离 OK。\n"
        )

    if any(k in q for k in ["roi", "哪个", "哪一个", "最差", "最高"]):
        return (
            "当前 ROI 表现可重点关注高 ng_rate 的项：\n"
            f"{roi_text}\n\n"
            "如果你要进一步定位，我建议优先查看这些 ROI 对应的原图和误判样本。"
        )

    # 默认回复
    return (
        f"我已经读取了本次 run 的结构化结果。\n\n{overview}\n\n{metrics}\n\n{roi_text}\n\n{reason_text}\n\n{rec_text}\n\n"
        "如果你想进一步分析，可以直接问：\n"
        "- 为什么这批 NG 多？\n"
        "- 哪个 ROI 最容易出问题？\n"
        "- 给我一条优化建议。"
    )

def build_agent_response(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    输入：bridge /ask 收集到的数据
    输出：给 GUI 直接显示的中文分析
    """
    run_id = str(payload.get("run_id", ""))
    question = str(payload.get("question", ""))

    current = _as_dict(payload.get("current"))
    report = _as_dict(payload.get("summary"))
    bundle = _as_dict(payload.get("bundle"))
    charts = payload.get("charts", [])
    report_md_content = str(payload.get("report_md_content", "") or "")

    overview = _build_overview_text(run_id, current, report)
    metrics = _build_metrics_text(report)
    roi_text = _build_roi_text(report)
    reason_text = _build_reason_text(report)
    rec_text = _build_recommendation_text(report)
    chart_text = _build_chart_text(charts)

    answer_text = _answer_question(question, overview, metrics, roi_text, reason_text, rec_text)

    # 给 GUI 的完整文本
    summary_text = "\n\n".join([overview, metrics, roi_text, reason_text, rec_text, chart_text]).strip()

    return {
        "title": f"Run {run_id} 分析结果" if run_id else "分析结果",
        "run_id": run_id,
        "question": question,
        "summary_text": summary_text,
        "answer_text": answer_text,
        "overview_text": overview,
        "metrics_text": metrics,
        "roi_text": roi_text,
        "reason_text": reason_text,
        "recommendation_text": rec_text,
        "chart_text": chart_text,
        "report_md_excerpt": report_md_content[:3000],
        "bundle_keys": list(bundle.keys()) if isinstance(bundle, dict) else [],
    }