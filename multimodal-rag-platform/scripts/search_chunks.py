from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# =========================
# 修复项目根目录导入
# =========================
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.services.retrieval.simple_retriever import SimpleRetriever

def main():
    parser = argparse.ArgumentParser(description="第 9 步：文档检索")
    parser.add_argument("--chunks", type=str, default="data/chunks/chunks.jsonl", help="chunk 文件路径")
    parser.add_argument("--query", type=str, required=True, help="检索问题")
    parser.add_argument("--top_k", type=int, default=5, help="返回前 K 条")
    parser.add_argument("--preview_len", type=int, default=220, help="预览文本长度")
    parser.add_argument("--output_json", type=str, default="", help="可选：输出 JSON 文件")
    args = parser.parse_args()

    retriever = SimpleRetriever(args.chunks)
    retriever.load()

    results = retriever.search_with_preview(
        query=args.query,
        top_k=args.top_k,
        preview_len=args.preview_len,
    )

    output = {
        "query": args.query,
        "chunks_file": args.chunks,
        "top_k": args.top_k,
        "count": len(results),
        "results": results,
    }

    print(json.dumps(output, ensure_ascii=False, indent=2))

    if args.output_json.strip():
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n已保存: {out_path}")

if __name__ == "__main__":
    main()