import argparse
import json
import os
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prompt', required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--workdir', required=True)
    parser.add_argument('--result-json', required=True)
    parser.add_argument('--project-root', required=True)
    args = parser.parse_args()

    data = {
        "ok": True,
        "message": "vision stub executed",
        "prompt": args.prompt,
        "run_id": args.run_id,
        "workdir": args.workdir,
        "project_root": args.project_root,
        "python_path": os.getenv("PYTHON_PATH"),
    }

    Path(args.result_json).write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding='utf-8'
    )

    print(json.dumps(data, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()