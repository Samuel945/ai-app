from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# =========================
# 修复项目根目录导入
# =========================
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# 自动加载项目根目录 .env
load_dotenv(ROOT_DIR / ".env")

# 兼容 DEEPSEEK_* -> LLM_*
os.environ.setdefault("LLM_BASE_URL", os.getenv("LLM_BASE_URL", "") or os.getenv("DEEPSEEK_BASE_URL", ""))
os.environ.setdefault("LLM_API_KEY", os.getenv("LLM_API_KEY", "") or os.getenv("DEEPSEEK_API_KEY", ""))
os.environ.setdefault("LLM_MODEL", os.getenv("LLM_MODEL", "") or os.getenv("DEEPSEEK_MODEL", ""))

from app.services.rag.rag_engine import RagEngine

def main():
    parser = argparse.ArgumentParser(description="第 12 步：RAG 问答")
    parser.add_argument("--chunks", type=str, default="data/chunks/chunks.jsonl", help="chunk 文件路径")
    parser.add_argument("--query", type=str, required=True, help="用户问题")
    parser.add_argument("--top_k", type=int, default=5, help="检索 top_k")
    parser.add_argument("--output_json", type=str, default="", help="可选：输出 JSON 文件")
    parser.add_argument("--show_context", action="store_true", help="是否打印上下文")
    args = parser.parse_args()

    engine = RagEngine(
        chunks_jsonl_path=args.chunks,
        top_k=args.top_k,
    )

    result = engine.answer(args.query, top_k=args.top_k)

    output = {
        "query": result.query,
        "answer_mode": result.answer_mode,
        "answer": result.answer,
        "retrieved": result.retrieved,
        "context": result.context if args.show_context else "",
        "model_used": result.model_used,
        "warning": result.warning,
    }

    print(json.dumps(output, ensure_ascii=False, indent=2))

    if args.output_json.strip():
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n已保存: {out_path}")

if __name__ == "__main__":
    main()