from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

# =========================
# 0. 先修复项目根目录导入
# =========================
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.services.chunking.text_chunker import TextChunker

def load_json(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def find_parsed_files(input_dir: Path) -> List[Path]:
    """
    默认读取解析后的 JSON 文件。
    你可以把 parsed 结果统一放在 data/parsed/ 下。
    """
    if not input_dir.exists():
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    files = [p for p in input_dir.rglob("*.json") if p.is_file()]
    files.sort()
    return files

def write_jsonl(path: Path, records: List[Dict[str, Any]]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for item in records:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

def main():
    parser = argparse.ArgumentParser(description="文档切块与入库")
    parser.add_argument("--input_dir", type=str, default="data/parsed", help="解析结果目录")
    parser.add_argument("--output_dir", type=str, default="data/chunks", help="chunk 输出目录")
    parser.add_argument("--max_chars", type=int, default=800, help="单块最大字符数")
    parser.add_argument("--overlap_chars", type=int, default=120, help="块重叠字符数")
    parser.add_argument("--min_chunk_chars", type=int, default=120, help="最小块长度")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    chunker = TextChunker(
        max_chars=args.max_chars,
        overlap_chars=args.overlap_chars,
        min_chunk_chars=args.min_chunk_chars,
    )

    parsed_files = find_parsed_files(input_dir)
    if not parsed_files:
        raise RuntimeError(f"没有找到解析结果 JSON: {input_dir}")

    all_chunk_records: List[Dict[str, Any]] = []
    source_stats: List[Dict[str, Any]] = []

    total_docs = 0
    total_chunks = 0
    skipped_docs = 0

    for fp in parsed_files:
        try:
            data = load_json(fp)
        except Exception as e:
            print(f"[跳过] 读取失败: {fp} -> {e}")
            skipped_docs += 1
            continue

        if not data.get("success", True):
            print(f"[跳过] 解析失败文档: {fp.name}")
            skipped_docs += 1
            continue

        records = chunker.chunk_parsed_document(data)
        chunk_dicts = [r.model_dump() for r in records]

        all_chunk_records.extend(chunk_dicts)
        total_docs += 1
        total_chunks += len(chunk_dicts)

        source_stats.append({
            "source_name": data.get("source_name", fp.stem),
            "source_path": data.get("source_path", str(fp)),
            "source_type": data.get("source_type", "unknown"),
            "chunk_count": len(chunk_dicts),
            "warnings_count": len(data.get("warnings", []) or []),
            "text_length": len(data.get("text", "") or ""),
        })

        print(f"[OK] {fp.name} -> {len(chunk_dicts)} chunks")

    chunks_jsonl = output_dir / "chunks.jsonl"
    manifest_json = output_dir / "manifest.json"

    write_jsonl(chunks_jsonl, all_chunk_records)

    manifest = {
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "total_docs": total_docs,
        "total_chunks": total_chunks,
        "skipped_docs": skipped_docs,
        "chunk_config": {
            "max_chars": args.max_chars,
            "overlap_chars": args.overlap_chars,
            "min_chunk_chars": args.min_chunk_chars,
        },
        "sources": source_stats,
        "chunk_file": str(chunks_jsonl),
    }

    with open(manifest_json, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print("\n===== 第 8 步完成 =====")
    print(f"文档数: {total_docs}")
    print(f"chunk 数: {total_chunks}")
    print(f"跳过文档: {skipped_docs}")
    print(f"chunk 文件: {chunks_jsonl}")
    print(f"manifest 文件: {manifest_json}")

if __name__ == "__main__":
    main()