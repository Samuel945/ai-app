#!/usr/bin/env python3
import os
import json
import mimetypes
from pathlib import Path
from typing import Optional, Any, Dict, List
from urllib.parse import quote, unquote

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

# =========================
# 1. 基础配置
# =========================
BASE_DIR = Path(os.getenv("VISION_BRIDGE_BASE_DIR", r"E:\defect_project\gui_runs"))
HOST = os.getenv("VISION_BRIDGE_HOST", "0.0.0.0")
PORT = int(os.getenv("VISION_BRIDGE_PORT", "8765"))

app = FastAPI(title="Vision Bridge Server", version="2.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

try:
    from agent_brain import build_agent_response
except Exception:
    build_agent_response = None

# =========================
# 2. 工具函数
# =========================
def read_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(str(path))
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def read_json_if_exists(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            return read_json(path)
    except Exception:
        pass
    return {}

def read_text(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(str(path))
    return path.read_text(encoding="utf-8")

def read_text_if_exists(path: Path) -> str:
    try:
        if path.exists():
            return read_text(path)
    except Exception:
        pass
    return ""

def list_dir_files(dir_path: Path, suffix: Optional[str] = None) -> List[Path]:
    if not dir_path.exists():
        return []
    files = []
    for p in sorted(dir_path.iterdir()):
        if p.is_file():
            if suffix is None or p.suffix.lower() == suffix.lower():
                files.append(p)
    return files

def latest_json_path() -> Path:
    return BASE_DIR / "latest.json"

def get_latest_run_info() -> Dict[str, Any]:
    lj = latest_json_path()
    if lj.exists():
        try:
            return read_json(lj)
        except Exception:
            pass

    if not BASE_DIR.exists():
        raise FileNotFoundError(f"运行根目录不存在: {BASE_DIR}")

    candidates = [p for p in BASE_DIR.iterdir() if p.is_dir()]
    if not candidates:
        raise FileNotFoundError(f"run_root 下没有运行目录: {BASE_DIR}")

    candidates = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)
    latest_run = candidates[0]
    return {
        "latest_run_id": latest_run.name,
        "latest_run_dir": str(latest_run),
        "updated_at": None,
    }

def resolve_run_dir(run_id: str) -> Path:
    run_dir = BASE_DIR / run_id
    if not run_dir.exists():
        raise FileNotFoundError(f"run_dir 不存在: {run_dir}")
    return run_dir

# ---- 兼容旧/新结构 ----
def current_index_path(run_dir: Path) -> Path:
    return run_dir / "current.json"

def bundle_candidates(run_dir: Path) -> List[Path]:
    return [
        run_dir / "analytics" / "agent_analysis_bundle.json",
        run_dir / "agent" / "agent_result.json",
    ]

def summary_json_candidates(run_dir: Path) -> List[Path]:
    return [
        run_dir / "analytics" / "analysis_report.json",
        run_dir / "agent" / "agent_result.json",
    ]

def report_md_candidates(run_dir: Path) -> List[Path]:
    return [
        run_dir / "analytics" / "analysis_report.md",
        run_dir / "human" / "human_report.md",
    ]

def charts_dirs(run_dir: Path) -> List[Path]:
    return [
        run_dir / "analytics" / "charts",
        run_dir / "human" / "summary_vis",
        run_dir / "agent" / "summary_vis",
    ]

def agent_result_json_path(run_dir: Path) -> Path:
    return run_dir / "agent" / "agent_result.json"

def first_existing_json(paths: List[Path]) -> Dict[str, Any]:
    for p in paths:
        if p.exists():
            data = read_json_if_exists(p)
            if data:
                return data
    return {}

def first_existing_text(paths: List[Path]) -> str:
    for p in paths:
        if p.exists():
            text = read_text_if_exists(p)
            if text:
                return text
    return ""

def count_result_distribution(results: List[Dict[str, Any]]) -> Dict[str, int]:
    dist: Dict[str, int] = {}
    for r in results or []:
        key = str(r.get("final_result", "UNKNOWN"))
        dist[key] = dist.get(key, 0) + 1
    return dist

def normalize_summary_from_any(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    尽量把不同来源的数据整理成统一 summary。
    """
    if not isinstance(data, dict):
        return {}

    # 已经有 summary 字段
    if isinstance(data.get("summary"), dict):
        return data["summary"]

    # agent_result.json 结构：{summary: {...}, results: [...]}
    if "results" in data or "ok_count" in data or "ng_count" in data:
        summary = dict(data.get("summary", {})) if isinstance(data.get("summary"), dict) else {}
        if not summary:
            results = data.get("results", [])
            if isinstance(results, list):
                summary["total"] = len(results)
                summary["result_distribution"] = count_result_distribution(results)

                ok_count = 0
                ng_count = 0
                fail_count = 0
                for r in results:
                    fr = str(r.get("final_result", "")).upper()
                    if fr == "OK":
                        ok_count += 1
                    elif fr == "NG":
                        ng_count += 1
                    elif fr == "FAIL":
                        fail_count += 1

                summary["ok_count"] = ok_count
                summary["ng_count"] = ng_count
                summary["fail_count"] = fail_count
        return summary

    # 其他情况直接返回本体
    return data

def collect_charts_from_dir(run_id: str, run_dir: Path, src_dir: Path, src_name: str) -> List[Dict[str, Any]]:
    items = []
    if not src_dir.exists():
        return items

    for p in list_dir_files(src_dir):
        if p.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
            continue
        rel_path = str(p.relative_to(run_dir)).replace("\\", "/")
        items.append({
            "name": p.name,
            "rel_path": rel_path,
            "file_url": f"/run/{quote(run_id)}/file?rel_path={quote(rel_path)}",
            "source": src_name,
            "size": p.stat().st_size,
        })
    return items

def build_run_pack(run_id: str) -> Dict[str, Any]:
    run_dir = resolve_run_dir(run_id)

    current = read_json_if_exists(current_index_path(run_dir))
    bundle = first_existing_json(bundle_candidates(run_dir))
    summary_raw = first_existing_json(summary_json_candidates(run_dir))
    summary = normalize_summary_from_any(summary_raw)

    # 如果 summary 还是空，尝试从 bundle/current 兜底
    if not summary and isinstance(bundle, dict):
        summary = normalize_summary_from_any(bundle)
    if not summary and isinstance(current, dict):
        summary = normalize_summary_from_any(current)

    report_md = first_existing_text(report_md_candidates(run_dir))

    charts: List[Dict[str, Any]] = []
    for d, src_name in [
        (run_dir / "analytics" / "charts", "analytics/charts"),
        (run_dir / "human" / "summary_vis", "human/summary_vis"),
        (run_dir / "agent" / "summary_vis", "agent/summary_vis"),
    ]:
        charts.extend(collect_charts_from_dir(run_id, run_dir, d, src_name))

    agent_result = read_json_if_exists(agent_result_json_path(run_dir))

    return {
        "run_id": run_id,
        "run_dir": str(run_dir),
        "current": current,
        "bundle": bundle if bundle else agent_result,
        "summary": summary,
        "report_md": report_md,
        "charts": charts,
        "agent_result": agent_result,
        "summary_source": (
            "analytics/analysis_report.json" if (run_dir / "analytics" / "analysis_report.json").exists()
            else "agent/agent_result.json" if (run_dir / "agent" / "agent_result.json").exists()
            else "current.json" if current else "empty"
        ),
    }

def normalize_rel_path(rel_path: str) -> Path:
    rel = Path(unquote(rel_path))
    if rel.is_absolute():
        raise HTTPException(status_code=400, detail="rel_path 不能是绝对路径")
    if ".." in rel.parts:
        raise HTTPException(status_code=400, detail="rel_path 不能包含 ..")
    return rel

def resolve_safe_file(run_id: str, rel_path: str) -> Path:
    run_dir = resolve_run_dir(run_id).resolve()
    rel = normalize_rel_path(rel_path)
    full_path = (run_dir / rel).resolve()

    if full_path == run_dir:
        raise HTTPException(status_code=400, detail="非法文件路径")
    if run_dir not in full_path.parents:
        raise HTTPException(status_code=400, detail="非法文件路径")
    if not full_path.exists():
        raise FileNotFoundError(str(full_path))
    return full_path

# =========================
# 3. 请求体
# =========================
class AskRequest(BaseModel):
    question: str
    run_id: Optional[str] = None
    top_n: int = 20

# =========================
# 4. 接口
# =========================
@app.get("/")
def root():
    return {"ok": True, "message": "Vision Bridge Server is running"}

@app.get("/health")
def health():
    return {"ok": True, "service": "vision_bridge", "base_dir": str(BASE_DIR)}

@app.get("/latest")
def latest():
    try:
        info = get_latest_run_info()
        return {"ok": True, **info}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/runs")
def runs():
    if not BASE_DIR.exists():
        raise HTTPException(status_code=404, detail=f"运行根目录不存在: {BASE_DIR}")

    run_dirs = [p for p in BASE_DIR.iterdir() if p.is_dir()]
    run_dirs = sorted(run_dirs, key=lambda p: p.stat().st_mtime, reverse=True)

    data = []
    for p in run_dirs:
        data.append({
            "run_id": p.name,
            "run_dir": str(p),
            "has_current_json": (p / "current.json").exists(),
            "has_bundle": any(c.exists() for c in bundle_candidates(p)),
            "has_report_json": any(c.exists() for c in summary_json_candidates(p)),
            "has_report_md": any(c.exists() for c in report_md_candidates(p)),
            "has_charts": any(c.exists() for c in charts_dirs(p)),
        })

    return {"ok": True, "count": len(data), "runs": data}

@app.get("/run/{run_id}/current")
def run_current(run_id: str):
    try:
        run_dir = resolve_run_dir(run_id)
        path = current_index_path(run_dir)
        if not path.exists():
            return {"ok": True, "run_id": run_id, "current": {}, "source": "missing"}
        return {"ok": True, "run_id": run_id, "current": read_json(path), "source": "current.json"}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/run/{run_id}/bundle")
def run_bundle(run_id: str):
    try:
        pack = build_run_pack(run_id)
        return {"ok": True, "run_id": run_id, "bundle": pack["bundle"], "source": pack["summary_source"]}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/run/{run_id}/summary")
def run_summary(run_id: str):
    try:
        pack = build_run_pack(run_id)
        return {
            "ok": True,
            "run_id": run_id,
            "source": pack["summary_source"],
            "summary": pack["summary"],
            "current": pack["current"],
        }
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/run/{run_id}/report_md")
def run_report_md(run_id: str):
    try:
        pack = build_run_pack(run_id)
        return {
            "ok": True,
            "run_id": run_id,
            "report_md_path": "",
            "source": "analytics/analysis_report.md or human/human_report.md",
            "content": pack["report_md"],
        }
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/run/{run_id}/charts")
def run_charts(run_id: str):
    try:
        pack = build_run_pack(run_id)
        return {
            "ok": True,
            "run_id": run_id,
            "count": len(pack["charts"]),
            "charts": pack["charts"],
        }
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/run/{run_id}/files")
def run_files(run_id: str):
    try:
        run_dir = resolve_run_dir(run_id)
        files = {
            "current_json": str(current_index_path(run_dir)),
            "agent_result_json": str(agent_result_json_path(run_dir)),
            "bundle_json": str(bundle_candidates(run_dir)[0]),
            "analysis_report_json": str(summary_json_candidates(run_dir)[0]),
            "analysis_report_md": str(report_md_candidates(run_dir)[0]),
            "human_report_md": str(run_dir / "human" / "human_report.md"),
            "charts_dirs": [str(p) for p in charts_dirs(run_dir)],
        }
        return {"ok": True, "run_id": run_id, "files": files}
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.get("/run/{run_id}/file")
def run_file(
    run_id: str,
    rel_path: str = Query(..., description="相对于 run_dir 的相对路径，例如 human/summary_vis/xxx.jpg"),
):
    try:
        path = resolve_safe_file(run_id, rel_path)
        mime_type, _ = mimetypes.guess_type(str(path))
        mime_type = mime_type or "application/octet-stream"
        return FileResponse(
            path=str(path),
            media_type=mime_type,
            filename=path.name,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

@app.post("/ask")
def ask(req: AskRequest):
    try:
        if req.run_id and req.run_id.strip():
            run_id = req.run_id.strip()
        else:
            latest = get_latest_run_info()
            run_id = latest["latest_run_id"]

        pack = build_run_pack(run_id)

        answer_pack = {
            "run_id": run_id,
            "run_dir": pack["run_dir"],
            "question": req.question,
            "current": pack["current"],
            "summary": pack["summary"],
            "bundle": pack["bundle"],
            "charts": pack["charts"],
            "report_md_path": "",
            "report_md_content": pack["report_md"],
        }

        if callable(build_agent_response):
            analysis = build_agent_response(answer_pack)
        else:
            analysis = {
                "title": "分析不可用",
                "summary_text": "agent_brain.py 未加载成功。",
                "answer_text": "当前桥梁可返回结构化数据，但中文分析器未启用。",
            }

        return {
            "ok": True,
            "data": answer_pack,
            "analysis": analysis,
            "answer": analysis.get("answer_text", ""),
            "summary_text": analysis.get("summary_text", ""),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# =========================
# 6. 知识图谱（KuzuDB 图数据库，数据存 E:\defect_project\kg_data）
# =========================
try:
    import kg_server as _kg
except Exception as _kg_err:
    print(f"[kg] kg_server 加载失败: {_kg_err}")
    _kg = None

class KgQueryRequest(BaseModel):
    question: str
    top_n: int = 20

class KgFactRequest(BaseModel):
    content: str
    category: str = "general"
    run_id: Optional[str] = ""

class KgIngestRequest(BaseModel):
    run_id: Optional[str] = None
    max_runs: int = 5

@app.get("/kg/stats")
def kg_stats():
    if _kg is None:
        raise HTTPException(status_code=500, detail="kg_server 未加载")
    try:
        return _kg.get_backend().stats()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/kg/graph")
def kg_graph(limit: int = Query(300, ge=10, le=2000)):
    if _kg is None:
        raise HTTPException(status_code=500, detail="kg_server 未加载")
    try:
        return _kg.get_backend().graph_export(limit=limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/kg/query")
def kg_query(req: KgQueryRequest):
    if _kg is None:
        raise HTTPException(status_code=500, detail="kg_server 未加载")
    try:
        return _kg.get_backend().query(req.question, top_n=req.top_n)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/kg/fact")
def kg_fact(req: KgFactRequest):
    if _kg is None:
        raise HTTPException(status_code=500, detail="kg_server 未加载")
    try:
        run_id = (req.run_id or "").strip()
        if not run_id:
            try:
                run_id = get_latest_run_info()["latest_run_id"]
            except Exception:
                run_id = ""
        return _kg.get_backend().add_fact(req.content, req.category, run_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/kg/ingest")
def kg_ingest(req: KgIngestRequest):
    if _kg is None:
        raise HTTPException(status_code=500, detail="kg_server 未加载")
    try:
        if req.run_id and req.run_id.strip():
            run_dir = resolve_run_dir(req.run_id.strip())
            return {"ok": True, "ingested": [_kg.get_backend().ingest_run(req.run_id.strip(), run_dir)]}
        return _kg.ingest_latest_run(BASE_DIR, max_runs=req.max_runs)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# =========================
# 5. 启动入口
# =========================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT)