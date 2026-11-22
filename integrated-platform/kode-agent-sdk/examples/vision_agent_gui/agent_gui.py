import io
import os
import shutil
import subprocess
import threading
from pathlib import Path
from urllib.parse import quote
from typing import Any, Dict, List, Optional

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, scrolledtext

from PIL import Image, ImageTk

from vision_client import VisionBridgeClient, VisionBridgeError
from config import CONFIG

def configure_chinese_font(root):
    try:
        families = set(tkfont.families(root))
        candidates = [
            "Noto Sans CJK SC",
            "Noto Sans SC",
            "WenQuanYi Zen Hei",
            "Microsoft YaHei",
            "SimHei",
            "Arial Unicode MS",
        ]
        chosen = None
        for name in candidates:
            if name in families:
                chosen = name
                break

        if chosen:
            for font_name in ["TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkFixedFont"]:
                try:
                    f = tkfont.nametofont(font_name)
                    f.configure(family=chosen, size=10)
                except Exception:
                    pass
    except Exception:
        pass

def safe_open_url(url: str) -> Optional[str]:
    """
    尽量打开 URL；如果当前环境没有 GUI 浏览器，则返回提示字符串。
    """
    # Linux 优先 xdg-open
    xdg_open = shutil.which("xdg-open")
    if xdg_open:
        try:
            subprocess.Popen([xdg_open, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return None
        except Exception as e:
            return f"无法用 xdg-open 打开：{e}"

    # Windows/macOS fallback
    try:
        import webbrowser
        ok = webbrowser.open(url)
        if ok:
            return None
        return "系统未配置可用默认浏览器"
    except Exception as e:
        return f"打开失败：{e}"

class AgentGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Agent GUI 2.0")
        self.root.geometry("1700x1020")
        self.root.minsize(1400, 860)

        configure_chinese_font(self.root)

        self.client = VisionBridgeClient()

        self.current_run_id: Optional[str] = None
        self.current_latest_info: Dict[str, Any] = {}
        self.current_bundle: Dict[str, Any] = {}
        self.current_summary: Dict[str, Any] = {}
        self.current_report_md: str = ""
        self.current_chart_items: List[Dict[str, Any]] = []
        self.current_runs: List[Dict[str, Any]] = []

        self.chart_imgtk = None

        self._build_ui()
        self._set_status("正在连接视觉桥梁...")
        self._start_background(self._bootstrap_load_latest)

    # -------------------------
    # UI
    # -------------------------
    def _build_ui(self):
        # 顶层：左右分区
        main = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(main, padding=10)
        right = ttk.Frame(main, padding=10)
        main.add(left, weight=2)
        main.add(right, weight=5)

        # 左侧：控制 + runs + summary
        control = ttk.LabelFrame(left, text="连接与控制", padding=10)
        control.pack(fill=tk.X)

        self.status_var = tk.StringVar(value="未连接")
        self.base_url_var = tk.StringVar(value=f"桥梁地址：{self.client.base_url}")

        ttk.Label(control, textvariable=self.base_url_var).grid(row=0, column=0, sticky="w")
        ttk.Label(control, textvariable=self.status_var, foreground="blue").grid(row=1, column=0, sticky="w", pady=(4, 0))

        btns = ttk.Frame(control)
        btns.grid(row=0, column=1, rowspan=2, sticky="e")

        ttk.Button(btns, text="健康检查", command=self.health_check).pack(side=tk.LEFT, padx=3)
        ttk.Button(btns, text="刷新 runs", command=self.refresh_runs).pack(side=tk.LEFT, padx=3)
        ttk.Button(btns, text="加载最新", command=self.load_latest).pack(side=tk.LEFT, padx=3)
        ttk.Button(btns, text="加载选中", command=self.load_selected_run).pack(side=tk.LEFT, padx=3)

        control.columnconfigure(0, weight=1)

        # runs 列表
        run_frame = ttk.LabelFrame(left, text="运行列表", padding=10)
        run_frame.pack(fill=tk.BOTH, expand=True, pady=10)

        self.run_tree = ttk.Treeview(
            run_frame,
            columns=("run_id", "current", "bundle", "report", "charts"),
            show="headings",
            height=15,
        )
        for col, txt, width in [
            ("run_id", "Run ID", 240),
            ("current", "current", 70),
            ("bundle", "bundle", 70),
            ("report", "report", 70),
            ("charts", "charts", 70),
        ]:
            self.run_tree.heading(col, text=txt)
            self.run_tree.column(col, width=width, anchor="center" if col != "run_id" else "w")

        self.run_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        run_scroll = ttk.Scrollbar(run_frame, orient=tk.VERTICAL, command=self.run_tree.yview)
        self.run_tree.configure(yscrollcommand=run_scroll.set)
        run_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.run_tree.bind("<<TreeviewSelect>>", self._on_run_selected)
        self.run_tree.bind("<Double-Button-1>", lambda e: self.load_selected_run())

        # 概览
        summary_frame = ttk.LabelFrame(left, text="当前 Run 摘要", padding=10)
        summary_frame.pack(fill=tk.BOTH, expand=False)

        self.summary_text = scrolledtext.ScrolledText(summary_frame, height=18, wrap=tk.WORD)
        self.summary_text.pack(fill=tk.BOTH, expand=True)

        # 右侧：Notebook
        nb = ttk.Notebook(right)
        nb.pack(fill=tk.BOTH, expand=True)

        # 报告页
        report_tab = ttk.Frame(nb, padding=10)
        nb.add(report_tab, text="报告")

        self.report_text = scrolledtext.ScrolledText(report_tab, wrap=tk.WORD)
        self.report_text.pack(fill=tk.BOTH, expand=True)

        # 图表页
        chart_tab = ttk.Frame(nb, padding=10)
        nb.add(chart_tab, text="图表")

        chart_toolbar = ttk.Frame(chart_tab)
        chart_toolbar.pack(fill=tk.X, pady=(0, 8))

        ttk.Button(chart_toolbar, text="刷新图表", command=self.load_charts).pack(side=tk.LEFT)
        ttk.Button(chart_toolbar, text="打开图表", command=self.open_selected_chart_url).pack(side=tk.LEFT, padx=8)
        ttk.Button(chart_toolbar, text="复制图表链接", command=self.copy_selected_chart_url).pack(side=tk.LEFT, padx=8)

        chart_split = ttk.PanedWindow(chart_tab, orient=tk.HORIZONTAL)
        chart_split.pack(fill=tk.BOTH, expand=True)

        chart_list_frame = ttk.LabelFrame(chart_split, text="图表列表", padding=8)
        chart_preview_frame = ttk.LabelFrame(chart_split, text="图表预览", padding=8)
        chart_split.add(chart_list_frame, weight=1)
        chart_split.add(chart_preview_frame, weight=4)

        self.chart_list = tk.Listbox(chart_list_frame, height=20)
        self.chart_list.pack(fill=tk.BOTH, expand=True)
        self.chart_list.bind("<<ListboxSelect>>", self._on_chart_selected)
        self.chart_list.bind("<Double-Button-1>", self._on_chart_double_click)

        self.chart_info_var = tk.StringVar(value="请选择一个图表查看预览")
        ttk.Label(chart_preview_frame, textvariable=self.chart_info_var).pack(anchor="w", pady=(0, 8))

        self.chart_preview_label = ttk.Label(chart_preview_frame, text="图表预览区", anchor="center")
        self.chart_preview_label.pack(fill=tk.BOTH, expand=True)

        # 问答页
        qa_tab = ttk.Frame(nb, padding=10)
        nb.add(qa_tab, text="问答")

        qa_top = ttk.LabelFrame(qa_tab, text="输入问题（支持中文、多行）", padding=10)
        qa_top.pack(fill=tk.X)

        # 用 Text 替换 Entry，中文输入更稳
        self.question_text = tk.Text(qa_top, height=4, wrap=tk.WORD)
        self.question_text.pack(fill=tk.X, expand=True)
        self.question_text.insert("1.0", "请总结这批图片的结果，并给出建议。")

        qa_btns = ttk.Frame(qa_top)
        qa_btns.pack(fill=tk.X, pady=(8, 0))

        ttk.Button(qa_btns, text="发送", command=self.ask_agent).pack(side=tk.LEFT)
        ttk.Button(qa_btns, text="清空", command=lambda: self.question_text.delete("1.0", tk.END)).pack(side=tk.LEFT, padx=8)

        # 快捷提问
        quick_frame = ttk.LabelFrame(qa_tab, text="快捷提问", padding=10)
        quick_frame.pack(fill=tk.X, pady=10)

        quick_questions = [
            "帮我总结这次 run 的整体情况",
            "哪个 ROI 最容易出问题？",
            "为什么 NG 比较多？",
            "给我 3 条最重要的改进建议",
        ]
        for q in quick_questions:
            ttk.Button(quick_frame, text=q, command=lambda qq=q: self._fill_question(qq)).pack(
                side=tk.LEFT, padx=5, pady=2
            )

        ans_frame = ttk.LabelFrame(qa_tab, text="Agent 回复", padding=10)
        ans_frame.pack(fill=tk.BOTH, expand=True)

        self.answer_text = scrolledtext.ScrolledText(ans_frame, wrap=tk.WORD)
        self.answer_text.pack(fill=tk.BOTH, expand=True)

        # 日志页
        log_tab = ttk.Frame(nb, padding=10)
        nb.add(log_tab, text="日志")

        self.log_text = scrolledtext.ScrolledText(log_tab, wrap=tk.WORD)
        self.log_text.pack(fill=tk.BOTH, expand=True)

    # -------------------------
    # 工具
    # -------------------------
    def _fill_question(self, text: str):
        self.question_text.delete("1.0", tk.END)
        self.question_text.insert("1.0", text)

    def _set_status(self, msg: str):
        def _do():
            self.status_var.set(msg)
            self._log(msg)
        self.root.after(0, _do)

    def _log(self, msg: str):
        try:
            self.log_text.insert(tk.END, msg + "\n")
            self.log_text.see(tk.END)
        except Exception:
            pass

    def _set_text(self, widget, text: str):
        def _do():
            widget.delete("1.0", tk.END)
            widget.insert(tk.END, text)
        self.root.after(0, _do)

    def _set_charts(self, items: List[Dict[str, Any]]):
        def _do():
            self.chart_list.delete(0, tk.END)
            for idx, item in enumerate(items, 1):
                name = item.get("name", f"chart_{idx}")
                src = item.get("source", "")
                suffix = f" [{src}]" if src else ""
                self.chart_list.insert(tk.END, f"{idx}. {name}{suffix}")
        self.root.after(0, _do)

    def _clear_runs(self):
        def _do():
            for item in self.run_tree.get_children():
                self.run_tree.delete(item)
        self.root.after(0, _do)

    def _start_background(self, func, *args, **kwargs):
        th = threading.Thread(target=func, args=args, kwargs=kwargs, daemon=True)
        th.start()

    def _safe_run_api(self, func, run_id: str, default=None, warn_list: Optional[List[str]] = None):
        try:
            return func(run_id)
        except Exception as e:
            if warn_list is not None:
                warn_list.append(f"{func.__name__}: {e}")
            return default

    def _normalize_chart_item(self, raw: Any, run_id: str) -> Dict[str, Any]:
        if isinstance(raw, dict):
            name = raw.get("name") or raw.get("filename") or "chart"
            rel_path = raw.get("rel_path") or ""
            file_url = raw.get("file_url") or raw.get("url") or ""
            return {
                "name": name,
                "rel_path": rel_path,
                "file_url": file_url,
                "source": raw.get("source", ""),
                "raw": raw,
            }

        if isinstance(raw, str):
            s = raw.strip()
            if not s:
                return {"name": "chart", "rel_path": "", "file_url": "", "source": "", "raw": raw}

            normalized = s.replace("\\", "/")
            name = Path(normalized).name or "chart"
            rel_path = ""
            file_url = ""

            token = f"/{run_id}/"
            if token in normalized:
                rel_path = normalized.split(token, 1)[1]
                file_url = f"/run/{quote(run_id)}/file?rel_path={quote(rel_path)}"
            elif normalized.startswith("http://") or normalized.startswith("https://"):
                file_url = normalized

            return {
                "name": name,
                "rel_path": rel_path,
                "file_url": file_url,
                "source": "legacy",
                "raw": raw,
            }

        return {"name": "chart", "rel_path": "", "file_url": "", "source": "", "raw": raw}

    def _normalize_chart_items(self, raw_items: Any, run_id: str) -> List[Dict[str, Any]]:
        if not isinstance(raw_items, list):
            return []
        return [self._normalize_chart_item(raw, run_id) for raw in raw_items]

    # -------------------------
    # 启动与加载
    # -------------------------
    def health_check(self):
        self._start_background(self._health_check_bg)

    def _health_check_bg(self):
        try:
            info = self.client.health()
            self._set_status(f"桥梁健康：{info.get('service', 'unknown')} | {info.get('base_dir', '')}")
        except Exception as e:
            self._set_status(f"健康检查失败：{e}")
            messagebox.showerror("错误", str(e))

    def _bootstrap_load_latest(self):
        try:
            self.client.wait_until_ready(timeout_sec=120, interval_sec=3)
            self._set_status(f"桥梁已连接: {self.client.base_url}")
            self._start_background(self.refresh_runs, True)
            if CONFIG.auto_load_latest:
                self._start_background(self.load_latest, True)
        except Exception as e:
            self._set_status(f"连接失败，5 秒后重试: {e}")
            self.root.after(5000, lambda: self._start_background(self._bootstrap_load_latest))

    def refresh_runs(self, silent: bool = False):
        try:
            info = self.client.runs()
            runs = info.get("runs", [])
            self.current_runs = runs

            self._clear_runs()
            for r in runs:
                self.run_tree.insert(
                    "",
                    tk.END,
                    values=(
                        r.get("run_id", ""),
                        "Y" if r.get("has_current_json") else "N",
                        "Y" if r.get("has_bundle") else "N",
                        "Y" if r.get("has_report_json") else "N",
                        "Y" if r.get("has_charts") else "N",
                    ),
                )

            if not silent:
                self._set_status(f"已刷新 runs：{len(runs)} 个")
        except Exception as e:
            self._set_status(f"刷新 runs 失败: {e}")
            if not silent:
                messagebox.showerror("错误", str(e))

    def load_latest(self, silent: bool = False):
        try:
            latest = self.client.latest()
            self.current_latest_info = latest
            run_id = latest.get("latest_run_id")
            if not run_id:
                raise VisionBridgeError("latest 接口未返回 latest_run_id")

            self.current_run_id = run_id
            self._set_status(f"加载 latest: {run_id}")
            self.load_run(run_id, silent=silent)
            self._select_run_in_tree(run_id)
        except Exception as e:
            self._set_status(f"加载 latest 失败: {e}")
            if not silent:
                messagebox.showerror("错误", str(e))

    def _select_run_in_tree(self, run_id: str):
        def _do():
            for item in self.run_tree.get_children():
                vals = self.run_tree.item(item, "values")
                if vals and vals[0] == run_id:
                    self.run_tree.selection_set(item)
                    self.run_tree.see(item)
                    break
        self.root.after(0, _do)

    def _on_run_selected(self, event=None):
        sel = self.run_tree.selection()
        if not sel:
            return
        item = sel[0]
        vals = self.run_tree.item(item, "values")
        if not vals:
            return
        self.current_run_id = vals[0]

    def load_selected_run(self):
        sel = self.run_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在运行列表中选择一个 run。")
            return
        item = sel[0]
        vals = self.run_tree.item(item, "values")
        if not vals:
            return
        run_id = vals[0]
        self.current_run_id = run_id
        self._set_status(f"正在加载: {run_id}")
        self._start_background(self.load_run, run_id)

    def load_run(self, run_id: str, silent: bool = False):
        warnings: List[str] = []
        try:
            current_pack = self._safe_run_api(self.client.run_current, run_id, default={"ok": True, "current": {}}, warn_list=warnings) or {}
            summary_pack = self._safe_run_api(self.client.run_summary, run_id, default={"ok": True, "summary": {}}, warn_list=warnings) or {}
            bundle_pack = self._safe_run_api(self.client.run_bundle, run_id, default={"ok": True, "bundle": {}}, warn_list=warnings) or {}
            report_md_pack = self._safe_run_api(self.client.run_report_md, run_id, default={"ok": True, "content": ""}, warn_list=warnings) or {}
            charts_pack = self._safe_run_api(self.client.run_charts, run_id, default={"ok": True, "charts": []}, warn_list=warnings) or {}
            files_pack = self._safe_run_api(self.client.run_files, run_id, default={"ok": True, "files": {}}, warn_list=warnings) or {}

            self.current_summary = summary_pack
            self.current_bundle = bundle_pack.get("bundle", bundle_pack) if isinstance(bundle_pack, dict) else {}
            self.current_report_md = report_md_pack.get("content", "") if isinstance(report_md_pack, dict) else str(report_md_pack)

            raw_charts = charts_pack.get("charts", []) if isinstance(charts_pack, dict) else []
            self.current_chart_items = self._normalize_chart_items(raw_charts, run_id)

            summary_text = self._build_summary_text(
                run_id=run_id,
                current_pack=current_pack,
                summary_pack=summary_pack,
                bundle_pack=bundle_pack,
                files_pack=files_pack,
                warnings=warnings,
            )
            self._set_text(self.summary_text, summary_text)
            self._set_text(self.report_text, self.current_report_md or "无报告内容。")
            self._set_charts(self.current_chart_items)

            if self.current_chart_items:
                self.root.after(250, lambda: self._preview_chart_index(0))
            else:
                self.root.after(0, lambda: self._show_chart_placeholder("当前 run 没有可预览图表。"))

            if not silent:
                if warnings:
                    self._set_status(f"已加载 run: {run_id}（部分接口缺失，已自动降级）")
                else:
                    self._set_status(f"已加载 run: {run_id}")

        except Exception as e:
            self._set_status(f"加载 run 失败: {e}")
            if not silent:
                messagebox.showerror("错误", str(e))

    def _build_summary_text(
        self,
        run_id: str,
        current_pack: Dict[str, Any],
        summary_pack: Dict[str, Any],
        bundle_pack: Dict[str, Any],
        files_pack: Dict[str, Any],
        warnings: List[str],
    ) -> str:
        lines = []
        lines.append(f"Run ID: {run_id}")
        lines.append("")

        current = current_pack.get("current", {}) if isinstance(current_pack, dict) else {}
        summary = summary_pack.get("summary", {}) if isinstance(summary_pack, dict) else {}
        bundle = bundle_pack.get("bundle", bundle_pack) if isinstance(bundle_pack, dict) else {}

        lines.append("【运行摘要】")
        lines.append(f"run_dir: {summary_pack.get('run_dir', bundle_pack.get('run_dir', '')) if isinstance(summary_pack, dict) else ''}")
        lines.append(f"summary_source: {summary_pack.get('source', 'unknown') if isinstance(summary_pack, dict) else 'unknown'}")

        if summary and isinstance(summary, dict):
            lines.append(f"总数: {summary.get('total', summary.get('total_count', 0))}")
            lines.append(f"结果分布: {summary.get('result_distribution', {})}")
            lines.append(f"来源模式分布: {summary.get('source_mode_distribution', {})}")
            lines.append(f"异常耳朵分布: {summary.get('abnormal_ear_distribution', {})}")
            lines.append(f"平均置信度: {summary.get('avg_conf_by_result', {})}")
        else:
            lines.append("总数: 0")
            lines.append("结果分布: {}")
            lines.append("来源模式分布: {}")
            lines.append("异常耳朵分布: {}")
            lines.append("平均置信度: {}")

        lines.append("")

        if current and isinstance(current, dict):
            lines.append("【当前任务信息】")
            for k in ["run_id", "created_at", "input_path", "mode", "image_count", "vision_model"]:
                if k in current:
                    lines.append(f"- {k}: {current.get(k)}")
            lines.append("")

        gt_metrics = summary_pack.get("gt_metrics", {})
        if isinstance(gt_metrics, dict) and gt_metrics.get("available"):
            lines.append("【GT 评估】")
            lines.append(f"- 标注样本数: {gt_metrics.get('total', 0)}")
            lines.append(f"- 正确数: {gt_metrics.get('correct', 0)}")
            lines.append(f"- 准确率: {gt_metrics.get('accuracy', 0.0):.4f}")
            lines.append(f"- OK 指标: {gt_metrics.get('ok_metrics', {})}")
            lines.append(f"- NG 指标: {gt_metrics.get('ng_metrics', {})}")
            lines.append("")

        roi_stats = summary_pack.get("roi_stats", [])
        if isinstance(roi_stats, list) and roi_stats:
            lines.append("【ROI 统计】")
            for item in roi_stats:
                if not isinstance(item, dict):
                    continue
                lines.append(
                    f"- {item.get('roi_name', '')}: "
                    f"ng_count={item.get('ng_count', 0)}, "
                    f"ng_rate={item.get('ng_rate', 0.0):.4f}, "
                    f"avg_conf={item.get('avg_conf', 0.0):.4f}"
                )
            lines.append("")

        recommendations = summary.get("recommendations", []) if isinstance(summary, dict) else []
        if recommendations:
            lines.append("【建议】")
            if isinstance(recommendations, list):
                for rec in recommendations:
                    lines.append(f"- {rec}")
            else:
                lines.append(str(recommendations))
            lines.append("")

        if warnings:
            lines.append("【接口降级提示】")
            for w in warnings:
                lines.append(f"- {w}")
            lines.append("")

        lines.append("【图表】")
        if self.current_chart_items:
            for item in self.current_chart_items:
                lines.append(f"- {item.get('name', '')} | {item.get('source', '')} | {item.get('rel_path', '')}")
        else:
            lines.append("- 当前没有图表。")
        lines.append("")

        if files_pack.get("files"):
            lines.append("【关键文件】")
            for k, v in files_pack["files"].items():
                lines.append(f"- {k}: {v}")

        if isinstance(bundle, dict) and bundle:
            lines.append("")
            lines.append("【Bundle 概览】")
            lines.append(f"- keys: {list(bundle.keys())}")

        return "\n".join(lines)

    # -------------------------
    # 图表
    # -------------------------
    def _on_chart_selected(self, event=None):
        sel = self.chart_list.curselection()
        if not sel:
            return
        idx = sel[0]
        self._preview_chart_index(idx)

    def _on_chart_double_click(self, event=None):
        self.open_selected_chart_url()

    def _show_chart_placeholder(self, text: str):
        def _do():
            self.chart_preview_label.config(image="", text=text)
            self.chart_info_var.set(text)
        self.root.after(0, _do)

    def _preview_chart_index(self, idx: int):
        if idx < 0 or idx >= len(self.current_chart_items):
            return
        chart_item = self.current_chart_items[idx]
        self._start_background(self._preview_chart_bg, chart_item)

    def _preview_chart_bg(self, chart_item: Dict[str, Any]):
        try:
            if not self.current_run_id:
                return

            name = chart_item.get("name", "")
            rel_path = chart_item.get("rel_path", "")
            file_url = chart_item.get("file_url", "")

            self._set_status(f"正在加载图表: {name}")

            if file_url:
                img_bytes = self.client.download_file(file_url)
            elif rel_path:
                url = f"/run/{quote(self.current_run_id)}/file?rel_path={quote(rel_path)}"
                img_bytes = self.client.download_file(url)
            else:
                raise VisionBridgeError("当前图表没有可下载地址")

            image = Image.open(io.BytesIO(img_bytes)).convert("RGB")
            image.thumbnail((1200, 780))

            def _do(img=image, nm=name, rp=rel_path):
                photo = ImageTk.PhotoImage(img)
                self.chart_imgtk = photo
                self.chart_preview_label.config(image=self.chart_imgtk, text="")
                self.chart_info_var.set(f"{nm} | {rp if rp else '(无相对路径)'}")
                self._set_status(f"图表已加载: {nm}")

            self.root.after(0, _do)

        except Exception as e:
            err_msg = str(e)

            def _do(msg=err_msg):
                self.chart_preview_label.config(image="", text=f"图表预览失败：{msg}")
                self.chart_info_var.set("预览失败")

            self.root.after(0, _do)

    def load_charts(self):
        if not self.current_run_id:
            messagebox.showinfo("提示", "请先加载一个 run。")
            return
        self._start_background(self._load_charts_bg, self.current_run_id)

    def _load_charts_bg(self, run_id: str):
        try:
            charts_pack = self.client.run_charts(run_id)
            raw_charts = charts_pack.get("charts", [])
            self.current_chart_items = self._normalize_chart_items(raw_charts, run_id)
            self._set_charts(self.current_chart_items)
            self._set_status(f"图表已刷新: {run_id}")

            if self.current_chart_items:
                self.root.after(250, lambda: self._preview_chart_index(0))
            else:
                self.root.after(0, lambda: self._show_chart_placeholder("当前 run 没有图表。"))

        except Exception as e:
            self._set_status(f"刷新图表失败: {e}")

    def open_selected_chart_url(self):
        sel = self.chart_list.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先选择一个图表。")
            return

        idx = sel[0]
        if idx < 0 or idx >= len(self.current_chart_items):
            return

        chart = self.current_chart_items[idx]
        url = chart.get("file_url", "")
        rel_path = chart.get("rel_path", "")

        if not url and rel_path and self.current_run_id:
            url = f"/run/{quote(self.current_run_id)}/file?rel_path={quote(rel_path)}"

        if not url:
            messagebox.showinfo("提示", "这个图表没有可打开的 URL。")
            return

        full_url = self.client._url(url)
        err = safe_open_url(full_url)
        if err:
            self.root.clipboard_clear()
            self.root.clipboard_append(full_url)
            self.root.update()
            messagebox.showwarning("提示", f"{err}\n\n已复制链接到剪贴板：\n{full_url}")

    def copy_selected_chart_url(self):
        sel = self.chart_list.curselection()
        if not sel:
            messagebox.showinfo("提示", "请先选择一个图表。")
            return

        idx = sel[0]
        if idx < 0 or idx >= len(self.current_chart_items):
            return

        chart = self.current_chart_items[idx]
        url = chart.get("file_url", "")
        rel_path = chart.get("rel_path", "")
        if not url and rel_path and self.current_run_id:
            url = f"/run/{quote(self.current_run_id)}/file?rel_path={quote(rel_path)}"

        if not url:
            messagebox.showinfo("提示", "没有可复制的图表链接。")
            return

        full_url = self.client._url(url)
        self.root.clipboard_clear()
        self.root.clipboard_append(full_url)
        self.root.update()
        self._set_status("图表链接已复制到剪贴板")

    # -------------------------
    # 问答
    # -------------------------
    def ask_agent(self):
        question = self.question_text.get("1.0", tk.END).strip()
        if not question:
            messagebox.showinfo("提示", "请输入问题。")
            return
        if not self.current_run_id:
            messagebox.showinfo("提示", "请先加载一个 run。")
            return

        self._set_status("正在请求 Agent 回复...")
        self._start_background(self._ask_bg, question, self.current_run_id)

    def _ask_bg(self, question: str, run_id: str):
        try:
            resp = self.client.ask(question=question, run_id=run_id, top_n=20)

            analysis = {}
            if isinstance(resp, dict):
                analysis = resp.get("analysis", {}) or {}
                answer = resp.get("answer", "") or analysis.get("answer_text", "")
                summary_text = resp.get("summary_text", "") or analysis.get("summary_text", "")
            else:
                answer = str(resp)
                summary_text = ""

            text = []
            text.append(f"问题：{question}")
            text.append(f"run_id：{run_id}")
            text.append("")
            if summary_text:
                text.append("【分析摘要】")
                text.append(summary_text)
                text.append("")
            text.append("【Agent 回复】")
            text.append(answer if answer else str(analysis))

            self._set_text(self.answer_text, "\n".join(text))
            self._set_status("Agent 回复已返回")

        except Exception as e:
            self._set_status(f"问答失败: {e}")
            self._set_text(self.answer_text, f"问答失败:\n{e}")

    # -------------------------
    # 自动刷新
    # -------------------------
    def start_auto_refresh(self):
        def loop():
            try:
                self.refresh_runs(silent=True)
            except Exception:
                pass
            self.root.after(CONFIG.refresh_interval_sec * 1000, loop)

        self.root.after(CONFIG.refresh_interval_sec * 1000, loop)

def main():
    root = tk.Tk()
    app = AgentGUI(root)
    app.start_auto_refresh()
    root.mainloop()

if __name__ == "__main__":
    main()