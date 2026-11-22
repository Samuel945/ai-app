from __future__ import annotations

import argparse
import importlib.util
import json
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk


ROOT_DIR = Path(__file__).resolve().parent
VENV_DIR = ROOT_DIR / ".venv"
ENV_PATH = ROOT_DIR / ".env"
ENV_EXAMPLE_PATH = ROOT_DIR / "env.example"
REQUIREMENTS_PATH = ROOT_DIR / "requirements.txt"
PROFILES_PATH = ROOT_DIR / ".kode" / "launcher_profiles.json"
LOG_PATH = ROOT_DIR / ".kode" / "launcher.log"

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class ProviderPreset:
    name: str
    base_url: str
    model: str


PROVIDER_PRESETS = (
    ProviderPreset(
        "硅基流动",
        "https://api.siliconflow.cn/v1",
        "deepseek-ai/DeepSeek-V4-Flash",
    ),
    ProviderPreset("DeepSeek 官方", "https://api.deepseek.com/v1", "deepseek-chat"),
    ProviderPreset("OpenAI", "https://api.openai.com/v1", "gpt-4.1-mini"),
    ProviderPreset("自定义", "", ""),
)

REQUIRED_MODULES = (
    ("fastapi", "Web 服务"),
    ("uvicorn", "服务运行时"),
    ("pydantic_settings", "配置读取"),
    ("dotenv", "环境变量"),
    ("langchain_core", "LangChain 核心"),
    ("langchain_text_splitters", "文本切分"),
    ("langchain_openai", "大模型接口"),
    ("chromadb", "向量数据库"),
    ("jieba", "中文分词"),
    ("rank_bm25", "BM25"),
    ("sentence_transformers", "重排序模型"),
    ("torch", "模型运行时"),
    ("networkx", "知识图谱"),
    ("docx", "DOCX 解析"),
    ("openpyxl", "Excel 解析"),
    ("fitz", "PDF 解析"),
    ("pypdf", "PDF 文本提取"),
    ("pandas", "表格处理"),
    ("multipart", "文件上传"),
    ("PIL", "图片处理"),
)


def append_log_file(message: str) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as file:
            file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    except Exception:
        pass


def _decode_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        if value[0] == '"':
            try:
                return json.loads(value)
            except Exception:
                pass
        return value[1:-1]
    return value


def read_env_file(path: Path = ENV_PATH) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            values[key] = _decode_env_value(value)
    return values


def _encode_env_value(value: str) -> str:
    value = str(value).strip()
    if not value:
        return ""
    if re.fullmatch(r"[A-Za-z0-9_./:@+\-]+", value):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def update_env_file(updates: dict[str, str], path: Path = ENV_PATH) -> None:
    if not path.exists():
        if ENV_EXAMPLE_PATH.exists():
            path.write_text(ENV_EXAMPLE_PATH.read_text(encoding="utf-8-sig"), encoding="utf-8")
        else:
            path.write_text("", encoding="utf-8")

    original = path.read_text(encoding="utf-8-sig").splitlines()
    pending = dict(updates)
    output: list[str] = []

    for line in original:
        stripped = line.strip()
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if match and match.group(1) in pending:
            key = match.group(1)
            output.append(f"{key}={_encode_env_value(pending.pop(key))}")
        elif stripped.startswith("#") and not output:
            output.append(line)
        elif stripped.startswith("#"):
            output.append(line)
        else:
            output.append(line)

    if pending:
        while output and not output[-1].strip():
            output.pop()
        output.append("")
        output.append("# LLM API configuration (managed by KnowHub Launcher)")
        for key, value in pending.items():
            output.append(f"{key}={_encode_env_value(value)}")

    temp_path = path.with_name(f"{path.name}.tmp")
    temp_path.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")
    temp_path.replace(path)


def load_profiles() -> list[dict[str, str]]:
    if not PROFILES_PATH.exists():
        return []
    try:
        payload = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    profiles = payload.get("profiles", []) if isinstance(payload, dict) else []
    result: list[dict[str, str]] = []
    for item in profiles:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        result.append(
            {
                "name": name,
                "base_url": str(item.get("base_url", "")).strip(),
                "api_key": str(item.get("api_key", "")).strip(),
                "model": str(item.get("model", "")).strip(),
            }
        )
    return result


def save_profiles(profiles: list[dict[str, str]]) -> None:
    PROFILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_path = PROFILES_PATH.with_name(f"{PROFILES_PATH.name}.tmp")
    temp_path.write_text(
        json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_path.replace(PROFILES_PATH)


def module_is_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


def missing_runtime_modules() -> list[tuple[str, str]]:
    return [(name, label) for name, label in REQUIRED_MODULES if not module_is_available(name)]


def resolve_project_path(value: str, default: str) -> Path:
    raw = value.strip() if value and value.strip() else default
    path = Path(raw)
    return path if path.is_absolute() else ROOT_DIR / path


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def probe_knowhub(port: int, timeout: float = 2.0) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/health",
            timeout=timeout,
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if isinstance(payload, dict) and payload.get("service") == "rag_api_langchain":
            return payload
    except Exception:
        pass
    return None


def post_json(url: str, payload: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def run_streaming_command(
    command: list[str],
    cwd: Path,
    on_line: Callable[[str], None],
    env: dict[str, str] | None = None,
) -> int:
    child_env = os.environ.copy()
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    if env:
        child_env.update(env)

    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env,
        creationflags=CREATE_NO_WINDOW,
    )

    assert process.stdout is not None
    for raw_line in iter(process.stdout.readline, ""):
        line = raw_line.rstrip()
        if line:
            on_line(line)
    return process.wait()


class ServerController:
    def __init__(
        self,
        on_line: Callable[[str], None],
        on_exit: Callable[[int | None], None],
    ) -> None:
        self.on_line = on_line
        self.on_exit = on_exit
        self.process: subprocess.Popen[str] | None = None
        self.port: int | None = None
        self.owned = False
        self._reader_thread: threading.Thread | None = None

    @staticmethod
    def url_for(port: int) -> str:
        return f"http://127.0.0.1:{port}"

    def running(self) -> bool:
        if self.process is not None and self.process.poll() is None:
            return True
        if self.port is not None and probe_knowhub(self.port, timeout=0.6) is not None:
            return True
        return False

    def start(self, preferred_port: int) -> tuple[int, str, bool]:
        if self.port is not None:
            health = probe_knowhub(self.port, timeout=1.0)
            if health is not None:
                return self.port, self.url_for(self.port), self.owned

        if probe_knowhub(preferred_port, timeout=1.2) is not None:
            self.port = preferred_port
            self.owned = False
            return preferred_port, self.url_for(preferred_port), False

        selected_port = preferred_port
        if not port_is_free(selected_port):
            for candidate in range(preferred_port + 1, preferred_port + 31):
                if port_is_free(candidate):
                    selected_port = candidate
                    break
            else:
                raise RuntimeError(f"端口 {preferred_port}-{preferred_port + 30} 均被占用")

        python_executable = VENV_DIR / "Scripts" / "python.exe"
        if not python_executable.exists():
            python_executable = Path(sys.executable)

        command = [
            str(python_executable),
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(selected_port),
        ]

        child_env = os.environ.copy()
        child_env["PYTHONUTF8"] = "1"
        child_env["PYTHONIOENCODING"] = "utf-8"
        self.process = subprocess.Popen(
            command,
            cwd=str(ROOT_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=child_env,
            creationflags=CREATE_NO_WINDOW,
        )
        self.port = selected_port
        self.owned = True

        assert self.process.stdout is not None

        def read_output() -> None:
            assert self.process is not None
            assert self.process.stdout is not None
            for raw_line in iter(self.process.stdout.readline, ""):
                line = raw_line.rstrip()
                if line:
                    self.on_line(line)
            exit_code = self.process.poll()
            self.on_exit(exit_code)

        self._reader_thread = threading.Thread(
            target=read_output,
            name="knowhub-server-output",
            daemon=True,
        )
        self._reader_thread.start()
        return selected_port, self.url_for(selected_port), True

    def stop(self, timeout: float = 8.0) -> None:
        process = self.process
        self.process = None
        self.port = None
        self.owned = False
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass


class LauncherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.events: queue.Queue[tuple[Any, ...]] = queue.Queue()
        self.log_lines: list[str] = []
        self.busy = False
        self.server_url: str | None = None
        self.server_port: int | None = None
        self.server_owned = False
        self.server_starting = False
        self.server = ServerController(
            on_line=lambda line: self.post("log", line),
            on_exit=lambda code: self.post("server_exit", code),
        )
        self.profiles = load_profiles()
        self.key_visible = False
        self.check_labels: dict[str, tk.Label] = {}
        self.check_details: dict[str, tk.Label] = {}
        self._build_ui()
        self._load_current_config()
        self._refresh_profiles()
        self.root.after(80, self._drain_events)
        self.root.after(180, self.initialize)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def post(self, event_type: str, *payload: Any) -> None:
        self.events.put((event_type, *payload))

    def log(self, message: str, level: str = "info") -> None:
        self.post("log", message, level)

    def _build_ui(self) -> None:
        self.root.title("知枢 KnowHub 启动中心")
        self.root.geometry("1060x760")
        self.root.minsize(920, 640)
        self.root.configure(background="#eef2f5")

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        base_font = ("Microsoft YaHei UI", 10)
        style.configure(".", font=base_font)
        style.configure("TFrame", background="#eef2f5")
        style.configure("Panel.TFrame", background="#ffffff")
        style.configure("Header.TFrame", background="#132238")
        style.configure(
            "HeaderTitle.TLabel",
            background="#132238",
            foreground="#f8fafc",
            font=("Microsoft YaHei UI", 21, "bold"),
        )
        style.configure(
            "HeaderSub.TLabel",
            background="#132238",
            foreground="#aebcd0",
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "Section.TLabel",
            background="#ffffff",
            foreground="#172033",
            font=("Microsoft YaHei UI", 12, "bold"),
        )
        style.configure(
            "Muted.TLabel",
            background="#ffffff",
            foreground="#667085",
            font=("Microsoft YaHei UI", 9),
        )
        style.configure(
            "Value.TLabel",
            background="#ffffff",
            foreground="#172033",
            font=("Microsoft YaHei UI", 10),
        )
        style.configure(
            "Primary.TButton",
            background="#0f766e",
            foreground="#ffffff",
            bordercolor="#0f766e",
            focusthickness=0,
            padding=(16, 9),
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("active", "#0b5f59"), ("disabled", "#9fb7b4")],
            foreground=[("disabled", "#eef4f3")],
        )
        style.configure(
            "Secondary.TButton",
            background="#e9eef2",
            foreground="#203047",
            bordercolor="#d3dce4",
            focusthickness=0,
            padding=(13, 8),
        )
        style.map("Secondary.TButton", background=[("active", "#dce5eb")])
        style.configure(
            "Danger.TButton",
            background="#fff1f0",
            foreground="#a62820",
            bordercolor="#f2c7c4",
            padding=(13, 8),
        )
        style.map("Danger.TButton", background=[("active", "#ffe2df")])
        style.configure("TNotebook", background="#eef2f5", borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background="#dde5eb",
            foreground="#344054",
            padding=(18, 9),
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#ffffff"), ("active", "#e8edf1")],
            foreground=[("selected", "#0f766e")],
        )
        style.configure(
            "Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#253047",
            rowheight=30,
            bordercolor="#dbe3ea",
        )
        style.configure(
            "Treeview.Heading",
            background="#eef3f6",
            foreground="#344054",
            font=("Microsoft YaHei UI", 9, "bold"),
        )

        header = ttk.Frame(self.root, style="Header.TFrame", padding=(28, 20))
        header.pack(fill="x")
        title_group = ttk.Frame(header, style="Header.TFrame")
        title_group.pack(side="left", fill="x", expand=True)
        ttk.Label(
            title_group,
            text="知枢 KnowHub 启动中心",
            style="HeaderTitle.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            title_group,
            text="环境自检  ·  服务控制  ·  API 快速切换",
            style="HeaderSub.TLabel",
        ).pack(anchor="w", pady=(4, 0))

        self.header_badge = tk.Label(
            header,
            text="正在自检",
            bg="#243a57",
            fg="#dbe6f3",
            font=("Microsoft YaHei UI", 9, "bold"),
            padx=14,
            pady=7,
        )
        self.header_badge.pack(side="right", anchor="n")

        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True, padx=22, pady=(14, 20))
        self.notebook = notebook

        self.control_tab = ttk.Frame(notebook, style="TFrame", padding=0)
        self.api_tab = ttk.Frame(notebook, style="TFrame", padding=0)
        notebook.add(self.control_tab, text="运行控制")
        notebook.add(self.api_tab, text="API 配置")

        self._build_control_tab()
        self._build_api_tab()

    def _build_control_tab(self) -> None:
        container = ttk.Frame(self.control_tab, style="TFrame")
        container.pack(fill="both", expand=True, padx=2, pady=8)
        container.columnconfigure(0, weight=1)
        container.columnconfigure(1, weight=1)
        container.rowconfigure(2, weight=1)

        service_panel = ttk.Frame(container, style="Panel.TFrame", padding=20)
        service_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 12))
        service_panel.columnconfigure(1, weight=1)

        ttk.Label(service_panel, text="服务状态", style="Section.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w"
        )
        self.service_status_var = tk.StringVar(value="尚未启动")
        self.service_status_label = tk.Label(
            service_panel,
            textvariable=self.service_status_var,
            bg="#f0fdf4",
            fg="#087443",
            font=("Microsoft YaHei UI", 11, "bold"),
            padx=12,
            pady=6,
            anchor="w",
        )
        self.service_status_label.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(14, 12))

        ttk.Label(service_panel, text="访问地址", style="Muted.TLabel").grid(
            row=2, column=0, sticky="w", pady=4
        )
        self.url_var = tk.StringVar(value="-")
        ttk.Label(
            service_panel,
            textvariable=self.url_var,
            style="Value.TLabel",
        ).grid(row=2, column=1, sticky="w", padx=(18, 0), pady=4)

        ttk.Label(service_panel, text="当前模型", style="Muted.TLabel").grid(
            row=3, column=0, sticky="w", pady=4
        )
        self.current_model_var = tk.StringVar(value="-")
        ttk.Label(
            service_panel,
            textvariable=self.current_model_var,
            style="Value.TLabel",
        ).grid(row=3, column=1, sticky="w", padx=(18, 0), pady=4)

        quick_frame = ttk.Frame(service_panel, style="Panel.TFrame")
        quick_frame.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(16, 4))
        quick_frame.columnconfigure(0, weight=1)
        ttk.Label(quick_frame, text="常用配置", style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 5)
        )
        self.quick_combo = ttk.Combobox(quick_frame, state="readonly", height=8)
        self.quick_combo.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(
            quick_frame,
            text="立即切换",
            style="Secondary.TButton",
            command=self.quick_switch_selected,
        ).grid(row=1, column=1, sticky="e")

        action_row = ttk.Frame(service_panel, style="Panel.TFrame")
        action_row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(18, 0))
        self.start_button = ttk.Button(
            action_row,
            text="启动并打开",
            style="Primary.TButton",
            command=self.start_service,
        )
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(
            action_row,
            text="停止服务",
            style="Danger.TButton",
            command=self.stop_service,
            state="disabled",
        )
        self.stop_button.pack(side="left", padx=8)
        self.open_button = ttk.Button(
            action_row,
            text="打开面板",
            style="Secondary.TButton",
            command=self.open_browser,
            state="disabled",
        )
        self.open_button.pack(side="left")

        env_panel = ttk.Frame(container, style="Panel.TFrame", padding=20)
        env_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=(0, 12))
        env_panel.columnconfigure(0, weight=1)
        ttk.Label(env_panel, text="环境自检", style="Section.TLabel").grid(
            row=0, column=0, sticky="w"
        )

        checks = ttk.Frame(env_panel, style="Panel.TFrame")
        checks.grid(row=1, column=0, sticky="nsew", pady=(14, 12))
        checks.columnconfigure(1, weight=1)
        check_ids = (
            ("python", "Python 运行时"),
            ("venv", "项目虚拟环境"),
            ("packages", "依赖包"),
            ("index", "知识库索引"),
            ("model", "重排模型"),
            ("llm", "大模型配置"),
        )
        for row, (key, label) in enumerate(check_ids):
            ttk.Label(checks, text=label, style="Muted.TLabel").grid(
                row=row, column=0, sticky="w", pady=5
            )
            detail = ttk.Label(checks, text="等待检测", style="Value.TLabel")
            detail.grid(row=row, column=1, sticky="w", padx=(14, 0), pady=5)
            badge = tk.Label(
                checks,
                text="待检",
                bg="#eef2f5",
                fg="#667085",
                font=("Microsoft YaHei UI", 8, "bold"),
                padx=8,
                pady=3,
            )
            badge.grid(row=row, column=2, sticky="e", padx=(10, 0), pady=5)
            self.check_details[key] = detail
            self.check_labels[key] = badge

        env_actions = ttk.Frame(env_panel, style="Panel.TFrame")
        env_actions.grid(row=2, column=0, sticky="ew")
        ttk.Button(
            env_actions,
            text="重新检测",
            style="Secondary.TButton",
            command=self.initialize,
        ).pack(side="left")
        ttk.Button(
            env_actions,
            text="重建索引",
            style="Secondary.TButton",
            command=self.rebuild_index,
        ).pack(side="left", padx=8)

        log_panel = ttk.Frame(container, style="Panel.TFrame", padding=(18, 14))
        log_panel.grid(row=1, column=0, columnspan=2, rowspan=2, sticky="nsew")
        log_panel.columnconfigure(0, weight=1)
        log_panel.rowconfigure(1, weight=1)
        header_line = ttk.Frame(log_panel, style="Panel.TFrame")
        header_line.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(header_line, text="运行日志", style="Section.TLabel").pack(side="left")
        ttk.Button(
            header_line,
            text="清空日志",
            style="Secondary.TButton",
            command=self.clear_log,
        ).pack(side="right")

        self.progress = ttk.Progressbar(log_panel, mode="indeterminate")
        self.progress.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.progress.grid_remove()

        self.log_text = scrolledtext.ScrolledText(
            log_panel,
            height=12,
            wrap="word",
            relief="flat",
            borderwidth=0,
            background="#101827",
            foreground="#d6e1ef",
            insertbackground="#ffffff",
            font=("Cascadia Mono", 9),
            padx=12,
            pady=10,
        )
        self.log_text.grid(row=2, column=0, sticky="nsew")
        self.log_text.tag_configure("error", foreground="#ff9b94")
        self.log_text.tag_configure("success", foreground="#8fe3b4")
        self.log_text.tag_configure("warning", foreground="#f7cf78")
        self.log_text.tag_configure("muted", foreground="#8fa3ba")
        self.log_text.configure(state="disabled")

    def _build_api_tab(self) -> None:
        container = ttk.Frame(self.api_tab, style="TFrame")
        container.pack(fill="both", expand=True, padx=2, pady=8)
        container.columnconfigure(0, weight=3)
        container.columnconfigure(1, weight=2)
        container.rowconfigure(0, weight=1)

        form_panel = ttk.Frame(container, style="Panel.TFrame", padding=22)
        form_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        form_panel.columnconfigure(1, weight=1)

        ttk.Label(form_panel, text="API 连接配置", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            form_panel,
            text="保存后更新 .env；服务运行中会热重载模型连接。",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(5, 18))

        ttk.Label(form_panel, text="服务预设", style="Muted.TLabel").grid(
            row=2, column=0, sticky="w", pady=6
        )
        self.provider_var = tk.StringVar(value=PROVIDER_PRESETS[0].name)
        provider_combo = ttk.Combobox(
            form_panel,
            textvariable=self.provider_var,
            values=[preset.name for preset in PROVIDER_PRESETS],
            state="readonly",
        )
        provider_combo.grid(row=2, column=1, sticky="ew", padx=(14, 8), pady=6)
        ttk.Button(
            form_panel,
            text="填入预设",
            style="Secondary.TButton",
            command=self.fill_provider_preset,
        ).grid(row=2, column=2, sticky="e", pady=6)

        ttk.Label(form_panel, text="配置名称", style="Muted.TLabel").grid(
            row=3, column=0, sticky="w", pady=6
        )
        self.profile_name_var = tk.StringVar()
        ttk.Entry(form_panel, textvariable=self.profile_name_var).grid(
            row=3, column=1, columnspan=2, sticky="ew", padx=(14, 0), pady=6
        )

        ttk.Label(form_panel, text="Base URL", style="Muted.TLabel").grid(
            row=4, column=0, sticky="w", pady=6
        )
        self.base_url_var = tk.StringVar()
        ttk.Entry(form_panel, textvariable=self.base_url_var).grid(
            row=4, column=1, columnspan=2, sticky="ew", padx=(14, 0), pady=6
        )

        ttk.Label(form_panel, text="API Key", style="Muted.TLabel").grid(
            row=5, column=0, sticky="w", pady=6
        )
        self.api_key_var = tk.StringVar()
        self.api_key_entry = ttk.Entry(
            form_panel,
            textvariable=self.api_key_var,
            show="*",
        )
        self.api_key_entry.grid(
            row=5, column=1, sticky="ew", padx=(14, 8), pady=6
        )
        self.show_key_button = ttk.Button(
            form_panel,
            text="显示",
            style="Secondary.TButton",
            command=self.toggle_api_key,
        )
        self.show_key_button.grid(row=5, column=2, sticky="e", pady=6)

        ttk.Label(form_panel, text="模型名称", style="Muted.TLabel").grid(
            row=6, column=0, sticky="w", pady=6
        )
        self.model_var = tk.StringVar()
        ttk.Entry(form_panel, textvariable=self.model_var).grid(
            row=6, column=1, columnspan=2, sticky="ew", padx=(14, 0), pady=6
        )

        action_row = ttk.Frame(form_panel, style="Panel.TFrame")
        action_row.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(20, 8))
        ttk.Button(
            action_row,
            text="保存并应用",
            style="Primary.TButton",
            command=self.apply_api_config,
        ).pack(side="left")
        ttk.Button(
            action_row,
            text="测试连接",
            style="Secondary.TButton",
            command=self.test_api_connection,
        ).pack(side="left", padx=8)
        ttk.Button(
            action_row,
            text="保存为常用配置",
            style="Secondary.TButton",
            command=self.save_current_profile,
        ).pack(side="left")
        ttk.Button(
            action_row,
            text="离线模式",
            style="Secondary.TButton",
            command=self.enable_offline_mode,
        ).pack(side="left", padx=8)

        self.api_status_var = tk.StringVar(value="等待操作")
        self.api_status_label = tk.Label(
            form_panel,
            textvariable=self.api_status_var,
            bg="#f6f8fa",
            fg="#475467",
            font=("Microsoft YaHei UI", 9),
            padx=12,
            pady=9,
            anchor="w",
            justify="left",
            wraplength=560,
        )
        self.api_status_label.grid(
            row=8, column=0, columnspan=3, sticky="ew", pady=(8, 0)
        )

        ttk.Label(
            form_panel,
            text="密钥保存在项目目录的 .env 与 .kode/launcher_profiles.json 中。",
            style="Muted.TLabel",
        ).grid(row=9, column=0, columnspan=3, sticky="w", pady=(12, 0))

        profiles_panel = ttk.Frame(container, style="Panel.TFrame", padding=18)
        profiles_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        profiles_panel.columnconfigure(0, weight=1)
        profiles_panel.rowconfigure(1, weight=1)
        ttk.Label(profiles_panel, text="常用配置", style="Section.TLabel").grid(
            row=0, column=0, sticky="w"
        )

        tree_frame = ttk.Frame(profiles_panel, style="Panel.TFrame")
        tree_frame.grid(row=1, column=0, sticky="nsew", pady=(12, 12))
        tree_frame.columnconfigure(0, weight=1)
        tree_frame.rowconfigure(0, weight=1)
        self.profile_tree = ttk.Treeview(
            tree_frame,
            columns=("name", "model", "key"),
            show="headings",
            selectmode="browse",
            height=10,
        )
        self.profile_tree.heading("name", text="名称")
        self.profile_tree.heading("model", text="模型")
        self.profile_tree.heading("key", text="密钥")
        self.profile_tree.column("name", width=105, minwidth=75, stretch=False)
        self.profile_tree.column("model", width=145, minwidth=90)
        self.profile_tree.column("key", width=58, minwidth=50, stretch=False)
        scrollbar = ttk.Scrollbar(
            tree_frame,
            orient="vertical",
            command=self.profile_tree.yview,
        )
        self.profile_tree.configure(yscrollcommand=scrollbar.set)
        self.profile_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.profile_tree.bind("<Double-1>", lambda _event: self.load_selected_profile())

        profile_actions = ttk.Frame(profiles_panel, style="Panel.TFrame")
        profile_actions.grid(row=2, column=0, sticky="ew")
        ttk.Button(
            profile_actions,
            text="载入",
            style="Secondary.TButton",
            command=self.load_selected_profile,
        ).pack(side="left")
        ttk.Button(
            profile_actions,
            text="切换并应用",
            style="Primary.TButton",
            command=self.apply_selected_profile,
        ).pack(side="left", padx=8)
        ttk.Button(
            profile_actions,
            text="删除",
            style="Danger.TButton",
            command=self.delete_selected_profile,
        ).pack(side="left")

    def _load_current_config(self) -> None:
        values = read_env_file()
        self.base_url_var.set(values.get("LLM_BASE_URL", ""))
        self.api_key_var.set(values.get("LLM_API_KEY", ""))
        self.model_var.set(values.get("LLM_MODEL", ""))
        self.profile_name_var.set(self._matching_profile_name(values) or "")
        self.current_model_var.set(values.get("LLM_MODEL", "") or "离线抽取式回答")

    def _matching_profile_name(self, values: dict[str, str]) -> str | None:
        base_url = values.get("LLM_BASE_URL", "")
        model = values.get("LLM_MODEL", "")
        api_key = values.get("LLM_API_KEY", "")
        for profile in self.profiles:
            if (
                profile["base_url"] == base_url
                and profile["model"] == model
                and profile["api_key"] == api_key
            ):
                return profile["name"]
        return None

    def _refresh_profiles(self) -> None:
        self.profiles = load_profiles()
        names = [profile["name"] for profile in self.profiles]
        self.quick_combo["values"] = names
        if names:
            current = self.profile_name_var.get()
            if current in names:
                self.quick_combo.set(current)
            elif self.quick_combo.get() not in names:
                self.quick_combo.set(names[0])
        else:
            self.quick_combo.set("")

        for item in self.profile_tree.get_children():
            self.profile_tree.delete(item)
        for index, profile in enumerate(self.profiles):
            self.profile_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    profile["name"],
                    profile["model"] or "-",
                    "已保存" if profile["api_key"] else "缺少",
                ),
            )

    def _set_check(self, key: str, state: str, detail: str) -> None:
        colors = {
            "ok": ("#f0fdf4", "#087443", "正常"),
            "warning": ("#fffaeb", "#b54708", "注意"),
            "error": ("#fff1f0", "#b42318", "异常"),
            "working": ("#eff8ff", "#175cd3", "检测中"),
            "idle": ("#eef2f5", "#667085", "待检"),
        }
        bg, fg, text = colors.get(state, colors["idle"])
        label = self.check_labels.get(key)
        if label is not None:
            label.configure(text=text, bg=bg, fg=fg)
        detail_label = self.check_details.get(key)
        if detail_label is not None:
            detail_label.configure(text=detail)

    def _set_busy(self, busy: bool, text: str | None = None) -> None:
        self.busy = busy
        if busy:
            self.progress.grid()
            self.progress.start(12)
            if text:
                self.service_status_var.set(text)
        else:
            self.progress.stop()
            self.progress.grid_remove()
        self.start_button.configure(state="disabled" if busy or self.server_starting else "normal")

    def _set_service_state(self, state: str, text: str) -> None:
        colors = {
            "running": ("#f0fdf4", "#087443"),
            "starting": ("#eff8ff", "#175cd3"),
            "stopped": ("#f8fafc", "#475467"),
            "error": ("#fff1f0", "#b42318"),
        }
        bg, fg = colors.get(state, colors["stopped"])
        self.service_status_label.configure(bg=bg, fg=fg)
        self.service_status_var.set(text)
        self.header_badge.configure(
            text={
                "running": "服务已运行",
                "starting": "服务启动中",
                "stopped": "服务未运行",
                "error": "服务异常",
            }.get(state, "状态未知"),
            bg={
                "running": "#14523f",
                "starting": "#244978",
                "stopped": "#243a57",
                "error": "#6a2825",
            }.get(state, "#243a57"),
            fg={
                "running": "#bdf3d1",
                "starting": "#d9e9ff",
                "stopped": "#dbe6f3",
                "error": "#ffd1ce",
            }.get(state, "#dbe6f3"),
        )

    def _server_ready(self, port: int, url: str, owned: bool, health: dict[str, Any]) -> None:
        self.server_port = port
        self.server_url = url
        self.server_owned = owned
        self.server_starting = False
        self.url_var.set(url)
        engine = health.get("engine") or {}
        model = engine.get("llm_model") or "离线抽取式回答"
        self.current_model_var.set(model)
        state_text = "服务已运行" if owned else "已连接现有服务"
        self._set_service_state("running", f"{state_text}  ·  端口 {port}")
        self.stop_button.configure(state="normal")
        self.open_button.configure(state="normal")
        self.start_button.configure(state="disabled")
        self._set_busy(False)
        self.log(f"服务已就绪：{url}", "success")
        self.open_browser()

    def _server_failed(self, message: str) -> None:
        self.server_starting = False
        self.server_port = None
        self.server_url = None
        self.server_owned = False
        self.url_var.set("-")
        self._set_service_state("error", "启动失败")
        self.stop_button.configure(state="disabled")
        self.open_button.configure(state="disabled")
        self.start_button.configure(state="normal")
        self._set_busy(False)
        self.log(message, "error")

    def initialize(self) -> None:
        if self.busy and not self.server_starting:
            self.log("当前任务尚未结束。", "warning")
            return
        threading.Thread(target=self._initialize_worker, name="knowhub-init", daemon=True).start()

    def _initialize_worker(self) -> None:
        self.post("busy", True, "正在检查运行环境")
        self.post("header", "正在自检")
        self._mark_all_checks("working", "检测中")
        try:
            if not ENV_PATH.exists():
                if ENV_EXAMPLE_PATH.exists():
                    ENV_PATH.write_text(
                        ENV_EXAMPLE_PATH.read_text(encoding="utf-8-sig"),
                        encoding="utf-8",
                    )
                self.post("log", "已从 env.example 创建 .env", "success")

            version = sys.version_info
            if version < (3, 10):
                self.post(
                    "check",
                    "python",
                    "error",
                    f"Python {version.major}.{version.minor}，需要 3.10 及以上",
                )
                raise RuntimeError("Python 版本过低")
            self.post("check", "python", "ok", f"Python {version.major}.{version.minor}.{version.micro}")

            if Path(sys.executable).resolve().is_relative_to(VENV_DIR.resolve()):
                self.post("check", "venv", "ok", ".venv 已启用")
            else:
                self.post("check", "venv", "warning", "当前未在 .venv 内运行")

            missing = missing_runtime_modules()
            if missing:
                names = "、".join(label for _, label in missing)
                self.post("check", "packages", "warning", f"缺少 {len(missing)} 项，准备安装")
                self.post("log", f"检测到缺少依赖：{names}", "warning")
                self.post("log", "正在执行 pip install -r requirements.txt", "muted")
                exit_code = run_streaming_command(
                    [
                        sys.executable,
                        "-m",
                        "pip",
                        "install",
                        "--disable-pip-version-check",
                        "-r",
                        str(REQUIREMENTS_PATH),
                    ],
                    ROOT_DIR,
                    lambda line: self.post("log", line, "muted"),
                )
                if exit_code != 0:
                    raise RuntimeError(f"依赖安装失败，pip 退出码 {exit_code}")
                missing = missing_runtime_modules()
                if missing:
                    names = "、".join(label for _, label in missing)
                    raise RuntimeError(f"安装后仍缺少依赖：{names}")
                self.post("check", "packages", "ok", "依赖安装完成")
                self.post("log", "依赖安装完成。", "success")
            else:
                self.post("check", "packages", "ok", "依赖完整")

            self.post("check", "packages", "working", "检查应用源码")
            self.post("log", "正在检查应用源码 ...", "muted")
            verify = subprocess.run(
                [sys.executable, "-m", "compileall", "-q", str(ROOT_DIR / "app")],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                creationflags=CREATE_NO_WINDOW,
            )
            if verify.returncode != 0:
                detail = (verify.stdout + "\n" + verify.stderr).strip()
                self.post("log", detail, "error")
                raise RuntimeError("应用源码检查失败")
            self.post("check", "packages", "ok", "依赖完整，源码正常")

            env_values = read_env_file()
            rag_dir = resolve_project_path(env_values.get("RAG_DB_DIR", ""), ".kode/chroma_rag")
            has_index = (rag_dir / "chroma.sqlite3").exists() and (
                rag_dir / "chunks_cache.jsonl"
            ).exists()
            if not has_index:
                self.post("check", "index", "warning", "缺少索引，正在构建")
                self.post("log", "知识库索引不存在，开始自动构建。首次构建可能需要数分钟。", "warning")
                self.stop_service(wait=True, silent=True)
                exit_code = run_streaming_command(
                    [sys.executable, str(ROOT_DIR / "scripts" / "knowhub_build.py")],
                    ROOT_DIR,
                    lambda line: self.post("log", line, "muted"),
                )
                if exit_code != 0:
                    raise RuntimeError(f"知识库构建失败，退出码 {exit_code}")
                self.post("check", "index", "ok", "索引已自动构建")
            else:
                self.post("check", "index", "ok", "索引已就绪")

            reranker_value = env_values.get("RERANKER_MODEL", ".kode/models/bge-reranker-base")
            reranker_path = resolve_project_path(reranker_value, ".kode/models/bge-reranker-base")
            if (reranker_path / "config.json").exists():
                self.post("check", "model", "ok", "本地重排模型已就绪")
            else:
                self.post("check", "model", "warning", "本地模型缺失，首次加载会尝试联网")

            if env_values.get("LLM_BASE_URL") and env_values.get("LLM_API_KEY"):
                self.post("check", "llm", "ok", "API 已配置")
            else:
                self.post("check", "llm", "warning", "未配置，将使用离线回答")

            self.post("init_done")
            self.post("busy", False)
            self.post("log", "环境自检完成，正在启动服务 ...", "success")
            self.post("auto_start")
        except Exception as exc:
            self.post("log", f"环境自检失败：{exc}", "error")
            self.post("check", "packages", "error", "环境未通过")
            self.post("header", "环境异常")
            self.post("busy", False)

    def _mark_all_checks(self, state: str, text: str) -> None:
        for key in self.check_labels:
            self.post("check", key, state, text)

    def start_service(self) -> None:
        if self.server_starting:
            return
        self.server_starting = True
        self._set_service_state("starting", "正在加载服务与重排模型")
        self._set_busy(True)
        self.start_button.configure(state="disabled")
        threading.Thread(target=self._start_service_worker, name="knowhub-start", daemon=True).start()

    def _start_service_worker(self) -> None:
        try:
            env_values = read_env_file()
            try:
                preferred_port = int(env_values.get("APP_PORT", "8000"))
            except ValueError:
                preferred_port = 8000
            port, url, owned = self.server.start(preferred_port)
            if port != preferred_port:
                self.post("log", f"端口 {preferred_port} 已被占用，自动切换到 {port}。", "warning")
            self.post("log", f"服务进程已启动：{url}", "muted")
            self.post("log", "正在等待模型加载与健康检查 ...", "muted")

            deadline = time.monotonic() + 240
            last_notice = time.monotonic()
            while time.monotonic() < deadline:
                health = probe_knowhub(port, timeout=2.5)
                if health is not None:
                    self.post("server_ready", port, url, owned, health)
                    return
                process = self.server.process
                if process is not None and process.poll() is not None:
                    raise RuntimeError(
                        f"服务进程提前退出，退出码 {process.returncode}。请查看运行日志。"
                    )
                if time.monotonic() - last_notice >= 12:
                    self.post("log", "模型仍在加载，请稍候 ...", "muted")
                    last_notice = time.monotonic()
                time.sleep(1.2)
            raise RuntimeError("等待服务就绪超时；请查看运行日志中的模型加载信息")
        except Exception as exc:
            self.post("server_failed", str(exc))

    def stop_service(self, wait: bool = False, silent: bool = False) -> None:
        if silent:
            self.server.stop()
            return

        def worker() -> None:
            self.post("busy", True, "正在停止服务")
            self.server.stop()
            self.post("server_stopped", "服务已停止")

        if wait:
            self.server.stop()
            return
        threading.Thread(target=worker, name="knowhub-stop", daemon=True).start()

    def open_browser(self) -> None:
        url = self.server_url or (f"http://127.0.0.1:{self.server_port}" if self.server_port else "")
        if url:
            webbrowser.open(url)
        else:
            messagebox.showinfo("尚未启动", "服务尚未就绪，请先启动服务。")

    def rebuild_index(self) -> None:
        if not messagebox.askyesno(
            "重建索引",
            "这会清空当前向量库，然后重新解析 data/knowhub/docs。是否继续？",
        ):
            return

        def worker() -> None:
            self.post("busy", True, "正在重建知识库索引")
            self.post("check", "index", "working", "正在重建")
            try:
                self.server.stop()
                self.post("log", "已停止服务，开始重建知识库索引 ...", "warning")
                exit_code = run_streaming_command(
                    [sys.executable, str(ROOT_DIR / "scripts" / "knowhub_build.py")],
                    ROOT_DIR,
                    lambda line: self.post("log", line, "muted"),
                )
                if exit_code != 0:
                    raise RuntimeError(f"知识库构建失败，退出码 {exit_code}")
                self.post("check", "index", "ok", "索引重建完成")
                self.post("log", "知识库索引重建完成。", "success")
                self.post("busy", False)
                self.post("auto_start")
            except Exception as exc:
                self.post("check", "index", "error", "重建失败")
                self.post("log", f"重建失败：{exc}", "error")
                self.post("busy", False)

        threading.Thread(target=worker, name="knowhub-rebuild", daemon=True).start()

    def clear_log(self) -> None:
        self.log_lines.clear()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _append_log(self, message: str, level: str = "info") -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        rendered = f"[{timestamp}] {message}"
        append_log_file(message)
        self.log_lines.append(rendered)
        if len(self.log_lines) > 1200:
            self.log_lines = self.log_lines[-1200:]
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            for line in self.log_lines:
                self.log_text.insert("end", line + "\n")
            self.log_text.configure(state="disabled")
            return

        self.log_text.configure(state="normal")
        self.log_text.insert("end", rendered + "\n", level if level in {"error", "success", "warning", "muted"} else "")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def fill_provider_preset(self) -> None:
        selected = self.provider_var.get()
        for preset in PROVIDER_PRESETS:
            if preset.name == selected:
                if preset.base_url:
                    self.base_url_var.set(preset.base_url)
                if preset.model:
                    self.model_var.set(preset.model)
                if not self.profile_name_var.get().strip():
                    self.profile_name_var.set(preset.name)
                self.api_status_var.set(f"已填入 {preset.name} 的连接参数，请补充 API Key。")
                self.api_status_label.configure(bg="#eff8ff", fg="#175cd3")
                return

    def toggle_api_key(self) -> None:
        self.key_visible = not self.key_visible
        self.api_key_entry.configure(show="" if self.key_visible else "*")
        self.show_key_button.configure(text="隐藏" if self.key_visible else "显示")

    def _validated_api_values(self) -> dict[str, str] | None:
        name = self.profile_name_var.get().strip()
        base_url = self.base_url_var.get().strip().rstrip("/")
        api_key = self.api_key_var.get().strip()
        model = self.model_var.get().strip()

        if base_url and not re.match(r"^https?://", base_url):
            messagebox.showerror("地址格式错误", "Base URL 需要以 http:// 或 https:// 开头。")
            return None
        if "\n" in api_key or "\r" in api_key:
            messagebox.showerror("密钥格式错误", "API Key 不能包含换行。")
            return None
        if (base_url and not api_key) or (api_key and not base_url):
            if not messagebox.askyesno(
                "配置不完整",
                "Base URL 与 API Key 只填写了一项。继续后服务将使用离线回答，是否保存？",
            ):
                return None
        return {
            "name": name,
            "base_url": base_url,
            "api_key": api_key,
            "model": model,
        }

    def apply_api_config(self) -> None:
        values = self._validated_api_values()
        if values is None:
            return
        try:
            update_env_file(
                {
                    "LLM_BASE_URL": values["base_url"],
                    "LLM_API_KEY": values["api_key"],
                    "LLM_MODEL": values["model"],
                }
            )
        except Exception as exc:
            messagebox.showerror("保存失败", f"无法更新 .env：{exc}")
            return

        self.base_url_var.set(values["base_url"])
        self.current_model_var.set(values["model"] or "离线抽取式回答")
        self.api_status_var.set("配置已写入 .env，正在应用 ...")
        self.api_status_label.configure(bg="#eff8ff", fg="#175cd3")

        def worker() -> None:
            if not self.server.running():
                self.post(
                    "api_result",
                    True,
                    "配置已保存。服务尚未运行，下次启动时生效。",
                )
                return
            try:
                result = post_json(
                    f"{self.server.url_for(self.server.port or 8000)}/admin/llm/reload",
                    {},
                    timeout=45,
                )
            except Exception as exc:
                self.post(
                    "api_result",
                    False,
                    f"配置已保存，但热重载失败：{exc}。重启服务后生效。",
                )
                return
            ready = bool(result.get("llm_ready"))
            message = "API 配置已应用，大模型连接就绪。" if ready else "配置已应用，当前使用离线回答。"
            self.post("api_result", True, message)
            self.post("header", "API 已切换")

        threading.Thread(target=worker, name="knowhub-api-reload", daemon=True).start()

    def save_current_profile(self) -> None:
        values = self._validated_api_values()
        if values is None:
            return
        name = values["name"] or self.provider_var.get().strip() or "我的配置"
        profile = {
            "name": name,
            "base_url": values["base_url"],
            "api_key": values["api_key"],
            "model": values["model"],
        }
        profiles = load_profiles()
        for index, existing in enumerate(profiles):
            if existing["name"] == name:
                profiles[index] = profile
                break
        else:
            profiles.append(profile)
        try:
            save_profiles(profiles)
        except Exception as exc:
            messagebox.showerror("保存失败", f"无法保存常用配置：{exc}")
            return
        self.profile_name_var.set(name)
        self._refresh_profiles()
        self.quick_combo.set(name)
        self.api_status_var.set(f"已保存常用配置：{name}")
        self.api_status_label.configure(bg="#f0fdf4", fg="#087443")
        self.log(f"已保存常用配置：{name}", "success")

    def _selected_profile(self) -> dict[str, str] | None:
        selection = self.profile_tree.selection()
        if not selection:
            return None
        try:
            return self.profiles[int(selection[0])]
        except (ValueError, IndexError):
            return None

    def load_selected_profile(self) -> None:
        profile = self._selected_profile()
        if profile is None:
            messagebox.showinfo("未选择配置", "请先在常用配置列表中选择一项。")
            return
        self.profile_name_var.set(profile["name"])
        self.base_url_var.set(profile["base_url"])
        self.api_key_var.set(profile["api_key"])
        self.model_var.set(profile["model"])
        self.quick_combo.set(profile["name"])
        self.api_status_var.set(f"已载入 {profile['name']}，点击“保存并应用”后生效。")
        self.api_status_label.configure(bg="#eff8ff", fg="#175cd3")

    def apply_selected_profile(self) -> None:
        self.load_selected_profile()
        self.apply_api_config()

    def quick_switch_selected(self) -> None:
        name = self.quick_combo.get().strip()
        if not name:
            messagebox.showinfo("没有常用配置", "请先在“API 配置”页保存一个常用配置。")
            self.notebook.select(self.api_tab)
            return
        profile = next((item for item in self.profiles if item["name"] == name), None)
        if profile is None:
            self._refresh_profiles()
            messagebox.showerror("配置不存在", "常用配置已变化，请重新选择。")
            return
        self.profile_name_var.set(profile["name"])
        self.base_url_var.set(profile["base_url"])
        self.api_key_var.set(profile["api_key"])
        self.model_var.set(profile["model"])
        self.apply_api_config()

    def delete_selected_profile(self) -> None:
        profile = self._selected_profile()
        if profile is None:
            messagebox.showinfo("未选择配置", "请先选择要删除的配置。")
            return
        if not messagebox.askyesno("删除配置", f"确定删除常用配置“{profile['name']}”？"):
            return
        profiles = [item for item in load_profiles() if item["name"] != profile["name"]]
        try:
            save_profiles(profiles)
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc))
            return
        self._refresh_profiles()
        self.api_status_var.set(f"已删除配置：{profile['name']}")
        self.api_status_label.configure(bg="#f8fafc", fg="#475467")

    def enable_offline_mode(self) -> None:
        if not messagebox.askyesno(
            "离线模式",
            "将清空 LLM Base URL、API Key 和模型名称，问答会使用本地抽取式回答。是否继续？",
        ):
            return
        self.base_url_var.set("")
        self.api_key_var.set("")
        self.model_var.set("")
        self.apply_api_config()

    def test_api_connection(self) -> None:
        values = self._validated_api_values()
        if values is None:
            return
        if not values["base_url"] or not values["api_key"] or not values["model"]:
            messagebox.showinfo("配置不完整", "测试连接需要 Base URL、API Key 和模型名称。")
            return

        self.api_status_var.set("正在测试模型连接 ...")
        self.api_status_label.configure(bg="#eff8ff", fg="#175cd3")

        def worker() -> None:
            url = values["base_url"].rstrip("/") + "/chat/completions"
            payload = {
                "model": values["model"],
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
                "temperature": 0,
                "stream": False,
            }
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request = urllib.request.Request(
                url,
                data=data,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {values['api_key']}",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=35) as response:
                    response.read(4096)
                    status = response.status
                self.post(
                    "api_result",
                    True,
                    f"连接成功：HTTP {status}，模型 {values['model']} 可正常调用。",
                )
            except urllib.error.HTTPError as exc:
                body = exc.read(800).decode("utf-8", errors="replace").strip()
                self.post(
                    "api_result",
                    False,
                    f"连接失败：HTTP {exc.code}。{body or exc.reason}",
                )
            except Exception as exc:
                self.post("api_result", False, f"连接失败：{exc}")

        threading.Thread(target=worker, name="knowhub-api-test", daemon=True).start()

    def _drain_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                event_type = event[0]
                payload = event[1:]
                if event_type == "log":
                    self._append_log(payload[0], payload[1] if len(payload) > 1 else "info")
                elif event_type == "check":
                    self._set_check(*payload)
                elif event_type == "busy":
                    self._set_busy(bool(payload[0]), payload[1] if len(payload) > 1 else None)
                elif event_type == "header":
                    text = str(payload[0])
                    self.header_badge.configure(text=text)
                elif event_type == "init_done":
                    self._set_service_state("stopped", "环境就绪，等待启动")
                elif event_type == "auto_start":
                    if not self.server_starting:
                        self.start_service()
                elif event_type == "server_ready":
                    self._server_ready(*payload)
                elif event_type == "server_failed":
                    self._server_failed(str(payload[0]))
                elif event_type == "server_stopped":
                    self.server_starting = False
                    self.server_url = None
                    self.server_port = None
                    self.server_owned = False
                    self.url_var.set("-")
                    self._set_service_state("stopped", str(payload[0]))
                    self.stop_button.configure(state="disabled")
                    self.open_button.configure(state="disabled")
                    self.start_button.configure(state="normal")
                    self._set_busy(False)
                    self.log(str(payload[0]), "success")
                elif event_type == "server_exit":
                    if not self.server_starting and self.server_owned:
                        code = payload[0]
                        self._server_failed(f"服务进程已退出，退出码 {code}")
                elif event_type == "api_result":
                    ok = bool(payload[0])
                    message = str(payload[1])
                    self.api_status_var.set(message)
                    self.api_status_label.configure(
                        bg="#f0fdf4" if ok else "#fff1f0",
                        fg="#087443" if ok else "#b42318",
                    )
                    self.log(message, "success" if ok else "error")
        except queue.Empty:
            pass
        finally:
            self.root.after(80, self._drain_events)

    def close(self) -> None:
        if self.server_owned and self.server.running():
            if not messagebox.askyesno(
                "退出启动中心",
                "服务正在运行。退出时会同时停止服务，是否继续？",
            ):
                return
        try:
            self.server.stop(timeout=5)
        except Exception:
            pass
        self.root.destroy()


def run_self_test() -> int:
    print("project_root:", ROOT_DIR)
    print("venv_python:", VENV_DIR / "Scripts" / "python.exe")
    print("env_exists:", ENV_PATH.exists())
    print("profiles:", len(load_profiles()))
    values = read_env_file()
    print("llm_base_url:", values.get("LLM_BASE_URL", ""))
    print("llm_model:", values.get("LLM_MODEL", ""))
    print("llm_api_key_configured:", bool(values.get("LLM_API_KEY")))
    missing = missing_runtime_modules()
    print("missing_modules:", [name for name, _ in missing])
    return 0 if not missing else 1


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--self-test", action="store_true")
    args, _unknown = parser.parse_known_args()
    if args.self_test:
        return run_self_test()

    root = tk.Tk()
    LauncherApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        error_text = traceback.format_exc()
        append_log_file("启动中心发生未处理异常")
        append_log_file(error_text)
        try:
            error_root = tk.Tk()
            error_root.withdraw()
            messagebox.showerror(
                "启动中心异常",
                f"启动中心发生错误，详情已写入：\n{LOG_PATH}\n\n{error_text[-1200:]}",
                parent=error_root,
            )
            error_root.destroy()
        except Exception:
            pass
        raise
