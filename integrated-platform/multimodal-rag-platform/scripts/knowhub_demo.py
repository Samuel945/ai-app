# -*- coding: utf-8 -*-
"""
知枢 KnowHub 离线演示与批量评测脚本（进程内直接调用引擎，不依赖 HTTP 服务）。

功能：
1. 逐条运行 data/knowhub/qa/seed_qa.jsonl 中的样例问题
2. 统计 Hit@1/3/5、MRR@5、关键词覆盖率、回答模式与图谱命中
3. 输出报告到 eval_reports/knowhub_demo/（summary.json / detail.csv / report.md）

用法：
    python scripts/knowhub_demo.py                # 跑全部样例
    python scripts/knowhub_demo.py --limit 3      # 只跑前 3 条并打印问答
    python scripts/knowhub_demo.py --query "BM25 是什么"
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv

load_dotenv(ROOT_DIR / ".env", override=False)

from app.services.rag.langchain_rag import LangChainRAGEngine

QA_PATH = ROOT_DIR / "data" / "knowhub" / "qa" / "seed_qa.jsonl"
KG_PATH = ROOT_DIR / "data" / "knowhub" / "kg" / "triples.json"
OUT_DIR = ROOT_DIR / "eval_reports" / "knowhub_demo"


def normalize(text: str) -> str:
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]", "", str(text or "").lower())


def keyword_coverage(answer: str, keywords: List[str]) -> float:
    if not keywords:
        return 0.0
    text = normalize(answer)
    hit = sum(1 for kw in keywords if normalize(kw) in text)
    return round(hit / len(keywords), 4)


def load_qa() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with QA_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def rank_of_gold(retrieved: List[Dict[str, Any]], gold: List[str]) -> int | None:
    if not gold:
        return None
    for idx, item in enumerate(retrieved, start=1):
        name = normalize(item.get("file_name", ""))
        if any(normalize(g) and normalize(g) in name for g in gold):
            return idx
    return None


def evaluate_sample(engine: LangChainRAGEngine, sample: Dict[str, Any]) -> Dict[str, Any]:
    question = str(sample["question"]).strip()
    gold = sample.get("gold_sources") or []
    keywords = sample.get("expected_keywords") or []
    top_k = int(sample.get("top_k", 5))

    t0 = time.perf_counter()
    result = engine.answer(question, top_k=top_k)
    latency_ms = round((time.perf_counter() - t0) * 1000, 2)

    retrieved = result.get("retrieved", [])
    rank = rank_of_gold(retrieved, gold)
    kg = result.get("kg", {}) or {}

    return {
        "id": sample.get("id", ""),
        "question": question,
        "reference_answer": sample.get("reference_answer", ""),
        "answer": result.get("answer", ""),
        "answer_mode": result.get("answer_mode", ""),
        "model_used": result.get("model_used", ""),
        "warning": result.get("warning", ""),
        "latency_ms": latency_ms,
        "retrieved_count": len(retrieved),
        "hit_at_1": int(rank == 1),
        "hit_at_3": int(rank is not None and rank <= 3),
        "hit_at_5": int(rank is not None and rank <= 5),
        "mrr_at_5": round((1.0 / rank) if rank and rank <= 5 else 0.0, 4),
        "keyword_coverage": keyword_coverage(result.get("answer", ""), keywords),
        "kg_entities": [e.get("name", "") for e in kg.get("entities", [])],
        "gold_sources": gold,
        "top_sources": [r.get("file_name", "") for r in retrieved[:top_k]],
    }


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {}
    return {
        "total_samples": len(rows),
        "avg_latency_ms": round(statistics.mean(r["latency_ms"] for r in rows), 2),
        "hit_at_1": round(sum(r["hit_at_1"] for r in rows) / len(rows), 4),
        "hit_at_3": round(sum(r["hit_at_3"] for r in rows) / len(rows), 4),
        "hit_at_5": round(sum(r["hit_at_5"] for r in rows) / len(rows), 4),
        "mrr_at_5": round(sum(r["mrr_at_5"] for r in rows) / len(rows), 4),
        "avg_keyword_coverage": round(statistics.mean(r["keyword_coverage"] for r in rows), 4),
        "llm_generated": sum(1 for r in rows if r["answer_mode"] == "llm_generated"),
        "offline_extractive": sum(1 for r in rows if r["answer_mode"] == "offline_extractive"),
        "kg_entity_hits": sum(1 for r in rows if r["kg_entities"]),
    }


def write_report(rows: List[Dict[str, Any]], summary: Dict[str, Any], health: Dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "summary.json").write_text(
        json.dumps({"summary": summary, "engine_health": health, "results": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    with (OUT_DIR / "detail.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else [])
        writer.writeheader()
        writer.writerows(rows)

    lines = ["# KnowHub 演示评测报告", "", "## 总览"]
    for k, v in summary.items():
        lines.append(f"- {k}: {v}")
    lines += ["", "## 引擎状态", f"- LLM 就绪: {health.get('llm_ready')}",
              f"- 重排序: {health.get('reranker_enabled')} ({health.get('reranker_model')})",
              f"- 向量库: {health.get('vector_count')}，BM25: {health.get('bm25_count')}",
              f"- 图谱: {health.get('kg_stats')}", "", "## 明细",
              "| id | hit@5 | mrr@5 | kw_cov | mode | 命中实体 | 问题 |",
              "|---|---:|---:|---:|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {r['id']} | {r['hit_at_5']} | {r['mrr_at_5']} | {r['keyword_coverage']} | "
            f"{r['answer_mode']} | {'、'.join(r['kg_entities'])} | {r['question']} |"
        )
    (OUT_DIR / "report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="KnowHub 演示与评测")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，0 为全部")
    parser.add_argument("--query", type=str, default="", help="单条问题演示，跳过批量评测")
    parser.add_argument("--top_k", type=int, default=5)
    args = parser.parse_args()

    engine = LangChainRAGEngine(kg_triples_path=str(KG_PATH))
    health = engine.health()

    if args.query:
        result = engine.answer(args.query, top_k=args.top_k)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    samples = load_qa()
    if args.limit > 0:
        samples = samples[: args.limit]

    rows: List[Dict[str, Any]] = []
    for i, sample in enumerate(samples, 1):
        row = evaluate_sample(engine, sample)
        rows.append(row)
        print(f"[{i}/{len(samples)}] {row['id']} hit@5={row['hit_at_5']} "
              f"kw={row['keyword_coverage']} mode={row['answer_mode']} 实体={row['kg_entities']}")

    summary = summarize(rows)
    write_report(rows, summary, health)

    print("\n===== 演示问答样例（前 3 条）=====")
    for r in rows[:3]:
        print(f"\n问：{r['question']}")
        print(f"答：{r['answer']}")
        print(f"来源：{', '.join(r['top_sources']) or '-'}")

    print("\n===== 评测汇总 =====")
    for k, v in summary.items():
        print(f"{k}: {v}")
    print(f"\n报告目录：{OUT_DIR}")


if __name__ == "__main__":
    main()
