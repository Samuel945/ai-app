#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
console_server.py — 视觉 + Agent 一体化管理控制台（端口 8080）

职责:
1. 托管 Web 控制台前端（console_static/index.html）
2. 反向代理: 视觉 Bridge(8765) 与 Agent 服务(WSL 8766)
3. Agent 看门狗: WSL 空闲关机导致 Agent 掉线时自动拉起
4. 环境自检与自动修复: 依赖缺失时自动 pip/npm 安装
"""
import json
import os
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import uvicorn

# =========================
# 配置
# =========================
BASE_DIR = Path(r"E:\defect_project")
STATIC_DIR = BASE_DIR / "console_static"
VENV_PYTHON = BASE_DIR / ".venv_win" / "Scripts" / "python.exe"
GUI_APP = BASE_DIR / "11_gui_vision_app.py"

VISION_BRIDGE = os.getenv("VISION_BRIDGE_URL", "http://127.0.0.1:8765")
AGENT_BASE = os.getenv("AGENT_CONSOLE_URL", "http://127.0.0.1:8766")
CONSOLE_HOST = "0.0.0.0"
CONSOLE_PORT = int(os.getenv("CONSOLE_PORT", "8080"))

WSL_DISTRO = os.getenv("WSL_DISTRO_NAME", "Ubuntu")
WSL_PROJECT = "~/projects/kode-agent-sdk"

# ---- RAG 服务（知枢 KnowHub）----
RAG_BASE = os.getenv("RAG_API_URL", "http://127.0.0.1:8000")
RAG_DIR = Path(os.getenv("RAG_PROJECT_DIR", r"E:\projects\multimodal-rag-platform"))
RAG_PYTHON = RAG_DIR / ".venv" / "Scripts" / "python.exe"
RAG_ENV_FILE = RAG_DIR / ".env"

# ---- Agent 侧 LLM 配置（WSL .env）----
AGENT_ENV_PATH = Path(
    r"\\wsl.localhost\Ubuntu\home\zhangming\projects\kode-agent-sdk\.env"
)

# ---- 巡检 / 预警 / 反馈 / 导出 ----
REPORTS_DIR = BASE_DIR / "reports"
DATA_DIR = BASE_DIR / "data"
FEEDBACK_FILE = DATA_DIR / "feedback.jsonl"
ALERTS_FILE = DATA_DIR / "alerts.jsonl"
ALERTS_CONFIG_FILE = DATA_DIR / "alerts_config.json"
LLM_PROFILES_FILE = DATA_DIR / "api_profiles.json"
INSPECTION_STATE_FILE = DATA_DIR / "inspection_state.json"
INSPECTION_HOUR = int(os.getenv("INSPECTION_HOUR", "9"))

DEFAULT_ALERT_CONFIG = {"run_ng_rate": 0.5, "roi_ng_rate": 0.3, "enabled": True}

CORE_PY_DEPS = ["fastapi", "uvicorn", "pydantic", "cv2", "numpy", "ultralytics", "matplotlib", "PIL", "kuzu", "httpx"]

app = FastAPI(title="Vision+Agent Console", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

client = httpx.Client(timeout=300)


# =========================
# Agent 看门狗
# =========================
class AgentWatchdog:
    def __init__(self) -> None:
        self._last_restart = 0.0
        self._restart_count = 0
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None

    def agent_alive(self) -> bool:
        try:
            r = client.get(f"{AGENT_BASE}/health", timeout=5)
            return r.status_code == 200
        except Exception:
            return False

    def service_active(self) -> bool:
        """查询 WSL 内 systemd 服务状态：active 说明服务活着（可能正在启动，勿重启）"""
        try:
            out = subprocess.run(
                ["wsl", "-d", WSL_DISTRO, "--", "systemctl", "is-active", "agent-console"],
                capture_output=True, text=True, timeout=30,
            )
            return out.stdout.strip() == "active"
        except Exception:
            return False

    def restart_agent(self, force: bool = False) -> Dict[str, Any]:
        with self._lock:
            now = time.time()
            # 冷却 90s，避免把"正在启动"误判成掉线而反复重启
            if not force and now - self._last_restart < 90:
                return {"ok": False, "skipped": True, "reason": "冷却期内，跳过重启"}
            self._last_restart = now
            self._restart_count += 1

        # 通过 WSL 内 systemd 服务拉起（开机自启、崩溃自启）
        try:
            subprocess.Popen(
                ["wsl", "-d", WSL_DISTRO, "-u", "root", "--", "systemctl", "restart", "agent-console"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return {"ok": True, "action": "systemctl restart agent-console", "restart_count": self._restart_count}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def ensure_alive(self, wait_seconds: int = 60) -> bool:
        """等待 Agent 就绪；服务处于 active 时只等待不重启（ts-node 启动需 12~15s）"""
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            if self.agent_alive():
                return True
            # 服务进程活着（systemd active）→ 说明正在启动，不重启，继续等
            if self.service_active():
                time.sleep(3)
                continue
            # 服务真的挂了才重启
            self.restart_agent()
            time.sleep(8)
        return self.agent_alive()


watchdog = AgentWatchdog()


def watchdog_loop() -> None:
    while True:
        try:
            if not watchdog.agent_alive():
                # systemd active = 服务在启动中，只等待不重启
                if not watchdog.service_active():
                    watchdog.restart_agent()
                    time.sleep(20)
        except Exception:
            pass
        time.sleep(25)


def keepalive_loop() -> None:
    """
    WSL 空闲心跳：本机 WSL 空闲约 15 秒会自动关机（systemd 服务不阻止）。
    每 8 秒执行一次极短的 wsl 命令，既重置空闲计时器，又能在 VM 意外
    关闭后自动将其拉起（systemd 会随之自启 agent-console 服务）。
    """
    while True:
        try:
            subprocess.run(
                ["wsl", "-d", WSL_DISTRO, "--", "bash", "-c", "true"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception:
            pass
        time.sleep(8)


# ---- RAG 看门狗：RAG 服务掉线自动拉起 ----
_rag_state = {"last_start": 0.0, "starts": 0}


def rag_alive() -> bool:
    try:
        r = client.get(f"{RAG_BASE}/health", timeout=5)
        return r.status_code == 200
    except Exception:
        return False


def start_rag_service(force: bool = False) -> Dict[str, Any]:
    now = time.time()
    if not force and now - _rag_state["last_start"] < 180:
        return {"ok": False, "skipped": True, "reason": "冷却期内，跳过启动"}
    if not RAG_PYTHON.exists():
        return {"ok": False, "error": f"RAG venv 不存在: {RAG_PYTHON}"}
    _rag_state["last_start"] = now
    _rag_state["starts"] += 1
    try:
        subprocess.Popen(
            [str(RAG_PYTHON), "-m", "uvicorn", "app.main:app",
             "--host", "0.0.0.0", "--port", "8000"],
            cwd=str(RAG_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return {"ok": True, "action": "uvicorn app.main:app :8000"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def rag_loop() -> None:
    while True:
        try:
            if not rag_alive():
                start_rag_service()
                time.sleep(45)  # 给嵌入/重排模型加载留时间
        except Exception:
            pass
        time.sleep(30)


@app.on_event("startup")
def on_startup() -> None:
    threading.Thread(target=watchdog_loop, daemon=True).start()
    threading.Thread(target=keepalive_loop, daemon=True).start()
    threading.Thread(target=rag_loop, daemon=True).start()
    threading.Thread(target=inspection_loop, daemon=True).start()


# =========================
# 基础代理
# =========================
async def proxy(request: Request, base: str, path: str) -> JSONResponse:
    url = f"{base}{path}"
    if request.method == "GET":
        r = await asyncio_client_get(url, dict(request.query_params))
    else:
        body = await request.body()
        r = await asyncio_client_post(url, body, request.headers.get("content-type"))
    return JSONResponse(status_code=r.status_code, content=r.json() if _is_json(r) else {"raw": r.text})


def _is_json(r) -> bool:
    try:
        r.json()
        return True
    except Exception:
        return False


import httpx as _httpx

async def asyncio_client_get(url: str, params: Dict[str, Any]):
    async with _httpx.AsyncClient(timeout=120) as c:
        return await c.get(url, params=params)

async def asyncio_client_post(url: str, body: bytes, content_type: Optional[str]):
    headers = {"Content-Type": content_type or "application/json"}
    async with _httpx.AsyncClient(timeout=300) as c:
        return await c.post(url, content=body, headers=headers)


# =========================
# 请求体
# =========================
class AskRequest(BaseModel):
    question: str


# =========================
# 页面与静态资源
# =========================
@app.get("/")
def index():
    f = STATIC_DIR / "index.html"
    if not f.exists():
        raise HTTPException(status_code=404, detail=f"找不到前端页面: {f}")
    return FileResponse(str(f), media_type="text/html")


@app.get("/static/{name}")
def static_file(name: str):
    f = STATIC_DIR / name
    if not f.exists() or ".." in name:
        raise HTTPException(status_code=404, detail="not found")
    media = "application/javascript" if name.endswith(".js") else (
        "text/css" if name.endswith(".css") else "application/octet-stream"
    )
    return FileResponse(str(f), media_type=media)


# =========================
# 系统状态 / 环境自检
# =========================
@app.get("/api/health")
def console_health():
    vision_ok = False
    agent_ok = watchdog.agent_alive()
    try:
        r = client.get(f"{VISION_BRIDGE}/health", timeout=5)
        vision_ok = r.status_code == 200
    except Exception:
        pass
    return {
        "ok": True,
        "console": True,
        "vision_bridge": vision_ok,
        "agent": agent_ok,
        "rag": rag_alive(),
        "agent_restart_count": watchdog._restart_count,
    }


@app.get("/api/system/env_check")
def env_check():
    checks: Dict[str, Any] = {}

    checks["e_drive"] = {"ok": BASE_DIR.exists(), "detail": str(BASE_DIR)}

    py_ok = VENV_PYTHON.exists()
    checks["venv_python"] = {"ok": py_ok, "detail": str(VENV_PYTHON)}

    if py_ok:
        missing = []
        for mod in CORE_PY_DEPS:
            code = f"import importlib.util as u; print('' if u.find_spec('{mod}') else '{mod}')"
            try:
                out = subprocess.run([str(VENV_PYTHON), "-c", code], capture_output=True, text=True, timeout=60)
                if out.stdout.strip():
                    missing.append(out.stdout.strip())
            except Exception:
                missing.append(mod)
        checks["py_deps"] = {"ok": not missing, "missing": missing}

    weights = BASE_DIR / "yolov8n-cls.pt"
    weights2 = BASE_DIR / "yolo26n.pt"
    checks["model_weights"] = {"ok": weights.exists() and weights2.exists(),
                               "detail": f"yolov8n-cls.pt={'OK' if weights.exists() else '缺失'}, yolo26n.pt={'OK' if weights2.exists() else '缺失'}"}

    # WSL node 检查
    try:
        out = subprocess.run(["wsl", "-d", WSL_DISTRO, "--", "bash", "-lc", "node -v"], capture_output=True, text=True, timeout=60)
        node_ok = out.returncode == 0
        checks["wsl_node"] = {"ok": node_ok, "detail": out.stdout.strip() or out.stderr.strip()}
    except Exception as e:
        checks["wsl_node"] = {"ok": False, "detail": str(e)}

    try:
        out = subprocess.run(
            ["wsl", "-d", WSL_DISTRO, "--", "bash", "-lc",
             f"cd {WSL_PROJECT} && ls node_modules/@shareai-lab/kode-sdk/package.json >/dev/null 2>&1 && echo OK || echo MISSING"],
            capture_output=True, text=True, timeout=90)
        deps_ok = "OK" in out.stdout
        checks["agent_deps"] = {"ok": deps_ok, "detail": "kode-sdk 已安装" if deps_ok else "node_modules 缺失"}
    except Exception as e:
        checks["agent_deps"] = {"ok": False, "detail": str(e)}

    checks["static_ui"] = {"ok": (STATIC_DIR / "index.html").exists(), "detail": str(STATIC_DIR / "index.html")}
    checks["kg_data"] = {"ok": (BASE_DIR / "kg_data").exists(), "detail": str(BASE_DIR / "kg_data")}

    all_ok = all(v.get("ok") for v in checks.values())
    return {"ok": all_ok, "checks": checks}


@app.post("/api/system/env_fix")
def env_fix():
    results: Dict[str, Any] = {}

    # 1) Python 依赖修复
    out = subprocess.run(
        [str(VENV_PYTHON), "-c",
         "import importlib.util as u,sys; mods=['fastapi','uvicorn','pydantic','cv2','numpy','ultralytics','matplotlib','PIL','kuzu','httpx']; "
         "print(' '.join(m for m in mods if not u.find_spec(m)))"],
        capture_output=True, text=True, timeout=120)
    missing = out.stdout.strip().split()
    name_map = {"cv2": "opencv-python", "PIL": "pillow"}
    if missing:
        pkgs = [name_map.get(m, m) for m in missing]
        r = subprocess.run([str(VENV_PYTHON), "-m", "pip", "install", *pkgs, "--quiet", "--disable-pip-version-check"],
                           capture_output=True, text=True, timeout=1800)
        results["pip_install"] = {"packages": pkgs, "ok": r.returncode == 0, "detail": (r.stdout + r.stderr)[-500:]}
    else:
        results["pip_install"] = {"ok": True, "detail": "全部已安装"}

    # 2) Agent npm 依赖修复
    r = subprocess.run(
        ["wsl", "-d", WSL_DISTRO, "--", "bash", "-lc",
         f"cd {WSL_PROJECT} && ls node_modules/@shareai-lab/kode-sdk/package.json >/dev/null 2>&1 && echo OK || npm install --no-audit --no-fund 2>&1 | tail -3"],
        capture_output=True, text=True, timeout=1800)
    results["npm_install"] = {"ok": ("OK" in r.stdout) or (r.returncode == 0), "detail": (r.stdout + r.stderr)[-500:]}

    # 3) 拉起 Agent 服务
    results["agent_restart"] = watchdog.restart_agent(force=True)

    return {"ok": True, "results": results}


@app.post("/api/vision/open_gui")
def open_gui():
    if not GUI_APP.exists():
        raise HTTPException(status_code=404, detail=f"GUI 脚本不存在: {GUI_APP}")
    try:
        pythonw = VENV_PYTHON.parent / "pythonw.exe"
        exe = str(pythonw) if pythonw.exists() else str(VENV_PYTHON)
        subprocess.Popen([exe, str(GUI_APP)], cwd=str(BASE_DIR), start_new_session=True)
        return {"ok": True, "detail": "视觉检测 GUI 已启动（桌面窗口）"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# =========================
# Agent 代理
# =========================
@app.get("/api/agent/health")
def agent_health():
    alive = watchdog.agent_alive()
    if not alive:
        watchdog.restart_agent()
    return {"ok": alive}


@app.get("/api/agent/status")
def agent_status():
    try:
        r = client.get(f"{AGENT_BASE}/agent/status", timeout=20)
        return r.json()
    except Exception as e:
        watchdog.restart_agent()
        return {"ok": False, "error": f"Agent 服务不可用（看门狗已尝试拉起）: {e}"}


@app.post("/api/agent/ask")
def agent_ask(req: AskRequest):
    ok = watchdog.ensure_alive(wait_seconds=40)
    if not ok:
        return {"ok": False, "error": "Agent 服务无法启动，请检查 WSL 与 node 环境（可用『环境修复』按钮）"}
    try:
        r = client.post(f"{AGENT_BASE}/agent/ask", json={"question": req.question}, timeout=600)
        return r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}


# =========================
# 视觉 Bridge 代理
# =========================
@app.get("/api/vision/{path:path}")
def vision_proxy_get(path: str, request: Request):
    url = f"{VISION_BRIDGE}/{path}"
    try:
        r = client.get(url, params=dict(request.query_params), timeout=60)
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(status_code=r.status_code, content={"raw": r.text})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"视觉 Bridge 不可用: {e}")


@app.post("/api/vision/{path:path}")
async def vision_proxy_post(path: str, request: Request):
    url = f"{VISION_BRIDGE}/{path}"
    body = await request.body()
    try:
        r = await asyncio_client_post(url, body, request.headers.get("content-type"))
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(status_code=r.status_code, content={"raw": r.text})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"视觉 Bridge 不可用: {e}")


# =========================
# 知识图谱代理（KG 服务在视觉 Bridge :8765 内）
# =========================
@app.get("/api/kg/{path:path}")
def kg_proxy_get(path: str, request: Request):
    url = f"{VISION_BRIDGE}/kg/{path}"
    try:
        r = client.get(url, params=dict(request.query_params), timeout=60)
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(status_code=r.status_code, content={"raw": r.text})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"视觉 Bridge 不可用: {e}")


@app.post("/api/kg/{path:path}")
async def kg_proxy_post(path: str, request: Request):
    url = f"{VISION_BRIDGE}/kg/{path}"
    body = await request.body()
    try:
        r = await asyncio_client_post(url, body, request.headers.get("content-type"))
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(status_code=r.status_code, content={"raw": r.text})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"视觉 Bridge 不可用: {e}")


# =========================
# RAG 代理（知枢 KnowHub :8000）
# =========================
def _rag_upstream_url(path: str) -> str:
    """控制台 /api/rag/<path> → RAG 服务真实路由：
    health → /health；admin/* 与 kg/* 为顶层路由；其余补全为 /rag/<path>"""
    if path.startswith("health") or path.startswith("admin/") or path.startswith("kg/"):
        return f"{RAG_BASE}/{path}"
    return f"{RAG_BASE}/rag/{path}"


@app.get("/api/rag/{path:path}")
def rag_proxy_get(path: str, request: Request):
    url = _rag_upstream_url(path)
    try:
        r = client.get(url, params=dict(request.query_params), timeout=120)
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(status_code=r.status_code, content={"raw": r.text})
    except Exception as e:
        return JSONResponse(status_code=502, content={"ok": False, "error": f"RAG 服务不可用: {e}"})


@app.post("/api/rag/{path:path}")
async def rag_proxy_post(path: str, request: Request):
    url = _rag_upstream_url(path)
    body = await request.body()
    try:
        r = await asyncio_client_post(url, body, request.headers.get("content-type"))
        try:
            return JSONResponse(status_code=r.status_code, content=r.json())
        except Exception:
            return JSONResponse(status_code=r.status_code, content={"raw": r.text})
    except Exception as e:
        return JSONResponse(status_code=502, content={"ok": False, "error": f"RAG 服务不可用: {e}"})


# =========================
# API 管理：更换 LLM URL / API Key / 模型名
# =========================
def _mask(v: str) -> str:
    if not v:
        return ""
    if len(v) <= 8:
        return "****"
    return "****" + v[-4:]


def _load_json(path: Path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_env_pairs(path: Path) -> Dict[str, str]:
    pairs: Dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                pairs[k.strip()] = v.strip()
    return pairs


def _update_env_file(path: Path, updates: Dict[str, str]) -> Dict[str, Any]:
    """就地更新 .env 中的键（保留注释与其他行），缺失键追加到文件尾部"""
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines() if path.exists() else []
    seen = set()
    out = []
    for line in lines:
        key = line.strip().split("=", 1)[0].strip() if ("=" in line and not line.strip().startswith("#")) else None
        if key in updates:
            out.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            out.append(line)
    for k, v in updates.items():
        if k not in seen:
            out.append(f"{k}={v}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return {"ok": True, "updated": sorted(seen | set(updates)), "path": str(path)}


class LlmConfigRequest(BaseModel):
    service: str  # rag | agent
    base_url: Optional[str] = None
    api_key: Optional[str] = None  # 为空表示保持不变
    model: Optional[str] = None


@app.get("/api/llm/config")
def llm_config_get():
    rag = _read_env_pairs(RAG_ENV_FILE)
    agent = _read_env_pairs(AGENT_ENV_PATH)
    profiles = _load_json(LLM_PROFILES_FILE, [])
    return {
        "ok": True,
        "rag_alive": rag_alive(),
        "rag": {
            "base_url": rag.get("LLM_BASE_URL", ""),
            "model": rag.get("LLM_MODEL", ""),
            "api_key_masked": _mask(rag.get("LLM_API_KEY", "")),
            "has_key": bool(rag.get("LLM_API_KEY")),
            "env_file": str(RAG_ENV_FILE),
        },
        "agent": {
            "base_url": agent.get("DEEPSEEK_BASE_URL", ""),
            "model": agent.get("DEEPSEEK_MODEL", ""),
            "api_key_masked": _mask(agent.get("DEEPSEEK_API_KEY", "")),
            "has_key": bool(agent.get("DEEPSEEK_API_KEY")),
            "env_file": str(AGENT_ENV_PATH),
        },
        "profiles": profiles,
    }


@app.post("/api/llm/config")
def llm_config_set(req: LlmConfigRequest):
    result: Dict[str, Any] = {"ok": False, "service": req.service}
    if req.service == "rag":
        updates = {}
        if req.base_url:
            updates["LLM_BASE_URL"] = req.base_url.strip()
        if req.model:
            updates["LLM_MODEL"] = req.model.strip()
        if req.api_key:
            updates["LLM_API_KEY"] = req.api_key.strip()
        if not updates:
            return {"ok": False, "error": "没有需要修改的字段"}
        result["env_write"] = _update_env_file(RAG_ENV_FILE, updates)
        # 热重载 LLM 客户端，无需重启 RAG 服务
        try:
            r = client.post(f"{RAG_BASE}/admin/llm/reload", json={}, timeout=60)
            result["reload"] = {"status": r.status_code, "body": (r.json() if _is_json(r) else r.text)}
            result["ok"] = r.status_code == 200
        except Exception as e:
            result["reload"] = {"ok": False, "error": str(e)}
            result["ok"] = False
        return result

    if req.service == "agent":
        updates = {}
        if req.base_url:
            updates["DEEPSEEK_BASE_URL"] = req.base_url.strip()
        if req.model:
            updates["DEEPSEEK_MODEL"] = req.model.strip()
        if req.api_key:
            updates["DEEPSEEK_API_KEY"] = req.api_key.strip()
        if not updates:
            return {"ok": False, "error": "没有需要修改的字段"}
        result["env_write"] = _update_env_file(AGENT_ENV_PATH, updates)
        # .env 只在进程启动时读取 → 重启 Agent 服务
        restart = watchdog.restart_agent(force=True)
        result["restart"] = restart
        result["ok"] = bool(watchdog.ensure_alive(wait_seconds=90))
        return result

    return {"ok": False, "error": "service 必须是 rag 或 agent"}


class LlmTestRequest(BaseModel):
    base_url: str
    api_key: Optional[str] = None  # 为空则用 RAG .env 中现有 key
    model: str


@app.post("/api/llm/test")
def llm_test(req: LlmTestRequest):
    key = (req.api_key or "").strip()
    if not key:
        key = _read_env_pairs(RAG_ENV_FILE).get("LLM_API_KEY", "")
    url = req.base_url.strip().rstrip("/") + "/chat/completions"
    try:
        r = client.post(
            url,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": req.model, "messages": [{"role": "user", "content": "只回复两个字：正常"}],
                  "max_tokens": 16, "temperature": 0},
            timeout=45,
        )
        if r.status_code != 200:
            return {"ok": False, "status": r.status_code, "error": r.text[:300]}
        data = r.json()
        reply = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        return {"ok": True, "reply": reply, "model": req.model}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}


class ProfileRequest(BaseModel):
    name: str
    base_url: str
    model: str
    api_key: Optional[str] = None


@app.post("/api/llm/profiles/save")
def llm_profile_save(req: ProfileRequest):
    profiles = _load_json(LLM_PROFILES_FILE, [])
    profiles = [p for p in profiles if p.get("name") != req.name]
    profiles.append({
        "name": req.name.strip(),
        "base_url": req.base_url.strip(),
        "model": req.model.strip(),
        "api_key": (req.api_key or "").strip(),  # 本机自用配置文件，明文保存
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    })
    _save_json(LLM_PROFILES_FILE, profiles)
    return {"ok": True, "count": len(profiles)}


@app.post("/api/llm/profiles/delete")
def llm_profile_delete(req: ProfileRequest):
    profiles = _load_json(LLM_PROFILES_FILE, [])
    profiles = [p for p in profiles if p.get("name") != req.name]
    _save_json(LLM_PROFILES_FILE, profiles)
    return {"ok": True, "count": len(profiles)}


@app.post("/api/llm/profiles/apply")
def llm_profile_apply(req: ProfileRequest):
    profiles = _load_json(LLM_PROFILES_FILE, [])
    p = next((x for x in profiles if x.get("name") == req.name), None)
    if not p:
        return {"ok": False, "error": f"配置档不存在: {req.name}"}
    results = {}
    for svc in ("rag", "agent"):
        results[svc] = llm_config_set(LlmConfigRequest(
            service=svc, base_url=p["base_url"], model=p["model"], api_key=p.get("api_key") or None))
    return {"ok": all(results[s].get("ok") for s in results), "results": results}


# =========================
# 巡检日报
# =========================
def _latest_run_id() -> Optional[str]:
    try:
        r = client.get(f"{VISION_BRIDGE}/latest", timeout=10)
        d = r.json()
        return d.get("latest_run_id") or d.get("run_id")
    except Exception:
        return None


def _run_summary(run_id: str) -> Dict[str, Any]:
    try:
        r = client.get(f"{VISION_BRIDGE}/run/{run_id}/summary", timeout=30)
        d = r.json()
        return d.get("summary") or {}
    except Exception:
        return {}


def _norm_run_stats(summary: Dict[str, Any]):
    """把 bridge summary 归一化为 (total, ok, ng, result_dist, roi_stats)"""
    op = summary.get("operational_stats") or {}
    total = int(op.get("total") or summary.get("total") or 0)
    dist = op.get("result_distribution") or summary.get("result_distribution") or {}
    ng = int(dist.get("NG") or summary.get("ng_count") or 0)
    ok_n = int(dist.get("OK") or summary.get("ok_count") or 0)
    if total and not ng and not ok_n:
        ok_n = total
    roi_stats = summary.get("roi_stats") or []
    return total, ok_n, ng, dist, roi_stats


def _build_inspection_report(run_id: Optional[str]) -> Dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d")
    run_id = run_id or _latest_run_id()
    summary = _run_summary(run_id) if run_id else {}
    total, ok_n, ng, dist, roi_stats = _norm_run_stats(summary)
    ng_rate = (ng / total) if total else 0.0

    lines = [
        f"# 巡检日报 {today}",
        "",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 数据来源：最新运行 `{run_id or '无'}`",
        f"- 检测图片总数：{total}",
        f"- OK：{ok_n}　NG：{ng}　NG 率：{ng_rate:.1%}",
        "",
    ]
    roi_rows = [r for r in roi_stats if isinstance(r, dict) and r.get("roi_name")]
    if roi_rows:
        lines.append("## ROI 明细")
        lines.append("")
        lines.append("| ROI | NG 数 | NG 率 |")
        lines.append("| --- | --- | --- |")
        for r in roi_rows:
            rate = float(r.get("ng_rate") or 0)
            lines.append(f"| {r.get('roi_name')} | {r.get('ng_count', 0)} | {rate:.1%} |")
        lines.append("")

    recs = summary.get("recommendations") or []
    if recs:
        lines.append("## 系统建议")
        lines.append("")
        for rec in recs:
            lines.append(f"- {rec}")
        lines.append("")

    alerts = evaluate_alerts(run_id, write=False)
    if alerts:
        lines.append("## 预警")
        lines.append("")
        for a in alerts:
            lines.append(f"- ⚠ {a.get('level', 'WARN')}：{a.get('message', '')}")
        lines.append("")

    lines.append("## 结论")
    lines.append("")
    if total == 0:
        lines.append("今日无视觉检测运行记录，请确认产线检测程序是否正常执行。")
    elif ng_rate >= 0.5:
        lines.append(f"NG 率 {ng_rate:.1%} 超过 50%，建议立即排查产线与相机参数。")
    elif ng_rate > 0:
        lines.append(f"存在 {ng} 个 NG 样本（NG 率 {ng_rate:.1%}），请复核缺陷类型分布并关注趋势。")
    else:
        lines.append("全部样本 OK，运行状态正常。")

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS_DIR / f"inspection_{today}.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    # 日报写入知识图谱（事实）
    kg_note = None
    try:
        client.post(f"{VISION_BRIDGE}/kg/fact",
                    json={"content": f"巡检日报 {today}：图片 {total} 张，NG {ng}，NG 率 {ng_rate:.1%}",
                          "category": "巡检", "run_id": run_id or ""},
                    timeout=15)
        kg_note = "已写入知识图谱"
    except Exception as e:
        kg_note = f"KG 写入失败: {e}"

    return {"ok": True, "date": today, "run_id": run_id, "report_path": str(report_path),
            "total": total, "ng": ng, "ng_rate": round(ng_rate, 4), "kg": kg_note}


class InspectionRequest(BaseModel):
    run_id: Optional[str] = None


@app.post("/api/inspection/run")
def inspection_run(req: InspectionRequest = None):
    return _build_inspection_report(req.run_id if req else None)


@app.get("/api/inspection/latest")
def inspection_latest():
    if not REPORTS_DIR.exists():
        return {"ok": False, "error": "尚无巡检日报"}
    files = sorted(REPORTS_DIR.glob("inspection_*.md"), reverse=True)
    if not files:
        return {"ok": False, "error": "尚无巡检日报"}
    f = files[0]
    return {"ok": True, "path": str(f), "date": f.stem.replace("inspection_", ""),
            "content": f.read_text(encoding="utf-8", errors="ignore")}


def inspection_loop() -> None:
    """每日 INSPECTION_HOUR 点自动生成巡检日报（当日只生成一次）"""
    while True:
        try:
            state = _load_json(INSPECTION_STATE_FILE, {})
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")
            if now.hour >= INSPECTION_HOUR and state.get("last_date") != today:
                _build_inspection_report(None)
                state["last_date"] = today
                _save_json(INSPECTION_STATE_FILE, state)
        except Exception:
            pass
        time.sleep(300)


# =========================
# 预警规则
# =========================
def _alert_config() -> Dict[str, Any]:
    cfg = _load_json(ALERTS_CONFIG_FILE, dict(DEFAULT_ALERT_CONFIG))
    return {**DEFAULT_ALERT_CONFIG, **cfg}


def evaluate_alerts(run_id: Optional[str] = None, write: bool = True):
    cfg = _alert_config()
    if not cfg.get("enabled", True):
        return []
    run_id = run_id or _latest_run_id()
    if not run_id:
        return []
    summary = _run_summary(run_id)
    total, ok_n, ng, dist, roi_stats = _norm_run_stats(summary)
    ng_rate = (ng / total) if total else 0.0

    alerts = []
    if total and ng_rate >= float(cfg.get("run_ng_rate", 0.5)):
        alerts.append({"level": "CRITICAL", "type": "run_ng_rate",
                       "message": f"整体 NG 率 {ng_rate:.1%} 超过阈值 {float(cfg['run_ng_rate']):.0%}",
                       "run_id": run_id})
    for r in roi_stats:
        if not isinstance(r, dict) or not r.get("roi_name"):
            continue
        rate = float(r.get("ng_rate") or 0)
        if rate >= float(cfg.get("roi_ng_rate", 0.3)):
            alerts.append({"level": "WARN", "type": "roi_ng_rate",
                           "message": f"ROI「{r['roi_name']}」NG 率 {rate:.1%} 超过阈值 {float(cfg['roi_ng_rate']):.0%}（NG {r.get('ng_count', 0)} 个）",
                           "run_id": run_id})
    if not alerts:
        return []

    ts = datetime.now().isoformat(timespec="seconds")
    if write:
        ALERTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with ALERTS_FILE.open("a", encoding="utf-8") as f:
            for a in alerts:
                a["ts"] = ts
                f.write(json.dumps(a, ensure_ascii=False) + "\n")
        try:
            client.post(f"{VISION_BRIDGE}/kg/fact",
                        json={"content": f"预警 {ts}：" + "；".join(a["message"] for a in alerts),
                              "category": "预警", "run_id": run_id},
                        timeout=15)
        except Exception:
            pass
    return alerts


class AlertConfigRequest(BaseModel):
    run_ng_rate: Optional[float] = None
    roi_ng_rate: Optional[float] = None
    enabled: Optional[bool] = None


@app.get("/api/alerts")
def alerts_list():
    recent = []
    if ALERTS_FILE.exists():
        lines = ALERTS_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
        recent = [json.loads(l) for l in lines[-50:] if l.strip()]
    return {"ok": True, "config": _alert_config(), "recent": list(reversed(recent))}


@app.post("/api/alerts/check")
def alerts_check():
    alerts = evaluate_alerts(None, write=True)
    return {"ok": True, "triggered": alerts, "count": len(alerts)}


@app.post("/api/alerts/config")
def alerts_config_set(req: AlertConfigRequest):
    cfg = _alert_config()
    if req.run_ng_rate is not None:
        cfg["run_ng_rate"] = req.run_ng_rate
    if req.roi_ng_rate is not None:
        cfg["roi_ng_rate"] = req.roi_ng_rate
    if req.enabled is not None:
        cfg["enabled"] = req.enabled
    _save_json(ALERTS_CONFIG_FILE, cfg)
    return {"ok": True, "config": cfg}


# =========================
# 反馈闭环
# =========================
class FeedbackRequest(BaseModel):
    question: str
    answer: str = ""
    rating: str  # up | down
    taskId: Optional[str] = None


@app.post("/api/agent/feedback")
def agent_feedback(req: FeedbackRequest):
    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "question": req.question[:500],
        "answer": (req.answer or "")[:800],
        "rating": req.rating,
        "taskId": req.taskId or "",
    }
    FEEDBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with FEEDBACK_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    kg_note = ""
    if req.rating == "up":
        try:
            client.post(f"{VISION_BRIDGE}/kg/fact",
                        json={"content": f"用户认可问答：{req.question[:100]}",
                              "category": "反馈", "run_id": ""},
                        timeout=15)
            kg_note = "已写入知识图谱"
        except Exception as e:
            kg_note = f"KG 写入失败: {e}"
    return {"ok": True, "kg": kg_note}


@app.get("/api/agent/feedback")
def agent_feedback_list():
    entries = []
    if FEEDBACK_FILE.exists():
        lines = FEEDBACK_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
        entries = [json.loads(l) for l in lines[-100:] if l.strip()]
    up = sum(1 for e in entries if e.get("rating") == "up")
    return {"ok": True, "total": len(entries), "up": up, "down": len(entries) - up,
            "recent": list(reversed(entries))}


# =========================
# 报告导出
# =========================
class ExportRequest(BaseModel):
    title: Optional[str] = None
    run_id: Optional[str] = None
    question: Optional[str] = None
    answer: Optional[str] = None


@app.post("/api/report/export")
def report_export(req: ExportRequest = None):
    req = req or ExportRequest()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    lines = [f"# {req.title or '分析报告'}", "",
             f"- 导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ""]

    if req.run_id:
        summary = _run_summary(req.run_id)
        total, ok_n, ng, dist, roi_stats = _norm_run_stats(summary)
        lines += [f"## 运行摘要（{req.run_id}）", ""]
        if total:
            lines.append(f"- 图片总数：{total}　OK：{ok_n}　NG：{ng}　NG 率：{(ng / total if total else 0):.1%}")
        try:
            r = client.get(f"{VISION_BRIDGE}/run/{req.run_id}/report_md", timeout=30)
            content = r.json().get("content", "")
            if content:
                lines += ["", "## 运行详细报告", "", content]
        except Exception:
            pass

    if req.question:
        lines += ["", "## 问答记录", "", f"**问**：{req.question}", ""]
        if req.answer:
            lines += [f"**答**：{req.answer}", ""]

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / f"export_{ts}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return {"ok": True, "path": str(path)}


@app.get("/api/reports")
def reports_list(path: Optional[str] = None):
    if path:
        p = Path(path)
        if not p.exists() or p.suffix.lower() != ".md" or REPORTS_DIR not in p.parents:
            return {"ok": False, "error": "文件不存在或不在报告目录内"}
        return {"ok": True, "path": str(p), "content": p.read_text(encoding="utf-8", errors="ignore")}
    if not REPORTS_DIR.exists():
        return {"ok": True, "reports": []}
    items = []
    for f in sorted(REPORTS_DIR.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        items.append({"name": f.name, "path": str(f),
                      "size": f.stat().st_size,
                      "mtime": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M")})
    return {"ok": True, "reports": items}


# =========================
# 启动
# =========================
if __name__ == "__main__":
    uvicorn.run(app, host=CONSOLE_HOST, port=CONSOLE_PORT)
