# -*- coding: utf-8 -*-
"""
知枢 KnowHub 演示原型构建脚本：
1.（默认）清空旧向量库与切块缓存，保证演示只使用种子语料
2. 解析 data/knowhub/docs 下全部文档并入库（Chroma + BM25 + 重排序）
3. 加载 data/knowhub/kg/triples.json 知识图谱
4. 回写 data/chunks/chunks.jsonl 与 manifest.json，供独立检索/评测脚本复用

用法：
    python scripts/knowhub_build.py            # 重置后重建
    python scripts/knowhub_build.py --keep     # 保留现有向量库，仅追加新文档
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv

load_dotenv(ROOT_DIR / ".env", override=False)

from app.services.rag.langchain_rag import LangChainRAGEngine

DOCS_DIR = ROOT_DIR / "data" / "knowhub" / "docs"
KG_PATH = ROOT_DIR / "data" / "knowhub" / "kg" / "triples.json"
CHUNKS_DIR = ROOT_DIR / "data" / "chunks"
SUPPORTED_EXTS = {".md", ".txt", ".docx", ".xlsx", ".pdf", ".csv"}


def reset_vector_store(persist_dir: Path) -> None:
    if not persist_dir.exists():
        return
    for child in persist_dir.iterdir():
        try:
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        except Exception as e:
            print(f"  跳过删除 {child.name}: {e}")


def write_chunks_jsonl(engine: LangChainRAGEngine) -> dict:
    CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
    chunks_path = CHUNKS_DIR / "chunks.jsonl"
    records = []
    sources: dict[str, dict] = {}

    for doc in engine.all_chunks:
        meta = doc.metadata or {}
        record = {
            "chunk_id": meta.get("chunk_id", ""),
            "source_path": meta.get("source_path", ""),
            "source_name": meta.get("file_name", ""),
            "source_type": meta.get("file_type", ""),
            "chunk_index": meta.get("chunk_index", 0),
            "text": doc.page_content,
            "start_char": 0,
            "end_char": len(doc.page_content),
            "metadata": meta,
        }
        records.append(record)
        src = record["source_name"]
        bucket = sources.setdefault(
            src,
            {"source_name": src, "source_path": record["source_path"],
             "source_type": record["source_type"], "chunk_count": 0, "text_length": 0},
        )
        bucket["chunk_count"] += 1
        bucket["text_length"] += len(doc.page_content)

    with open(chunks_path, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    manifest = {
        "project": "知枢 KnowHub",
        "built_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "input_dir": str(DOCS_DIR.relative_to(ROOT_DIR)),
        "chunk_file": "data/chunks/chunks.jsonl",
        "total_docs": len(sources),
        "total_chunks": len(records),
        "sources": list(sources.values()),
        "vector_count": engine.vector_count(),
        "bm25_count": engine.bm25_count(),
        "kg_stats": engine.kg_store.stats() if engine.kg_store is not None else None,
    }
    (CHUNKS_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="KnowHub 原型构建")
    parser.add_argument("--keep", action="store_true", help="保留现有向量库，仅追加新文档")
    parser.add_argument("--docs-dir", type=str, default=str(DOCS_DIR))
    args = parser.parse_args()

    docs_dir = Path(args.docs_dir)
    files = sorted(p for p in docs_dir.iterdir() if p.suffix.lower() in SUPPORTED_EXTS)
    if not files:
        raise SystemExit(f"未找到可入库文档：{docs_dir}")

    persist_dir = Path(__import__("os").getenv("RAG_DB_DIR", ".kode/chroma_rag"))
    if not persist_dir.is_absolute():
        persist_dir = ROOT_DIR / persist_dir

    if not args.keep:
        print(f"[1/3] 重置向量库：{persist_dir}")
        reset_vector_store(persist_dir)
    else:
        print("[1/3] 保留现有向量库")

    print("[2/3] 初始化引擎并入库文档 ...")
    engine = LangChainRAGEngine(kg_triples_path=str(KG_PATH))

    report = engine.ingest_files([str(p) for p in files])

    print(f"  文件成功：{report['files_ok']}/{report['files_total']}，"
          f"切块：{report['chunks_total']}，向量库：{report['vector_count']}，"
          f"BM25：{report['bm25_count']}")

    print("[3/3] 回写 chunks.jsonl 与清单 ...")
    manifest = write_chunks_jsonl(engine)

    health = engine.health()
    print("\n===== 构建完成 =====")
    print(f"文档数：{manifest['total_docs']}，切块数：{manifest['total_chunks']}")
    print(f"LLM：{'已就绪' if health['llm_ready'] else '离线抽取式回退'}（{health['llm_model']}）")
    print(f"重排序：{'启用' if health['reranker_enabled'] else '未启用'} {health['reranker_model']}")
    if health["kg_enabled"]:
        ks = health["kg_stats"]
        print(f"知识图谱：{ks['node_count']} 节点 / {ks['edge_count']} 边")
    else:
        print(f"知识图谱：未启用（{health['kg_error']}）")
    print(f"清单：data/chunks/manifest.json")


if __name__ == "__main__":
    main()
