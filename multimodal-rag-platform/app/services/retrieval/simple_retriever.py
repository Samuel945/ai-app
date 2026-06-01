from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

def normalize_text(text: str) -> str:
    if not text:
        return ""
    text = str(text).lower()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\s+", " ", text)
    return text.strip()

def tokenize(text: str) -> List[str]:
    """
    更适合中文的轻量 token 方案：
    - 英文/数字按词切
    - 中文保留连续中文串
    - 再补充 2 字符 n-gram，提升“第8步/切块/入库”这种短语召回
    """
    text = normalize_text(text)
    if not text:
        return []

    tokens: List[str] = []

    # 英文/数字/下划线
    tokens.extend(re.findall(r"[a-zA-Z0-9_]+", text))

    # 连续中文串
    chinese_spans = re.findall(r"[\u4e00-\u9fff]+", text)
    for span in chinese_spans:
        if len(span) <= 2:
            tokens.append(span)
        else:
            tokens.append(span)
            # 中文 bigram
            for i in range(len(span) - 1):
                bg = span[i : i + 2]
                if len(bg.strip()) == 2:
                    tokens.append(bg)

    return [t for t in tokens if t.strip()]

def expand_query(query: str) -> List[str]:
    """
    同义词/别名扩展，提升召回。
    你可以按自己的项目继续补。
    """
    q = normalize_text(query)
    base_tokens = tokenize(q)

    synonym_map = {
        "切块": ["chunk", "分块", "分段", "文本切分", "文本分块"],
        "入库": ["写入", "存储", "保存", "chunks", "jsonl"],
        "检索": ["搜索", "召回", "查找", "retrieval", "search"],
        "rag": ["检索增强", "生成", "问答", "answer"],
        "ocr": ["文字识别", "图片识别", "paddleocr", "ocr解析", "识别失败"],
        "兼容": ["适配", "支持", "兼容性"],
        "报错": ["错误", "异常", "traceback", "exception", "failure"],
        "导入": ["import", "module", "包", "路径"],
        "路径": ["目录", "文件", "file", "path", "workspace"],
        "模型": ["llm", "大模型", "模型服务", "openai"],
        "第8步": ["切块", "入库", "chunks", "manifest"],
        "第9步": ["检索", "retrieval", "search"],
        "第10步": ["rag", "生成", "answer"],
    }

    expanded = list(base_tokens)

    for key, vals in synonym_map.items():
        if key.lower() in q:
            expanded.extend(vals)

    # 再加一些通用短语
    if "第8步" in q or "切块" in q or "入库" in q:
        expanded.extend(["chunk", "chunks", "jsonl", "manifest", "text_chunker", "build_chunks"])
    if "ocr" in q or "图片" in q or "识别" in q:
        expanded.extend(["paddleocr", "ocr", "parser", "image", "text"])
    if "报错" in q or "错误" in q:
        expanded.extend(["error", "exception", "traceback", "failed"])
    if "rag" in q or "回答" in q or "生成" in q:
        expanded.extend(["context", "retrieval", "answer", "prompt"])

    # 去重保序
    seen = set()
    out: List[str] = []
    for t in expanded:
        t = t.strip().lower()
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)

    return out

@dataclass
class RetrievedChunk:
    chunk_id: str
    source_name: str
    source_path: str
    source_type: str
    chunk_index: int
    score: float
    text: str
    metadata: Dict[str, Any]

class SimpleRetriever:
    """
    增强版轻量检索器：
    - 文本 + 文件名 + 元数据综合打分
    - 中文 token + bigram
    - 查询扩展
    """

    def __init__(self, chunks_jsonl_path: str):
        self.chunks_jsonl_path = Path(chunks_jsonl_path)
        self.records: List[Dict[str, Any]] = []
        self.doc_tokens: List[List[str]] = []
        self.doc_tf: List[Dict[str, int]] = []
        self.df: Dict[str, int] = {}
        self.doc_count: int = 0
        self.loaded: bool = False

    def load(self) -> None:
        if not self.chunks_jsonl_path.exists():
            raise FileNotFoundError(f"chunks 文件不存在: {self.chunks_jsonl_path}")

        records: List[Dict[str, Any]] = []
        doc_tokens: List[List[str]] = []
        doc_tf: List[Dict[str, int]] = []
        df: Dict[str, int] = {}

        with open(self.chunks_jsonl_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                obj = json.loads(line)
                text = str(obj.get("text", "") or "")
                source_name = str(obj.get("source_name", "") or "")
                source_type = str(obj.get("source_type", "") or "")
                metadata = obj.get("metadata", {}) or {}

                # 把多个字段拼进检索文本，提高召回
                meta_text = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
                full_text = " \n ".join([source_name, source_type, text, meta_text])

                tokens = tokenize(full_text)

                tf: Dict[str, int] = {}
                for tok in tokens:
                    tf[tok] = tf.get(tok, 0) + 1

                for tok in set(tokens):
                    df[tok] = df.get(tok, 0) + 1

                records.append(obj)
                doc_tokens.append(tokens)
                doc_tf.append(tf)

        self.records = records
        self.doc_tokens = doc_tokens
        self.doc_tf = doc_tf
        self.df = df
        self.doc_count = len(records)
        self.loaded = True

    def _idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log((self.doc_count + 1) / (df + 1)) + 1.0

    def _score_doc(self, query_tokens: List[str], doc_idx: int) -> float:
        tf = self.doc_tf[doc_idx]
        rec = self.records[doc_idx]

        text = str(rec.get("text", "") or "")
        source_name = normalize_text(str(rec.get("source_name", "") or ""))
        source_type = normalize_text(str(rec.get("source_type", "") or ""))
        metadata = normalize_text(json.dumps(rec.get("metadata", {}) or {}, ensure_ascii=False))

        doc_norm = normalize_text(" ".join([source_name, source_type, text, metadata]))

        score = 0.0

        # 1) 普通 TF-IDF
        for term in query_tokens:
            freq = tf.get(term, 0)
            if freq > 0:
                score += (1.0 + math.log(freq)) * self._idf(term)

        # 2) 文件名/源类型额外加权
        for term in query_tokens:
            if term and term in source_name:
                score += 2.5
            if term and term in source_type:
                score += 1.5

        # 3) 连续片段命中奖励
        joined = " ".join(query_tokens[:4])
        if joined and joined in doc_norm:
            score += 2.0

        # 4) 任意 token 命中密度
        hit_count = sum(1 for term in query_tokens if term in doc_norm)
        if hit_count:
            score += min(2.0, hit_count * 0.2)

        # 5) 如果是“第8步/切块/入库”这种问法，文件名/内容里出现 build_chunks / chunk 更加分
        if any(t in query_tokens for t in ["chunk", "chunks", "切块", "分块", "分段"]):
            if "chunk" in doc_norm or "chunks" in doc_norm:
                score += 2.5
            if "build_chunks" in doc_norm or "text_chunker" in doc_norm:
                score += 2.0

        if any(t in query_tokens for t in ["ocr", "paddleocr", "识别", "文字识别"]):
            if "ocr" in doc_norm or "paddleocr" in doc_norm:
                score += 2.5
            if "parser" in doc_norm or "image" in doc_norm:
                score += 1.0

        return score

    def search(self, query: str, top_k: int = 5) -> List[RetrievedChunk]:
        if not self.loaded:
            self.load()

        query_tokens = expand_query(query)
        if not query_tokens:
            return []

        scored: List[Tuple[int, float]] = []
        for i in range(self.doc_count):
            s = self._score_doc(query_tokens, i)
            if s > 0:
                scored.append((i, s))

        scored.sort(key=lambda x: x[1], reverse=True)
        scored = scored[:top_k]

        results: List[RetrievedChunk] = []
        for idx, score in scored:
            rec = self.records[idx]
            results.append(
                RetrievedChunk(
                    chunk_id=str(rec.get("chunk_id", "")),
                    source_name=str(rec.get("source_name", "")),
                    source_path=str(rec.get("source_path", "")),
                    source_type=str(rec.get("source_type", "")),
                    chunk_index=int(rec.get("chunk_index", 0)),
                    score=float(score),
                    text=str(rec.get("text", "")),
                    metadata=dict(rec.get("metadata", {}) or {}),
                )
            )

        return results

    def search_with_preview(self, query: str, top_k: int = 5, preview_len: int = 220) -> List[Dict[str, Any]]:
        results = self.search(query, top_k=top_k)
        out: List[Dict[str, Any]] = []

        for r in results:
            text = r.text.strip().replace("\n", " ")
            preview = text[:preview_len] + ("..." if len(text) > preview_len else "")
            out.append(
                {
                    "chunk_id": r.chunk_id,
                    "source_name": r.source_name,
                    "source_path": r.source_path,
                    "source_type": r.source_type,
                    "chunk_index": r.chunk_index,
                    "score": round(r.score, 6),
                    "preview": preview,
                    "metadata": r.metadata,
                }
            )

        return out