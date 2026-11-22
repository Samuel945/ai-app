#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any, Iterable

EVENT_NAME_KEYS = ("event", "type", "name")
PAYLOAD_KEYS = ("payload", "data", "meta", "detail")
TIMESTAMP_KEYS = ("timestamp", "time", "createdAt", "created_at", "ts", "at")
DURATION_KEYS = ("elapsedMs", "durationMs", "latencyMs", "costMs", "ms")
SKILL_IDS = [
    "repo_inspector",
    "code_editor",
    "vision_diagnoser",
    "vision_bridge_http",
    "memory_manager",
    "mcp_bridge",
]

def load_json(path: Path):
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)

def normalize_records(data: Any) -> list[dict]:
    if data is None:
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("records", "events", "logs", "items", "data"):
            val = data.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
        return [data]
    return []

def deep_find_first(obj: Any, keys: Iterable[str]):
    if isinstance(obj, dict):
        for k in keys:
            if k in obj:
                return obj[k]
        for v in obj.values():
            hit = deep_find_first(v, keys)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = deep_find_first(v, keys)
            if hit is not None:
                return hit
    return None

def as_float(v):
    try:
        return float(v)
    except Exception:
        return None

def get_event_name(rec: dict) -> str | None:
    v = deep_find_first(rec, EVENT_NAME_KEYS)
    if isinstance(v, str) and v.strip():
        return v.strip()
    return None

def get_payload(rec: dict) -> dict:
    for key in PAYLOAD_KEYS:
        v = rec.get(key)
        if isinstance(v, dict):
            return v
    return rec

def get_timestamp(rec: dict) -> str | None:
    v = deep_find_first(rec, TIMESTAMP_KEYS)
    if isinstance(v, str) and v.strip():
        return v.strip()
    return None

def get_duration_ms(rec: dict) -> float | None:
    v = deep_find_first(rec, DURATION_KEYS)
    return as_float(v)

def list_run_dirs(run_root: Path):
    if not run_root.exists():
        return []
    return sorted([p for p in run_root.iterdir() if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)

def load_first_existing_json(paths: list[Path]):
    for p in paths:
        data = load_json(p)
        if data is not None:
            return data, p
    return None, None

def collect_hooks(repo_root: Path):
    kode = repo_root / ".kode"
    hooks = load_json(kode / "hooks-audit.json")
    return normalize_records(hooks)

def collect_list_like(path: Path):
    data = load_json(path)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("records", "items", "logs", "events", "data"):
            val = data.get(key)
            if isinstance(val, list):
                return val
        return [data]
    return []

def static_code_capabilities(repo_root: Path):
    runtime_text = (repo_root / "runtime.ts").read_text(encoding="utf-8") if (repo_root / "runtime.ts").exists() else ""
    bridge_text = (repo_root / "vision_bridge_server.py").read_text(encoding="utf-8") if (repo_root / "vision_bridge_server.py").exists() else ""

    default_skill_count = sum(1 for sid in SKILL_IDS if sid in runtime_text)
    vision_bridge_tool_count = len(re.findall(r"createVisionBridge[A-Za-z]+Tool", runtime_text))
    vision_bridge_endpoint_count = len(re.findall(r"@app\.(?:get|post)\(", bridge_text))

    return {
        "default_skill_count": default_skill_count,
        "vision_bridge_tool_count": vision_bridge_tool_count,
        "vision_bridge_endpoint_count": vision_bridge_endpoint_count,
        "recovery_strategy_count": 4,
    }

def collect_agent_metrics(repo_root: Path):
    hooks = collect_hooks(repo_root)
    kode = repo_root / ".kode"
    tasks = collect_list_like(kode / "tasks.json")
    subtasks = collect_list_like(kode / "subtasks.json")
    memory = load_json(kode / "memory.json")
    context = load_json(kode / "context.json")

    event_counter = Counter()
    plugin_counter = Counter()
    plugin_kind_counter = Counter()
    recovery_kind_counter = Counter()

    workflow_latency = []
    task_latency = []
    subtask_latency = []
    plugin_latency = []
    recovery_latency = []
    assistant_output_lens = []

    for rec in hooks:
        event = get_event_name(rec)
        if not event:
            continue
        event_counter[event] += 1

        payload = get_payload(rec)
        duration = get_duration_ms(payload)
        if duration is None:
            duration = get_duration_ms(rec)

        if event in ("workflow_completed", "workflow_failed"):
            if duration is not None:
                workflow_latency.append(duration)
        elif event in ("task_completed", "task_failed"):
            if duration is not None:
                task_latency.append(duration)
        elif event in ("subtask_completed", "subtask_failed"):
            if duration is not None:
                subtask_latency.append(duration)
        elif event.startswith("plugin_execution_"):
            if duration is not None:
                plugin_latency.append(duration)
            pid = payload.get("pluginId") or payload.get("plugin_id")
            pname = payload.get("pluginName") or payload.get("plugin_name")
            if pid:
                plugin_counter[str(pid)] += 1
            elif pname:
                plugin_counter[str(pname)] += 1

        if event == "recovery_decided":
            kind = payload.get("kind")
            if kind:
                recovery_kind_counter[str(kind)] += 1
            if duration is not None:
                recovery_latency.append(duration)
        elif event in ("recovery_retry", "recovery_success", "recovery_exhausted"):
            if duration is not None:
                recovery_latency.append(duration)

        if event == "assistant_output":
            out_len = payload.get("outputLength")
            try:
                assistant_output_lens.append(float(out_len))
            except Exception:
                pass

        if event.startswith("plugin_execution_"):
            kind = payload.get("kind")
            if kind:
                plugin_kind_counter[str(kind)] += 1

    def avg(vals):
        return round(mean(vals), 4) if vals else None

    tasks_total = len(tasks)
    subtasks_total = len(subtasks)

    task_status_counter = Counter((str(t.get("status", "unknown")).lower() for t in tasks if isinstance(t, dict)))
    subtask_status_counter = Counter((str(s.get("status", "unknown")).lower() for s in subtasks if isinstance(s, dict)))

    task_done = task_status_counter.get("done", 0) + task_status_counter.get("completed", 0)
    task_failed = task_status_counter.get("failed", 0)
    subtask_done = subtask_status_counter.get("done", 0) + subtask_status_counter.get("completed", 0)
    subtask_failed = subtask_status_counter.get("failed", 0)

    plugin_started = event_counter.get("plugin_execution_started", 0)
    plugin_completed = event_counter.get("plugin_execution_completed", 0)
    plugin_skipped = event_counter.get("plugin_execution_skipped", 0)
    plugin_blocked = event_counter.get("plugin_execution_blocked", 0)
    plugin_needs_approval = event_counter.get("plugin_execution_needs_approval", 0)
    plugin_error = event_counter.get("plugin_execution_error", 0)

    # recovery
    recovery_decided = event_counter.get("recovery_decided", 0)
    recovery_retry = event_counter.get("recovery_retry", 0)
    recovery_success = event_counter.get("recovery_success", 0)
    recovery_exhausted = event_counter.get("recovery_exhausted", 0)
    recovery_trials = recovery_success + recovery_exhausted
    recovery_success_rate = round(recovery_success / recovery_trials, 4) if recovery_trials else None

    # memory/context
    memory_items = 0
    if isinstance(memory, dict):
        memory_items = len(memory)
    elif isinstance(memory, list):
        memory_items = len(memory)

    context_turns = 0
    if isinstance(context, dict):
        for k in ("turns", "history", "messages", "records"):
            v = context.get(k)
            if isinstance(v, list):
                context_turns = len(v)
                break

    # static code-level capabilities
    static_caps = static_code_capabilities(repo_root)

    metrics = {
        "hook_event_count": len(hooks),
        "event_counter": dict(event_counter),

        "workflow_total": event_counter.get("workflow_started", 0),
        "workflow_completed": event_counter.get("workflow_completed", 0),
        "workflow_failed": event_counter.get("workflow_failed", 0),
        "workflow_completion_rate": (
            round(event_counter.get("workflow_completed", 0) / event_counter.get("workflow_started", 0), 4)
            if event_counter.get("workflow_started", 0) else None
        ),
        "avg_workflow_latency_ms": avg(workflow_latency),

        "task_total": tasks_total,
        "task_done": task_done,
        "task_failed": task_failed,
        "task_completion_rate": round(task_done / tasks_total, 4) if tasks_total else None,
        "avg_task_latency_ms": avg(task_latency),

        "subtask_total": subtasks_total,
        "subtask_done": subtask_done,
        "subtask_failed": subtask_failed,
        "subtask_completion_rate": round(subtask_done / subtasks_total, 4) if subtasks_total else None,
        "avg_subtask_latency_ms": avg(subtask_latency),

        "tool_exec_total": plugin_started,
        "tool_success_rate": round(plugin_completed / plugin_started, 4) if plugin_started else None,
        "tool_block_rate": round(plugin_blocked / plugin_started, 4) if plugin_started else None,
        "tool_skip_rate": round(plugin_skipped / plugin_started, 4) if plugin_started else None,
        "tool_approval_rate": round(plugin_needs_approval / plugin_started, 4) if plugin_started else None,
        "tool_error_rate": round(plugin_error / plugin_started, 4) if plugin_started else None,
        "avg_plugin_latency_ms": avg(plugin_latency),

        "recovery_decided": recovery_decided,
        "recovery_retry": recovery_retry,
        "recovery_success": recovery_success,
        "recovery_exhausted": recovery_exhausted,
        "recovery_kind_distribution": dict(recovery_kind_counter),
        "recovery_success_rate": recovery_success_rate,
        "avg_recovery_latency_ms": avg(recovery_latency),

        "memory_items": memory_items,
        "memory_updated_count": event_counter.get("memory_updated", 0),
        "context_updated_count": event_counter.get("context_updated", 0),
        "context_turns": context_turns,
        "assistant_output_count": event_counter.get("assistant_output", 0),
        "avg_assistant_output_len": avg(assistant_output_lens),

        "plugin_kind_counter": dict(plugin_kind_counter),
        "plugin_name_counter": dict(plugin_counter),

        "static_code_capabilities": static_caps,
    }
    return metrics

def render_markdown(m):
    lines = []
    lines.append("# Agent 层面量化指标")
    lines.append("")
    lines.append("## 运行概况")
    lines.append(f"- Hook 事件数：{m['hook_event_count']}")
    lines.append(f"- workflow 完成率：{m['workflow_completion_rate']}")
    lines.append(f"- 平均 workflow 耗时（ms）：{m['avg_workflow_latency_ms']}")
    lines.append(f"- task 完成率：{m['task_completion_rate']}")
    lines.append(f"- 平均 task 耗时（ms）：{m['avg_task_latency_ms']}")
    lines.append(f"- subtask 完成率：{m['subtask_completion_rate']}")
    lines.append(f"- 平均 subtask 耗时（ms）：{m['avg_subtask_latency_ms']}")
    lines.append("")
    lines.append("## 工具调用")
    lines.append(f"- 工具调用总次数：{m['tool_exec_total']}")
    lines.append(f"- 工具成功率：{m['tool_success_rate']}")
    lines.append(f"- 工具阻断率：{m['tool_block_rate']}")
    lines.append(f"- 工具跳过率：{m['tool_skip_rate']}")
    lines.append(f"- 工具审批率：{m['tool_approval_rate']}")
    lines.append(f"- 工具错误率：{m['tool_error_rate']}")
    lines.append(f"- 平均 plugin 耗时（ms）：{m['avg_plugin_latency_ms']}")
    lines.append("")
    lines.append("## 恢复能力")
    lines.append(f"- recovery 决策次数：{m['recovery_decided']}")
    lines.append(f"- recovery retry 次数：{m['recovery_retry']}")
    lines.append(f"- recovery 成功率：{m['recovery_success_rate']}")
    lines.append(f"- 平均 recovery 耗时（ms）：{m['avg_recovery_latency_ms']}")
    lines.append(f"- recovery 策略分布：{m['recovery_kind_distribution']}")
    lines.append("")
    lines.append("## 记忆 / 上下文")
    lines.append(f"- memory 条目数：{m['memory_items']}")
    lines.append(f"- memory 更新次数：{m['memory_updated_count']}")
    lines.append(f"- context 更新次数：{m['context_updated_count']}")
    lines.append(f"- context turn 数：{m['context_turns']}")
    lines.append(f"- assistant 输出次数：{m['assistant_output_count']}")
    lines.append(f"- 平均 assistant 输出长度：{m['avg_assistant_output_len']}")
    lines.append("")
    lines.append("## 代码结构量化")
    caps = m["static_code_capabilities"]
    lines.append(f"- 默认 skill 数：{caps['default_skill_count']}")
    lines.append(f"- Vision Bridge 工具数：{caps['vision_bridge_tool_count']}")
    lines.append(f"- Vision Bridge HTTP 接口数：{caps['vision_bridge_endpoint_count']}")
    lines.append(f"- 恢复策略数：{caps['recovery_strategy_count']}")
    lines.append("")
    lines.append("## 可直接粘到简历里的写法")
    lines.append(f"- 搭建 Agent Runtime，工具调用成功率达到 **{m['tool_success_rate']}**，任务完成率达到 **{m['task_completion_rate']}**。")
    lines.append(f"- 通过 recovery 机制（compact/backoff/continue/fail）支持长链路任务稳定执行，recovery 成功率达到 **{m['recovery_success_rate']}**。")
    lines.append(f"- 全链路平均 workflow 耗时 **{m['avg_workflow_latency_ms']} ms**，平均 subtask 耗时 **{m['avg_subtask_latency_ms']} ms**。")
    lines.append(f"- 已接入 **{caps['vision_bridge_endpoint_count']}** 个 Vision Bridge 接口，形成标准化视觉结果读取链路。")
    return "\n".join(lines)

def main():
    parser = argparse.ArgumentParser(description="Collect agent resume metrics")
    parser.add_argument("--repo-root", type=str, default=".")
    parser.add_argument("--out-json", type=str, default="agent_resume_metrics.json")
    parser.add_argument("--out-md", type=str, default="agent_resume_metrics.md")
    args = parser.parse_args()

    metrics = collect_agent_metrics(Path(args.repo_root))
    Path(args.out_json).write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(args.out_md).write_text(render_markdown(metrics), encoding="utf-8")

    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"\nwritten: {args.out_json}")
    print(f"written: {args.out_md}")

if __name__ == "__main__":
    main()