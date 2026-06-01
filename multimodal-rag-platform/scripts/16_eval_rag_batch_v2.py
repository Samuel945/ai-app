# scripts/16_eval_rag_batch_v2.py
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

# =========================
# 工具函数
# =========================
def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p

def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows

def write_json(path: Path, obj: Any):
    ensure_dir(path.parent)
    with path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: List[str]):
    ensure_dir(path.parent)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    k = (len(values) - 1) * p / 100.0
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(values[int(k)])
    return float(values[f] * (c - k) + values[c] * (k - f))

def safe_float(v, default=0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default

def normalize_text(text: str) -> str:
    text = str(text or "").lower().strip()
    chars = []
    for ch in text:
        if ch.isalnum() or "\u4e00" <= ch <= "\u9fff":
            chars.append(ch)
    return "".join(chars)

def char_tokens(text: str) -> List[str]:
    return list(normalize_text(text))

def token_f1(pred: str, ref: str) -> float:
    p = char_tokens(pred)
    r = char_tokens(ref)
    if not p or not r:
        return 0.0
    p_set = p
    r_set = r
    common = 0
    used = {}
    for ch in p_set:
        used[ch] = used.get(ch, 0) + 1
    ref_count = {}
    for ch in r_set:
        ref_count[ch] = ref_count.get(ch, 0) + 1
    for ch, cnt in used.items():
        common += min(cnt, ref_count.get(ch, 0))
    precision = common / len(p_set) if p_set else 0.0
    recall = common / len(r_set) if r_set else 0.0
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)

def semantic_similarity(pred: str, ref: str) -> float:
    a = normalize_text(pred)
    b = normalize_text(ref)
    if not a or not b:
        return 0.0
    return float(SequenceMatcher(None, a, b).ratio())

def exact_match(pred: str, ref: str) -> int:
    return int(normalize_text(pred) == normalize_text(ref))

def keyword_coverage(pred: str, keywords: List[str]) -> float:
    if not keywords:
        return 0.0
    text = normalize_text(pred)
    hit = 0
    for kw in keywords:
        if normalize_text(kw) in text:
            hit += 1
    return hit / len(keywords)

def item_to_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    try:
        return json.dumps(item, ensure_ascii=False)
    except Exception:
        return str(item)

def is_relevant_item(item: Any, gold_sources: List[str]) -> bool:
    if not gold_sources:
        return False
    text = normalize_text(item_to_text(item))
    for src in gold_sources:
        if normalize_text(src) in text:
            return True
    return False

def extract_retrieved(resp: Dict[str, Any]) -> List[Any]:
    candidates = [
        resp.get("retrieved"),
        resp.get("documents"),
        resp.get("docs"),
        resp.get("contexts"),
        resp.get("context_docs"),
        resp.get("data", {}).get("retrieved") if isinstance(resp.get("data"), dict) else None,
        resp.get("data", {}).get("documents") if isinstance(resp.get("data"), dict) else None,
        resp.get("data", {}).get("docs") if isinstance(resp.get("data"), dict) else None,
        resp.get("data", {}).get("contexts") if isinstance(resp.get("data"), dict) else None,
    ]
    for c in candidates:
        if isinstance(c, list):
            return c
    return []

def extract_answer(resp: Dict[str, Any]) -> str:
    candidates = [
        resp.get("answer"),
        resp.get("final_answer"),
        resp.get("output"),
        resp.get("result"),
        resp.get("data", {}).get("answer") if isinstance(resp.get("data"), dict) else None,
        resp.get("data", {}).get("final_answer") if isinstance(resp.get("data"), dict) else None,
    ]
    for c in candidates:
        if isinstance(c, str) and c.strip():
            return c
    return ""

def call_rag(base_url: str, question: str, top_k: int, timeout: int = 600) -> Dict[str, Any]:
    url = base_url.rstrip("/") + "/rag/ask"

    payloads = [
        {"query": question, "top_k": top_k, "show_context": True},
        {"question": question, "top_k": top_k, "show_context": True},
    ]

    last_err = None
    for payload in payloads:
        try:
            resp = requests.post(url, json=payload, timeout=timeout)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            last_err = e

    raise last_err  # type: ignore

# =========================
# 单样本结果
# =========================
@dataclass
class SampleResult:
    id: str
    question: str
    ok: bool
    latency_ms: float
    answer: str
    retrieved_count: int
    hit_at_1: int
    hit_at_3: int
    hit_at_5: int
    mrr_at_5: float
    exact_match: int
    token_f1: float
    similarity: float
    keyword_coverage: float
    error: str
    top_k: int
    gold_sources: List[str]
    reference_answer: str
    expected_keywords: List[str]

def eval_one(sample: Dict[str, Any], base_url: str) -> SampleResult:
    qid = str(sample.get("id", "")).strip() or "unknown"
    question = str(sample.get("question", "")).strip()
    reference_answer = str(sample.get("reference_answer", "")).strip()
    expected_keywords = sample.get("expected_keywords") or []
    if not isinstance(expected_keywords, list):
        expected_keywords = [str(expected_keywords)]

    gold_sources = sample.get("gold_sources") or sample.get("gold_source") or []
    if isinstance(gold_sources, str):
        gold_sources = [gold_sources]
    if not isinstance(gold_sources, list):
        gold_sources = []

    top_k = int(sample.get("top_k", 5))

    t0 = time.perf_counter()
    try:
        resp = call_rag(base_url, question, top_k=top_k)
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)

        answer = extract_answer(resp)
        retrieved = extract_retrieved(resp)
        retrieved_count = len(retrieved)

        rank = None
        for idx, item in enumerate(retrieved[:top_k], start=1):
            if is_relevant_item(item, gold_sources):
                rank = idx
                break

        hit_at_1 = int(rank == 1)
        hit_at_3 = int(rank is not None and rank <= 3)
        hit_at_5 = int(rank is not None and rank <= 5)
        mrr_at_5 = (1.0 / rank) if rank and rank <= 5 else 0.0

        em = exact_match(answer, reference_answer)
        tf1 = token_f1(answer, reference_answer)
        sim = semantic_similarity(answer, reference_answer)
        kw_cov = keyword_coverage(answer, expected_keywords)

        return SampleResult(
            id=qid,
            question=question,
            ok=True,
            latency_ms=latency_ms,
            answer=answer,
            retrieved_count=retrieved_count,
            hit_at_1=hit_at_1,
            hit_at_3=hit_at_3,
            hit_at_5=hit_at_5,
            mrr_at_5=round(mrr_at_5, 4),
            exact_match=em,
            token_f1=round(tf1, 4),
            similarity=round(sim, 4),
            keyword_coverage=round(kw_cov, 4),
            error="",
            top_k=top_k,
            gold_sources=gold_sources,
            reference_answer=reference_answer,
            expected_keywords=expected_keywords,
        )
    except Exception as e:
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return SampleResult(
            id=qid,
            question=question,
            ok=False,
            latency_ms=latency_ms,
            answer="",
            retrieved_count=0,
            hit_at_1=0,
            hit_at_3=0,
            hit_at_5=0,
            mrr_at_5=0.0,
            exact_match=0,
            token_f1=0.0,
            similarity=0.0,
            keyword_coverage=0.0,
            error=str(e),
            top_k=top_k,
            gold_sources=gold_sources,
            reference_answer=reference_answer,
            expected_keywords=expected_keywords,
        )

# =========================
# 汇总与报告
# =========================
def summarize(rows: List[SampleResult]) -> Dict[str, Any]:
    ok_rows = [r for r in rows if r.ok]

    latencies = [r.latency_ms for r in ok_rows]
    answers = [r.answer for r in ok_rows]
    retrieved_counts = [r.retrieved_count for r in ok_rows]

    summary = {
        "total_samples": len(rows),
        "ok_samples": len(ok_rows),
        "fail_samples": len(rows) - len(ok_rows),
        "success_rate": round(len(ok_rows) / len(rows), 4) if rows else 0.0,
        "avg_latency_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
        "p50_latency_ms": round(percentile(latencies, 50), 2) if latencies else 0.0,
        "p95_latency_ms": round(percentile(latencies, 95), 2) if latencies else 0.0,
        "avg_retrieved_count": round(statistics.mean(retrieved_counts), 2) if retrieved_counts else 0.0,
        "hit_at_1": round(sum(r.hit_at_1 for r in ok_rows) / len(ok_rows), 4) if ok_rows else 0.0,
        "hit_at_3": round(sum(r.hit_at_3 for r in ok_rows) / len(ok_rows), 4) if ok_rows else 0.0,
        "hit_at_5": round(sum(r.hit_at_5 for r in ok_rows) / len(ok_rows), 4) if ok_rows else 0.0,
        "mrr_at_5": round(sum(r.mrr_at_5 for r in ok_rows) / len(ok_rows), 4) if ok_rows else 0.0,
        "exact_match": round(sum(r.exact_match for r in ok_rows) / len(ok_rows), 4) if ok_rows else 0.0,
        "avg_token_f1": round(statistics.mean([r.token_f1 for r in ok_rows]), 4) if ok_rows else 0.0,
        "avg_similarity": round(statistics.mean([r.similarity for r in ok_rows]), 4) if ok_rows else 0.0,
        "avg_keyword_coverage": round(statistics.mean([r.keyword_coverage for r in ok_rows]), 4) if ok_rows else 0.0,
    }
    return summary

def write_markdown_report(path: Path, summary: Dict[str, Any], rows: List[SampleResult]):
    lines = []
    lines.append("# RAG 批量评测报告（升级版）")
    lines.append("")
    lines.append("## 总览")
    lines.append(f"- 总样本数：{summary['total_samples']}")
    lines.append(f"- 成功回答数：{summary['ok_samples']}")
    lines.append(f"- 失败样本数：{summary['fail_samples']}")
    lines.append(f"- 成功率：{summary['success_rate']:.4f}")
    lines.append(f"- 平均响应时间：{summary['avg_latency_ms']:.2f} ms")
    lines.append(f"- P50 响应时间：{summary['p50_latency_ms']:.2f} ms")
    lines.append(f"- P95 响应时间：{summary['p95_latency_ms']:.2f} ms")
    lines.append(f"- 平均召回条数：{summary['avg_retrieved_count']:.2f}")
    lines.append(f"- Hit@1：{summary['hit_at_1']:.4f}")
    lines.append(f"- Hit@3：{summary['hit_at_3']:.4f}")
    lines.append(f"- Hit@5：{summary['hit_at_5']:.4f}")
    lines.append(f"- MRR@5：{summary['mrr_at_5']:.4f}")
    lines.append(f"- Exact Match：{summary['exact_match']:.4f}")
    lines.append(f"- 平均Token F1：{summary['avg_token_f1']:.4f}")
    lines.append(f"- 平均相似度：{summary['avg_similarity']:.4f}")
    lines.append(f"- 平均关键词覆盖率：{summary['avg_keyword_coverage']:.4f}")
    lines.append("")
    lines.append("## 明细")
    lines.append("| id | ok | latency_ms | retrieved | hit@5 | mrr@5 | em | token_f1 | sim | kw_cov | error |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in rows:
        lines.append(
            f"| {r.id} | {str(r.ok)} | {r.latency_ms:.2f} | {r.retrieved_count} | {r.hit_at_5} | {r.mrr_at_5:.4f} | {r.exact_match} | {r.token_f1:.4f} | {r.similarity:.4f} | {r.keyword_coverage:.4f} | {r.error} |"
        )

    ensure_dir(path.parent)
    path.write_text("\n".join(lines), encoding="utf-8")

def main():
    parser = argparse.ArgumentParser(description="RAG 批量评测脚本（升级版）")
    parser.add_argument("--input_jsonl", type=str, required=True, help="问题集 JSONL")
    parser.add_argument("--base_url", type=str, default="http://127.0.0.1:8000", help="RAG API 地址")
    parser.add_argument("--out_dir", type=str, default="eval_reports/rag_eval_v2", help="输出目录")
    parser.add_argument("--top_k", type=int, default=5, help="默认 top_k")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，0 表示全部")
    args = parser.parse_args()

    input_path = Path(args.input_jsonl)
    if not input_path.exists():
        raise FileNotFoundError(f"问题集不存在：{input_path}")

    out_dir = Path(args.out_dir)
    ensure_dir(out_dir)

    samples = load_jsonl(input_path)
    if args.limit and args.limit > 0:
        samples = samples[: args.limit]

    results: List[SampleResult] = []
    for i, sample in enumerate(samples, 1):
        qid = sample.get("id", f"q{i}")
        print(f"[{i}/{len(samples)}] {qid}")
        results.append(eval_one(sample, args.base_url))

    summary = summarize(results)

    detail_rows = []
    for r in results:
        detail_rows.append({
            "id": r.id,
            "question": r.question,
            "ok": r.ok,
            "latency_ms": r.latency_ms,
            "retrieved_count": r.retrieved_count,
            "hit_at_1": r.hit_at_1,
            "hit_at_3": r.hit_at_3,
            "hit_at_5": r.hit_at_5,
            "mrr_at_5": r.mrr_at_5,
            "exact_match": r.exact_match,
            "token_f1": r.token_f1,
            "similarity": r.similarity,
            "keyword_coverage": r.keyword_coverage,
            "top_k": r.top_k,
            "gold_sources": json.dumps(r.gold_sources, ensure_ascii=False),
            "reference_answer": r.reference_answer,
            "expected_keywords": json.dumps(r.expected_keywords, ensure_ascii=False),
            "error": r.error,
            "answer": r.answer,
        })

    json_path = out_dir / "rag_eval_v2_summary.json"
    csv_path = out_dir / "rag_eval_v2_detail.csv"
    md_path = out_dir / "rag_eval_v2_report.md"

    write_json(json_path, {"summary": summary, "results": detail_rows})
    write_csv(
        csv_path,
        detail_rows,
        [
            "id", "question", "ok", "latency_ms", "retrieved_count",
            "hit_at_1", "hit_at_3", "hit_at_5", "mrr_at_5",
            "exact_match", "token_f1", "similarity", "keyword_coverage",
            "top_k", "gold_sources", "reference_answer", "expected_keywords",
            "error", "answer"
        ],
    )
    write_markdown_report(md_path, summary, results)

    print("\n===== 评测完成 =====")
    print(f"JSON: {json_path}")
    print(f"CSV : {csv_path}")
    print(f"MD  : {md_path}")
    print(f"总样本数: {summary['total_samples']}")
    print(f"成功率: {summary['success_rate']:.4f}")
    print(f"Hit@5: {summary['hit_at_5']:.4f}")
    print(f"MRR@5: {summary['mrr_at_5']:.4f}")
    print(f"Exact Match: {summary['exact_match']:.4f}")
    print(f"Avg Token F1: {summary['avg_token_f1']:.4f}")
    print(f"Avg Similarity: {summary['avg_similarity']:.4f}")
    print(f"Avg Latency(ms): {summary['avg_latency_ms']:.2f}")
    print(f"P95 Latency(ms): {summary['p95_latency_ms']:.2f}")

if __name__ == "__main__":
    main()