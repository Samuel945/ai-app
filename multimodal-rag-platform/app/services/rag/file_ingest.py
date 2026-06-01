from __future__ import annotations

import os
import re
import json
from pathlib import Path
from typing import Dict, Any, Tuple

from PIL import Image, ImageOps, ImageEnhance, ImageFilter

TEXT_EXTS = {
    ".txt", ".md", ".json", ".csv", ".log", ".html", ".htm",
    ".xml", ".yaml", ".yml", ".ini", ".py", ".ts", ".js", ".jsx",
    ".tsx", ".css", ".java", ".c", ".cpp", ".h", ".hpp",
}

PDF_EXTS = {".pdf"}
DOCX_EXTS = {".docx"}
XLSX_EXTS = {".xlsx", ".xlsm", ".xltx", ".xltm"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

SUPPORTED_EXTS = TEXT_EXTS | PDF_EXTS | DOCX_EXTS | XLSX_EXTS | IMAGE_EXTS

def clean_text(text: str) -> str:
    text = str(text or "")
    text = text.replace("\x00", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()

def truncate_text(text: str, max_chars: int) -> str:
    text = clean_text(text)
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n...[已截断]"

def preview_text(text: str, max_chars: int = 4000) -> str:
    return truncate_text(text, max_chars)

def read_text_with_fallback(path: Path) -> Tuple[str, str]:
    encodings = ["utf-8", "utf-8-sig", "gbk", "cp936", "big5"]
    last_error = ""
    for enc in encodings:
        try:
            return path.read_text(encoding=enc), ""
        except Exception as e:
            last_error = f"{enc}: {e}"
    try:
        return path.read_text(encoding="utf-8", errors="ignore"), f"已使用忽略错误模式读取：{last_error}"
    except Exception as e:
        return "", f"文本读取失败：{e}"

def extract_from_pdf(path: Path) -> Tuple[str, str]:
    try:
        from pypdf import PdfReader
    except Exception as e:
        return "", f"缺少 pypdf，无法解析 PDF：{e}"

    try:
        reader = PdfReader(str(path))
        texts = []
        for page in reader.pages:
            try:
                page_text = page.extract_text() or ""
                if page_text.strip():
                    texts.append(page_text)
            except Exception:
                continue
        content = clean_text("\n\n".join(texts))
        if not content:
            return "", "PDF 解析成功，但没有提取到文本；如果是扫描版 PDF，需要 OCR。"
        return content, ""
    except Exception as e:
        return "", f"PDF 解析失败：{e}"

def extract_from_docx(path: Path) -> Tuple[str, str]:
    try:
        from docx import Document
    except Exception as e:
        return "", f"缺少 python-docx，无法解析 DOCX：{e}"

    try:
        doc = Document(str(path))
        parts = []
        for p in doc.paragraphs:
            if p.text.strip():
                parts.append(p.text)
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        content = clean_text("\n\n".join(parts))
        if not content:
            return "", "DOCX 解析成功，但没有提取到文本。"
        return content, ""
    except Exception as e:
        return "", f"DOCX 解析失败：{e}"

def extract_from_xlsx(path: Path) -> Tuple[str, str]:
    try:
        from openpyxl import load_workbook
    except Exception as e:
        return "", f"缺少 openpyxl，无法解析 Excel：{e}"

    try:
        wb = load_workbook(filename=str(path), read_only=True, data_only=True)
        parts = []
        for ws in wb.worksheets:
            parts.append(f"## Sheet: {ws.title}")
            for row in ws.iter_rows(values_only=True):
                vals = [str(v) for v in row if v is not None and str(v).strip()]
                if vals:
                    parts.append(" | ".join(vals))
        content = clean_text("\n\n".join(parts))
        if not content:
            return "", "Excel 解析成功，但没有提取到文本。"
        return content, ""
    except Exception as e:
        return "", f"Excel 解析失败：{e}"

def _preprocess_image_for_ocr(img: Image.Image) -> Image.Image:
    img = img.convert("RGB")
    img = ImageOps.grayscale(img)
    img = ImageEnhance.Contrast(img).enhance(2.0)
    img = ImageEnhance.Sharpness(img).enhance(2.0)
    # 放大有助于 OCR
    w, h = img.size
    img = img.resize((max(1, w * 2), max(1, h * 2)))
    img = img.filter(ImageFilter.SHARPEN)
    return img

def extract_from_image(path: Path) -> Tuple[str, str]:
    warnings = []

    try:
        img = Image.open(path)
    except Exception as e:
        return "", f"图片打开失败：{e}"

    ocr_lang = os.getenv("OCR_LANG", "chi_sim+eng")
    tesseract_cmd = os.getenv("TESSERACT_CMD", "").strip()

    # 1) pytesseract 优先
    try:
        import pytesseract

        if tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd

        proc = _preprocess_image_for_ocr(img)
        text = pytesseract.image_to_string(proc, lang=ocr_lang)
        text = clean_text(text)
        if text:
            return text, ""
        warnings.append("pytesseract 未识别到文本")
    except Exception as e:
        warnings.append(f"pytesseract 失败：{e}")

    # 2) easyocr 兜底
    try:
        import numpy as np
        import easyocr

        reader = easyocr.Reader(["ch_sim", "en"], gpu=False)
        proc = _preprocess_image_for_ocr(img)
        result = reader.readtext(np.array(proc), detail=0, paragraph=True)
        text = clean_text("\n".join([str(x) for x in result]))
        if text:
            return text, ""
        warnings.append("easyocr 未识别到文本")
    except Exception as e:
        warnings.append(f"easyocr 失败：{e}")

    return "", "；".join(warnings) if warnings else "OCR 未识别到文本"

def extract_text_from_file(path: str | Path) -> Dict[str, Any]:
    p = path if isinstance(path, Path) else Path(path)
    if not p.exists():
        return {
            "ok": False,
            "file_type": "missing",
            "text": "",
            "warning": f"文件不存在：{p}",
        }

    suffix = p.suffix.lower()

    if suffix in TEXT_EXTS:
        text, warn = read_text_with_fallback(p)
        return {
            "ok": True,
            "file_type": "text",
            "text": clean_text(text),
            "warning": warn,
        }

    if suffix in PDF_EXTS:
        text, warn = extract_from_pdf(p)
        return {
            "ok": bool(text),
            "file_type": "pdf",
            "text": text,
            "warning": warn,
        }

    if suffix in DOCX_EXTS:
        text, warn = extract_from_docx(p)
        return {
            "ok": bool(text),
            "file_type": "docx",
            "text": text,
            "warning": warn,
        }

    if suffix in XLSX_EXTS:
        text, warn = extract_from_xlsx(p)
        return {
            "ok": bool(text),
            "file_type": "xlsx",
            "text": text,
            "warning": warn,
        }

    if suffix in IMAGE_EXTS:
        text, warn = extract_from_image(p)
        return {
            "ok": bool(text),
            "file_type": "image",
            "text": text,
            "warning": warn,
        }

    return {
        "ok": False,
        "file_type": "unsupported",
        "text": "",
        "warning": f"暂不支持的文件类型：{suffix}",
    }