from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.services.retrieval.simple_retriever import (
    SimpleRetriever,
    RetrievedChunk,
    expand_query,
)

@dataclass
class RagAnswer:
    query: str
    answer: str
    retrieved: List[Dict[str, Any]]
    context: str
    model_used: str
    answer_mode: str  # llm / fallback_extractive / fallback_empty
    warning: str = ""

class RagEngine:
    """
    最小可用 RAG 引擎：
    - 检索 top_k chunks
    - 拼接上下文
    - 调用 OpenAI 兼容接口
    - 没有模型配置时做抽取式 fallback
    """

    def __init__(
        self,
        chunks_jsonl_path: str,
        top_k: int = 5,
        max_context_chars: int = 6000,
    ):
        self.chunks_jsonl_path = Path(chunks_jsonl_path)
        self.top_k = top_k
        self.max_context_chars = max_context_chars
        self.retriever = SimpleRetriever(chunks_jsonl_path)
        self.retriever.load()

    def retrieve(self, query: str, top_k: Optional[int] = None) -> List[RetrievedChunk]:
        k = top_k or self.top_k
        return self.retriever.search(query, top_k=k)

    def build_context(self, chunks: List[RetrievedChunk]) -> str:
        parts: List[str] = []
        total = 0

        for idx, c in enumerate(chunks, 1):
            block = (
                f"[Chunk {idx}] "
                f"source_name={c.source_name} | "
                f"chunk_id={c.chunk_id} | "
                f"chunk_index={c.chunk_index} | "
                f"score={c.score:.4f}\n"
                f"{c.text.strip()}"
            ).strip()

            if total + len(block) > self.max_context_chars:
                remain = self.max_context_chars - total
                if remain <= 0:
                    break
                parts.append(block[:remain])
                break

            parts.append(block)
            total += len(block)

        return "\n\n---\n\n".join(parts)

    def build_prompt(self, query: str, context: str) -> List[Dict[str, str]]:
        system_prompt = (
            "你是一个严谨的中文助手。"
            "请只根据给定上下文回答问题；"
            "如果上下文不足以回答，请明确说明不足，并给出需要补充的信息。"
            "尽量先结论后依据，简洁但可执行。"
        )

        user_prompt = f"""问题：
{query}

可用上下文：
{context if context.strip() else "（没有检索到相关上下文）"}

回答要求：
1. 先给结论
2. 再给依据
3. 如果信息不足，明确说明
4. 如果上下文中有来源差异，请指出
"""

        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

    def _call_openai_compatible(
        self,
        messages: List[Dict[str, str]],
        model: str,
        base_url: str,
        api_key: str,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> str:
        url = base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        req = urllib.request.Request(
            url=url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
                data = json.loads(raw)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"LLM 请求失败: HTTP {e.code} -> {detail}") from e
        except Exception as e:
            raise RuntimeError(f"LLM 请求失败: {e}") from e

        try:
            return data["choices"][0]["message"]["content"].strip()
        except Exception:
            raise RuntimeError(f"LLM 返回格式异常: {data}")

    def _sentence_split(self, text: str) -> List[str]:
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        if not text:
            return []
        parts = re.split(r"(?<=[。！？!?；;])\s*", text)
        return [p.strip() for p in parts if p.strip()]

    def _extractive_answer(self, query: str, chunks: List[RetrievedChunk]) -> str:
        """
        无 LLM 时的可读 fallback：
        从检索到的 chunk 中挑出最相关句子，拼成简短答案。
        """
        if not chunks:
            return "没有检索到相关上下文，无法回答。"

        q_terms = expand_query(query)
        q_terms = [t for t in q_terms if len(t.strip()) >= 2]

        scored_sentences: List[tuple[float, str, str]] = []

        for ch in chunks:
            sents = self._sentence_split(ch.text)
            if not sents:
                preview = ch.text.strip()
                if preview:
                    s = 0.0
                    norm = preview.lower()
                    for term in q_terms:
                        if term.lower() in norm:
                            s += 1.0
                    scored_sentences.append((s, preview, ch.source_name))
                continue

            for sent in sents:
                norm = sent.lower()
                s = 0.0
                for term in q_terms:
                    if term.lower() in norm:
                        s += 1.0
                if s > 0:
                    # 给靠前 chunk 更高权重
                    s += max(0.0, 2.0 - ch.chunk_index * 0.1)
                    scored_sentences.append((s, sent, ch.source_name))

        if not scored_sentences:
            # 退化成 chunk 摘要
            lines = []
            for ch in chunks[:3]:
                preview = ch.text.strip().replace("\n", " ")
                preview = preview[:220] + ("..." if len(preview) > 220 else "")
                lines.append(f"- {ch.source_name} / {ch.chunk_id}: {preview}")
            return "从检索内容看，相关信息如下：\n" + "\n".join(lines)

        scored_sentences.sort(key=lambda x: x[0], reverse=True)

        top_sentences = []
        seen = set()
        for score, sent, src in scored_sentences:
            key = sent.strip()
            if key in seen:
                continue
            seen.add(key)
            top_sentences.append((score, sent, src))
            if len(top_sentences) >= 5:
                break

        grouped: Dict[str, List[str]] = {}
        for _, sent, src in top_sentences:
            grouped.setdefault(src, []).append(sent)

        lines = ["从检索到的上下文中整理出以下要点："]
        for src, sents in grouped.items():
            lines.append(f"【{src}】")
            for sent in sents:
                lines.append(f"- {sent}")

        return "\n".join(lines)

    def answer(self, query: str, top_k: Optional[int] = None) -> RagAnswer:
        retrieved = self.retrieve(query, top_k=top_k)
        context = self.build_context(retrieved)

        retrieved_preview = [
            {
                "chunk_id": x.chunk_id,
                "source_name": x.source_name,
                "source_path": x.source_path,
                "source_type": x.source_type,
                "chunk_index": x.chunk_index,
                "score": round(x.score, 6),
                "text_preview": (x.text[:240] + "...") if len(x.text) > 240 else x.text,
            }
            for x in retrieved
        ]

        base_url = (
            os.getenv("LLM_BASE_URL", "").strip()
            or os.getenv("DEEPSEEK_BASE_URL", "").strip()
        )

        api_key = (
            os.getenv("LLM_API_KEY", "").strip()
            or os.getenv("DEEPSEEK_API_KEY", "").strip()
        )

        model = (
            os.getenv("LLM_MODEL", "").strip()
            or os.getenv("DEEPSEEK_MODEL", "").strip()
            or "gpt-4o-mini"
        )

        # 没配 LLM：走 fallback
        if not base_url or not api_key:
            answer = self._extractive_answer(query, retrieved)
            warning = "未配置 LLM_BASE_URL / LLM_API_KEY，当前使用抽取式 fallback。"
            mode = "fallback_extractive" if retrieved else "fallback_empty"
            return RagAnswer(
                query=query,
                answer=answer,
                retrieved=retrieved_preview,
                context=context,
                model_used=model,
                answer_mode=mode,
                warning=warning,
            )

        # 配了 LLM：走真实生成
        messages = self.build_prompt(query, context)
        answer = self._call_openai_compatible(
            messages=messages,
            model=model,
            base_url=base_url,
            api_key=api_key,
        )

        return RagAnswer(
            query=query,
            answer=answer,
            retrieved=retrieved_preview,
            context=context,
            model_used=model,
            answer_mode="llm",
            warning="",
        )