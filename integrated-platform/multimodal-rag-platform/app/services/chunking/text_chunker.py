from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Union

from app.schemas.chunk import ChunkRecord

def _get_field(obj: Any, name: str, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)

class TextChunker:
    """
    文本切块器：
    - 优先按段落切
    - 段落过长时按句子切
    - 仍过长时按固定长度硬切
    """

    def __init__(
        self,
        max_chars: int = 800,
        overlap_chars: int = 120,
        min_chunk_chars: int = 120,
    ):
        self.max_chars = max_chars
        self.overlap_chars = overlap_chars
        self.min_chunk_chars = min_chunk_chars

    def normalize_text(self, text: str) -> str:
        if not text:
            return ""

        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        return text.strip()

    def split_by_paragraphs(self, text: str) -> List[str]:
        parts = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
        return parts

    def split_by_sentences(self, text: str) -> List[str]:
        """
        中文/英文句子切分，尽量保留语义。
        """
        pieces = re.split(r"(?<=[。！？!?；;\.\n])", text)
        return [p.strip() for p in pieces if p.strip()]

    def hard_split(self, text: str) -> List[str]:
        """
        固定长度硬切，并带 overlap。
        """
        chunks: List[str] = []
        if not text:
            return chunks

        step = max(1, self.max_chars - self.overlap_chars)
        start = 0
        n = len(text)

        while start < n:
            end = min(n, start + self.max_chars)
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= n:
                break
            start += step

        return chunks

    def pack_segments(self, segments: List[str]) -> List[str]:
        """
        把段落/句子尽量拼成不超过 max_chars 的块。
        """
        chunks: List[str] = []
        current = ""

        for seg in segments:
            seg = seg.strip()
            if not seg:
                continue

            if len(seg) > self.max_chars:
                # 太长，先把当前块吐出去
                if current.strip():
                    chunks.append(current.strip())
                    current = ""

                # 再对超长片段做更细拆分
                sub_segments = self.split_by_sentences(seg)
                if not sub_segments or (len(sub_segments) == 1 and len(sub_segments[0]) > self.max_chars):
                    chunks.extend(self.hard_split(seg))
                else:
                    chunks.extend(self.pack_segments(sub_segments))
                continue

            if not current:
                current = seg
                continue

            candidate = current + "\n" + seg
            if len(candidate) <= self.max_chars:
                current = candidate
            else:
                chunks.append(current.strip())
                current = seg

        if current.strip():
            chunks.append(current.strip())

        return chunks

    def chunk_text(self, text: str) -> List[str]:
        text = self.normalize_text(text)
        if not text:
            return []

        paragraphs = self.split_by_paragraphs(text)
        if not paragraphs:
            return []

        chunks = self.pack_segments(paragraphs)

        # 兜底：太少或太碎时，再过滤一下很短的尾块
        final_chunks: List[str] = []
        for c in chunks:
            c = c.strip()
            if not c:
                continue
            if final_chunks and len(c) < self.min_chunk_chars and len(final_chunks[-1]) + len(c) + 1 <= self.max_chars:
                final_chunks[-1] = final_chunks[-1] + "\n" + c
            else:
                final_chunks.append(c)

        return final_chunks

    def chunk_parsed_document(self, parsed_doc: Any) -> List[ChunkRecord]:
        """
        输入可以是：
        - ParsedDocument 对象
        - dict
        """
        source_path = str(_get_field(parsed_doc, "source_path", "")).strip()
        source_name = str(_get_field(parsed_doc, "source_name", "")).strip() or Path(source_path).name
        source_type = str(_get_field(parsed_doc, "source_type", "unknown")).strip() or "unknown"
        text = str(_get_field(parsed_doc, "text", "") or "")
        metadata = dict(_get_field(parsed_doc, "metadata", {}) or {})
        warnings = list(_get_field(parsed_doc, "warnings", []) or [])

        chunks_text = self.chunk_text(text)

        records: List[ChunkRecord] = []
        stem = Path(source_name).stem or "document"

        for idx, chunk_text in enumerate(chunks_text):
            rec = ChunkRecord(
                chunk_id=f"{stem}_{idx:04d}",
                source_path=source_path,
                source_name=source_name,
                source_type=source_type,
                chunk_index=idx,
                text=chunk_text,
                start_char=0,
                end_char=len(chunk_text),
                metadata={
                    **metadata,
                    "warnings": warnings,
                    "chunker": {
                        "max_chars": self.max_chars,
                        "overlap_chars": self.overlap_chars,
                        "min_chunk_chars": self.min_chunk_chars,
                    },
                },
            )
            records.append(rec)

        return records