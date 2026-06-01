import sys
from pathlib import Path

# 把项目根目录加入 Python 搜索路径
ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from app.services.parser.document_parser import DocumentParser

def main():
    if len(sys.argv) < 2:
        print("用法: python scripts/test_parser.py <文件路径>")
        sys.exit(1)

    file_path = sys.argv[1]
    parser = DocumentParser(enable_ocr=True)

    result = parser.parse(file_path)

    print("\n===== 解析结果 =====")
    print(f"source_name: {result.source_name}")
    print(f"source_type: {result.source_type}")
    print(f"success: {result.success}")
    print(f"warnings: {result.warnings}")
    print(f"metadata: {result.metadata}")
    print("\n===== 文本预览 =====")
    print(result.text[:2000])

    out_dir = Path("data/parsed")
    saved_path = parser.save_parsed_json(result, str(out_dir))
    print(f"\n已保存解析结果: {saved_path}")

if __name__ == "__main__":
    main()