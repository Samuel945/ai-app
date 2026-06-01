from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import time
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

# =========================
# 1. 工具函数
# =========================
def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p

def safe_float(v, default=0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default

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

def normalize_text(text: str) -> str:
    text = str(text or "").lower()
    for ch in " \t\r\n，。！？!?、,.;；:：-()[]{}“”\"'`~<>《》【】/\\|":
        text = text.replace(ch, "")
    return text.strip()

def similarity_ratio(a: str, b: str) -> float:
    a_n = normalize_text(a)
    b_n = normalize_text(b)
    if not a_n or not b_n:
        return 0.0
    return float(SequenceMatcher(None, a_n, b_n).ratio())

def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    items = []
    if not path.exists():
        return items
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except Exception:
                continue
    return items

def write_json(path: Path, obj: Any):
    ensure_dir(path.parent)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

def write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: List[str]):
    ensure_dir(path.parent)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)

# =========================
# 2. 知识库/Chunk 指标
# =========================
def collect_corpus_stats(chunks_cache: Path) -> Dict[str, Any]:
    records = load_jsonl(chunks_cache)
    if not records:
        return {
            "chunks_cache": str(chunks_cache),
            "total_chunks": 0,
            "unique_files": 0,
            "file_type_distribution": {},
            "avg_chunk_len": 0.0,
            "min_chunk_len": 0,
            "max_chunk_len": 0,
            "sample_chunks": [],
        }

    file_counter = Counter()
    file_type_counter = Counter()
    chunk_lens = []
    sample_chunks = []

    for r in records:
        meta = r.get("metadata", {}) or {}
        file_name = meta.get("file_name") or Path(meta.get("source_path", "")).name or "unknown"
        file_type = meta.get("file_type", "unknown")
        chunk_len = safe_float(meta.get("chunk_len", len(r.get("page_content", "") or "")), 0.0)

        file_counter[file_name] += 1
        file_type_counter[file_type] += 1
        chunk_lens.append(chunk_len)

        if len(sample_chunks) < 3:
            sample_chunks.append({
                "file_name": file_name,
                "file_type": file_type,
                "chunk_id": meta.get("chunk_id", ""),
                "chunk_len": int(chunk_len),
            })

    return {
        "chunks_cache": str(chunks_cache),
        "total_chunks": len(records),
        "unique_files": len(file_counter),
        "file_type_distribution": dict(file_type_counter),
        "avg_chunk_len": round(statistics.mean(chunk_lens), 2) if chunk_lens else 0.0,
        "min_chunk_len": int(min(chunk_lens)) if chunk_lens else 0,
        "max_chunk_len": int(max(chunk_lens)) if chunk_lens else 0,
        "sample_chunks": sample_chunks,
    }

# =========================
# 3. API 调用
# =========================
def get_health(base_url: str) -> Dict[str, Any]:
    resp = requests.get(base_url.rstrip("/") + "/health", timeout=30)
    resp.raise_for_status()
    return resp.json()

def ask_rag(base_url: str, question: str, top_k: int = 5, attachments: Optional[List[str]] = None) -> Dict[str, Any]:
    base = base_url.rstrip("/")
    if attachments:
        form = {
            "query": question,
            "top_k": str(top_k),
            "show_context": "true",
        }
        files = []
        handles = []
        try:
            for p in attachments:
                fp = Path(p)
                if not fp.exists():
                    raise FileNotFoundError(f"附件不存在: {p}")
                fh = open(fp, "rb")
                handles.append(fh)
                import mimetypes
                mime = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
                files.append(("files", (fp.name, fh, mime)))

            resp = requests.post(base + "/rag/ask_with_files", data=form, files=files, timeout=1200)
            resp.raise_for_status()
            return resp.json()
        finally:
            for fh in handles:
                try:
                    fh.close()
                except Exception:
                    pass
    else:
        resp = requests.post(
            base + "/rag/ask",
            json={"query": question, "top_k": top_k, "show_context": True},
            timeout=600,
        )
        resp.raise_for_status()
        return resp.json()

# =========================
# 4. 问答批量评测
# =========================
def load_questions(path: Path) -> List[Dict[str, Any]]:
    """
    JSONL 格式，建议每行：
    {
      "id": "q1",
      "question": "LLM是什么",
      "reference_answer": "....",
      "attachments": ["E:/.../a.pdf"],
      "top_k": 5
    }
    """
    if not path.exists():
        return []
    return load_jsonl(path)

def benchmark_questions(base_url: str, questions: List[Dict[str, Any]], top_k: int = 5) -> List[Dict[str, Any]]:
    rows = []

    for idx, q in enumerate(questions, 1):
        qid = q.get("id") or q.get("qid") or f"q{idx}"
        question = str(q.get("question", "")).strip()
        if not question:
            continue

        sample_top_k = int(q.get("top_k", top_k))
        attachments = q.get("attachments") or []
        reference_answer = str(q.get("reference_answer", "") or q.get("expected_answer", "") or "")

        t0 = time.perf_counter()
        try:
            resp = ask_rag(base_url, question, top_k=sample_top_k, attachments=attachments)
            cost_ms = round((time.perf_counter() - t0) * 1000, 2)

            retrieved = resp.get("retrieved", []) or []
            answer = resp.get("answer", "") or ""
            answer_mode = resp.get("answer_mode", "")
            vector_count = resp.get("vector_count", None)
            bm25_count = resp.get("bm25_count", None)

            top1 = retrieved[0] if retrieved else {}
            bm25_score = safe_float(top1.get("bm25_score", 0.0), 0.0)
            vector_score = safe_float(top1.get("vector_score", 0.0), 0.0)
            rerank_score = top1.get("rerank_score", None)
            final_score = safe_float(top1.get("final_score", 0.0), 0.0)

            ref_sim = similarity_ratio(answer, reference_answer) if reference_answer else None

            rows.append({
                "id": qid,
                "question": question,
                "ok": True,
                "answer_mode": answer_mode,
                "latency_ms": cost_ms,
                "answer_len": len(answer),
                "retrieved_count": len(retrieved),
                "vector_count": vector_count,
                "bm25_count": bm25_count,
                "top1_bm25": bm25_score,
                "top1_vector": vector_score,
                "top1_rerank": safe_float(rerank_score, 0.0) if rerank_score is not None else None,
                "top1_final": final_score,
                "top1_bm25_nonzero": int(bm25_score > 0),
                "top1_vector_nonzero": int(vector_score > 0),
                "ref_similarity": ref_sim,
                "error": "",
            })
        except Exception as e:
            cost_ms = round((time.perf_counter() - t0) * 1000, 2)
            rows.append({
                "id": qid,
                "question": question,
                "ok": False,
                "answer_mode": "",
                "latency_ms": cost_ms,
                "answer_len": 0,
                "retrieved_count": 0,
                "vector_count": None,
                "bm25_count": None,
                "top1_bm25": 0.0,
                "top1_vector": 0.0,
                "top1_rerank": None,
                "top1_final": 0.0,
                "top1_bm25_nonzero": 0,
                "top1_vector_nonzero": 0,
                "ref_similarity": None,
                "error": str(e),
            })

    return rows

# =========================
# 5. 汇总报告
# =========================
def summarize(health: Dict[str, Any], corpus: Dict[str, Any], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    ok_rows = [r for r in rows if r.get("ok")]

    latencies = [safe_float(r.get("latency_ms", 0.0)) for r in ok_rows]
    answer_lens = [safe_float(r.get("answer_len", 0.0)) for r in ok_rows]
    retrieved_counts = [safe_float(r.get("retrieved_count", 0.0)) for r in ok_rows]
    top1_bm25 = [safe_float(r.get("top1_bm25", 0.0)) for r in ok_rows]
    top1_vector = [safe_float(r.get("top1_vector", 0.0)) for r in ok_rows]
    top1_final = [safe_float(r.get("top1_final", 0.0)) for r in ok_rows]
    top1_rerank = [safe_float(r.get("top1_rerank", 0.0)) for r in ok_rows if r.get("top1_rerank") is not None]
    ref_sims = [safe_float(r.get("ref_similarity", 0.0)) for r in ok_rows if r.get("ref_similarity") is not None]

    total = len(rows)
    ok_count = len(ok_rows)

    summary = {
        "system_health": health,
        "corpus_stats": corpus,
        "benchmark": {
            "total_samples": total,
            "ok_samples": ok_count,
            "fail_samples": total - ok_count,
            "success_rate": round(ok_count / total, 4) if total else 0.0,
            "avg_latency_ms": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "p50_latency_ms": round(percentile(latencies, 50), 2) if latencies else 0.0,
            "p95_latency_ms": round(percentile(latencies, 95), 2) if latencies else 0.0,
            "avg_answer_len": round(statistics.mean(answer_lens), 2) if answer_lens else 0.0,
            "avg_retrieved_count": round(statistics.mean(retrieved_counts), 2) if retrieved_counts else 0.0,
            "avg_top1_bm25": round(statistics.mean(top1_bm25), 4) if top1_bm25 else 0.0,
            "avg_top1_vector": round(statistics.mean(top1_vector), 4) if top1_vector else 0.0,
            "avg_top1_final": round(statistics.mean(top1_final), 4) if top1_final else 0.0,
            "avg_top1_rerank": round(statistics.mean(top1_rerank), 4) if top1_rerank else None,
            "bm25_nonzero_rate": round(sum(r.get("top1_bm25_nonzero", 0) for r in ok_rows) / ok_count, 4) if ok_count else 0.0,
            "vector_nonzero_rate": round(sum(r.get("top1_vector_nonzero", 0) for r in ok_rows) / ok_count, 4) if ok_count else 0.0,
            "avg_ref_similarity": round(statistics.mean(ref_sims), 4) if ref_sims else None,
        }
    }

    return summary

def write_markdown_report(path: Path, summary: Dict[str, Any], rows: List[Dict[str, Any]]):
    bench = summary["benchmark"]
    health = summary["system_health"]
    corpus = summary["corpus_stats"]

    lines = []
    lines.append("# RAG 指标采集报告")
    lines.append("")
    lines.append("## 1. 系统健康")
    lines.append(f"- vector_count: {health.get('engine', {}).get('vector_count', '-')}")
    lines.append(f"- bm25_count: {health.get('engine', {}).get('bm25_count', '-')}")
    lines.append(f"- bm25_enabled: {health.get('engine', {}).get('bm25_enabled', '-')}")
    lines.append(f"- reranker_enabled: {health.get('engine', {}).get('reranker_enabled', '-')}")
    lines.append(f"- reranker_model: {health.get('engine', {}).get('reranker_model', '-')}")
    lines.append("")

    lines.append("## 2. 知识库统计")
    lines.append(f"- total_chunks: {corpus.get('total_chunks', 0)}")
    lines.append(f"- unique_files: {corpus.get('unique_files', 0)}")
    lines.append(f"- avg_chunk_len: {corpus.get('avg_chunk_len', 0)}")
    lines.append(f"- min_chunk_len: {corpus.get('min_chunk_len', 0)}")
    lines.append(f"- max_chunk_len: {corpus.get('max_chunk_len', 0)}")
    lines.append(f"- file_type_distribution: {corpus.get('file_type_distribution', {})}")
    lines.append("")

    lines.append("## 3. 问答性能")
    lines.append(f"- total_samples: {bench['total_samples']}")
    lines.append(f"- success_rate: {bench['success_rate']:.4f}")
    lines.append(f"- avg_latency_ms: {bench['avg_latency_ms']}")
    lines.append(f"- p50_latency_ms: {bench['p50_latency_ms']}")
    lines.append(f"- p95_latency_ms: {bench['p95_latency_ms']}")
    lines.append(f"- avg_answer_len: {bench['avg_answer_len']}")
    lines.append(f"- avg_retrieved_count: {bench['avg_retrieved_count']}")
    lines.append("")

    lines.append("## 4. 检索指标")
    lines.append(f"- avg_top1_bm25: {bench['avg_top1_bm25']}")
    lines.append(f"- avg_top1_vector: {bench['avg_top1_vector']}")
    lines.append(f"- avg_top1_rerank: {bench['avg_top1_rerank']}")
    lines.append(f"- avg_top1_final: {bench['avg_top1_final']}")
    lines.append(f"- bm25_nonzero_rate: {bench['bm25_nonzero_rate']}")
    lines.append(f"- vector_nonzero_rate: {bench['vector_nonzero_rate']}")
    lines.append(f"- avg_ref_similarity: {bench['avg_ref_similarity']}")
    lines.append("")

    lines.append("## 5. 单样本结果")
    lines.append("| id | latency_ms | retrieved | bm25 | vector | rerank | final | ok |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---|")
    for r in rows:
        lines.append(
            f"| {r.get('id','')} | {r.get('latency_ms',0)} | {r.get('retrieved_count',0)} | "
            f"{r.get('top1_bm25',0)} | {r.get('top1_vector',0)} | "
            f"{r.get('top1_rerank','-')} | {r.get('top1_final',0)} | {r.get('ok',False)} |"
        )

    ensure_dir(path.parent)
    path.write_text("\n".join(lines), encoding="utf-8")

# =========================
# 6. 主程序
# =========================
def main():
    parser = argparse.ArgumentParser(description="RAG 指标采集脚本")
    parser.add_argument("--base_url", type=str, default="http://127.0.0.1:8000", help="RAG API 地址")
    parser.add_argument("--chunks_cache", type=str, default=".kode/chroma_rag/chunks_cache.jsonl", help="chunk 缓存路径")
    parser.add_argument("--questions_jsonl", type=str, default="", help="问题集 JSONL，可选")
    parser.add_argument("--top_k", type=int, default=5, help="默认 top_k")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，0 表示全部")
    parser.add_argument("--out_dir", type=str, default="eval_reports/rag_metrics", help="输出目录")
    args = parser.parse_args()

    base_url = args.base_url
    out_dir = Path(args.out_dir)
    ensure_dir(out_dir)

    chunks_cache = Path(args.chunks_cache)
    questions_path = Path(args.questions_jsonl) if args.questions_jsonl.strip() else None

    # 1) 系统健康
    health = get_health(base_url)

    # 2) 知识库统计
    corpus = collect_corpus_stats(chunks_cache)

    # 3) 问答评测
    rows = []
    if questions_path and questions_path.exists():
        questions = load_questions(questions_path)
        if args.limit and args.limit > 0:
            questions = questions[:args.limit]
        rows = benchmark_questions(base_url, questions, top_k=args.top_k)

    # 4) 汇总
    summary = summarize(health, corpus, rows)

    # 5) 输出
    json_path = out_dir / "rag_metrics_summary.json"
    csv_path = out_dir / "rag_metrics_detail.csv"
    md_path = out_dir / "rag_metrics_report.md"

    write_json(json_path, summary)

    if rows:
        fieldnames = [
            "id", "question", "ok", "answer_mode", "latency_ms", "answer_len",
            "retrieved_count", "vector_count", "bm25_count", "top1_bm25",
            "top1_vector", "top1_rerank", "top1_final", "top1_bm25_nonzero",
            "top1_vector_nonzero", "ref_similarity", "error"
        ]
        write_csv(csv_path, rows, fieldnames)
        write_markdown_report(md_path, summary, rows)
    else:
        # 没有问题集时也输出一个简短报告
        write_markdown_report(md_path, summary, [])

    print("\n===== 指标采集完成 =====")
    print(f"JSON: {json_path}")
    print(f"CSV : {csv_path if rows else '(未生成，未提供 questions_jsonl)'}")
    print(f"MD  : {md_path}")
    print(f"总 chunk 数: {corpus.get('total_chunks', 0)}")
    print(f"文件数: {corpus.get('unique_files', 0)}")
    print(f"vector_count: {health.get('engine', {}).get('vector_count', '-')}")
    print(f"bm25_count: {health.get('engine', {}).get('bm25_count', '-')}")
    if rows:
        print(f"平均响应时间(ms): {summary['benchmark']['avg_latency_ms']}")
        print(f"P95 响应时间(ms): {summary['benchmark']['p95_latency_ms']}")
        print(f"BM25 非 0 命中率: {summary['benchmark']['bm25_nonzero_rate']}")
        print(f"Vector 非 0 命中率: {summary['benchmark']['vector_nonzero_rate']}")

if __name__ == "__main__":
    main()