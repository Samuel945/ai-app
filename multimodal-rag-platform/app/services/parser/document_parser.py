from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import fitz  # PyMuPDF
from bs4 import BeautifulSoup
import docx

from app.schemas.document import ParsedDocument

class DocumentParser:
    """
    统一文档解析器：
    - PDF
    - TXT
    - MD
    - DOCX
    - HTML
    - 图片（OCR）
    """

    def __init__(self, enable_ocr: bool = True, ocr_lang: str = "ch"):
        self.enable_ocr = enable_ocr
        self.ocr_lang = ocr_lang
        self._ocr = None

    def detect_type(self, file_path: str) -> str:
        suffix = Path(file_path).suffix.lower().strip(".")
        if suffix == "pdf":
            return "pdf"
        if suffix in {"md", "markdown"}:
            return "markdown"
        if suffix == "txt":
            return "txt"
        if suffix in {"doc", "docx"}:
            return "docx"
        if suffix in {"html", "htm"}:
            return "html"
        if suffix in {"png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp"}:
            return "image"
        return "unknown"

    def parse(self, file_path: str) -> ParsedDocument:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"文件不存在: {file_path}")

        source_type = self.detect_type(file_path)
        warnings: List[str] = []
        metadata: Dict[str, Any] = {
            "file_size": path.stat().st_size,
            "suffix": path.suffix.lower(),
        }

        try:
            if source_type == "pdf":
                text, extra = self._parse_pdf(path)
                metadata.update(extra)
            elif source_type in {"txt", "markdown"}:
                text, extra = self._parse_text(path)
                metadata.update(extra)
            elif source_type == "docx":
                text, extra = self._parse_docx(path)
                metadata.update(extra)
            elif source_type == "html":
                text, extra = self._parse_html(path)
                metadata.update(extra)
            elif source_type == "image":
                text, extra, warning_list = self._parse_image(path)
                metadata.update(extra)
                warnings.extend(warning_list)
            else:
                text = path.read_text(encoding="utf-8", errors="ignore")
                warnings.append("未识别文件类型，已按文本兜底读取")
        except Exception as e:
            raise RuntimeError(f"解析失败: {file_path} -> {e}") from e

        text = self._clean_text(text)

        return ParsedDocument(
            source_path=str(path),
            source_name=path.name,
            source_type=source_type,
            text=text,
            metadata=metadata,
            warnings=warnings,
            success=True,
        )

    def save_parsed_json(self, parsed: ParsedDocument, output_dir: str) -> str:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        output_path = out_dir / f"{Path(parsed.source_name).stem}.json"
        output_path.write_text(
            json.dumps(parsed.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return str(output_path)

    def _parse_pdf(self, path: Path) -> tuple[str, Dict[str, Any]]:
        doc = fitz.open(str(path))
        pages_text: List[str] = []
        page_count = doc.page_count

        for i in range(page_count):
            page = doc.load_page(i)
            page_text = page.get_text("text")
            if page_text:
                pages_text.append(f"[PAGE {i + 1}]\n{page_text}")

        extra = {
            "page_count": page_count,
            "parser": "pymupdf",
        }
        return "\n\n".join(pages_text), extra

    def _parse_text(self, path: Path) -> tuple[str, Dict[str, Any]]:
        encodings = ["utf-8", "utf-8-sig", "gbk", "gb2312", "latin1"]
        last_error = None

        for enc in encodings:
            try:
                text = path.read_text(encoding=enc)
                return text, {"encoding": enc, "parser": "text"}
            except Exception as e:
                last_error = e

        raise RuntimeError(f"无法读取文本文件，最后错误: {last_error}")

    def _parse_docx(self, path: Path) -> tuple[str, Dict[str, Any]]:
        document = docx.Document(str(path))
        paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
        tables_text: List[str] = []

        for table in document.tables:
            for row in table.rows:
                row_text = [cell.text.strip() for cell in row.cells]
                if any(row_text):
                    tables_text.append(" | ".join(row_text))

        text_parts = paragraphs + tables_text
        extra = {
            "paragraph_count": len(paragraphs),
            "table_line_count": len(tables_text),
            "parser": "python-docx",
        }
        return "\n".join(text_parts), extra

    def _parse_html(self, path: Path) -> tuple[str, Dict[str, Any]]:
        raw = path.read_text(encoding="utf-8", errors="ignore")
        soup = BeautifulSoup(raw, "lxml")

        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

        text = soup.get_text("\n", strip=True)
        extra = {
            "parser": "beautifulsoup",
        }
        return text, extra

    def _init_ocr(self):
        """
        兼容不同版本 PaddleOCR 的初始化方式。
        """
        try:
            from paddleocr import PaddleOCR
        except Exception as e:
            raise RuntimeError(f"未安装或无法导入 paddleocr：{e}")

        init_candidates = [
            {"use_angle_cls": True, "lang": self.ocr_lang},
            {"lang": self.ocr_lang},
        ]

        last_error = None
        for kwargs in init_candidates:
            try:
                return PaddleOCR(**kwargs)
            except Exception as e:
                last_error = e

        raise RuntimeError(f"PaddleOCR 初始化失败：{last_error}")

    def _extract_ocr_lines(self, result: Any) -> List[str]:
        """
        兼容多种 PaddleOCR 返回结构，尽量提取文字。
        """
        lines: List[str] = []

        if not result:
            return lines

        # 常见结构：
        # result = [ [ [box], (text, conf) ], ... ]
        # 或 result = [[...], ...]
        def visit(node: Any):
            if node is None:
                return

            if isinstance(node, str):
                s = node.strip()
                if s:
                    lines.append(s)
                return

            if isinstance(node, dict):
                # 有些版本/封装可能会返回 dict
                for key in ("text", "rec_text", "ocr_text"):
                    val = node.get(key)
                    if isinstance(val, str) and val.strip():
                        lines.append(val.strip())
                        return
                for v in node.values():
                    visit(v)
                return

            if isinstance(node, (list, tuple)):
                # 优先识别 [bbox, (text, conf)]
                if len(node) >= 2:
                    second = node[1]
                    if isinstance(second, (list, tuple)) and len(second) >= 1:
                        text_part = second[0]
                        if isinstance(text_part, str) and text_part.strip():
                            lines.append(text_part.strip())
                            return
                    if isinstance(second, str) and second.strip():
                        lines.append(second.strip())
                        return

                for item in node:
                    visit(item)

        visit(result)

        # 去重但保持顺序
        deduped: List[str] = []
        seen = set()
        for x in lines:
            if x not in seen:
                deduped.append(x)
                seen.add(x)

        return deduped

    def _parse_image(self, path: Path) -> tuple[str, Dict[str, Any], List[str]]:
        warnings: List[str] = []
        extra: Dict[str, Any] = {
            "parser": "ocr",
        }

        if not self.enable_ocr:
            warnings.append("OCR 未启用，图片仅返回空文本")
            return "", extra, warnings

        if self._ocr is None:
            try:
                self._ocr = self._init_ocr()
            except Exception as e:
                warnings.append(f"PaddleOCR 初始化失败，图片无法 OCR：{e}")
                return "", extra, warnings

        # 关键：不要传 cls=True，避免当前版本兼容问题
        try:
            try:
                result = self._ocr.ocr(str(path))
            except TypeError:
                # 某些版本可能支持 det/rec，但不支持 cls
                result = self._ocr.ocr(str(path), det=True, rec=True)
        except Exception as e:
            warnings.append(f"OCR 执行失败：{e}")
            return "", extra, warnings

        lines = self._extract_ocr_lines(result)

        if not lines:
            warnings.append("OCR 未识别到有效文本")

        return "\n".join(lines), extra, warnings

    def _clean_text(self, text: str) -> str:
        if not text:
            return ""

        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        return text.strip()