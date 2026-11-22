# -*- coding: utf-8 -*-
"""离线回退自检：强制关闭 LLM，确认引擎走抽取式回答且不抛异常。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv

load_dotenv(ROOT_DIR / ".env", override=False)

from app.services.rag.langchain_rag import LangChainRAGEngine


def main() -> None:
    engine = LangChainRAGEngine(
        kg_triples_path=str(ROOT_DIR / "data" / "knowhub" / "kg" / "triples.json")
    )
    # 模拟 LLM 不可用：清空客户端并标记未就绪
    engine.llm = None
    engine.llm_ready = False

    result = engine.answer("BM25 是什么检索方式", top_k=5)
    print("answer_mode:", result["answer_mode"])
    print("model_used:", result["model_used"])
    print("warning:", result["warning"])
    print("retrieved:", len(result["retrieved"]))
    print("answer:", result["answer"][:200])

    assert result["answer_mode"] == "offline_extractive", "未进入离线抽取模式"
    assert result["retrieved"], "离线模式下仍应检索到片段"
    print("\n离线回退自检通过。")


if __name__ == "__main__":
    main()
