from __future__ import annotations

import os
import uuid
import shutil
import gc
import time
from pathlib import Path
from typing import List, Optional, Dict, Any

from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.services.rag.file_ingest import extract_text_from_file, truncate_text, preview_text
from app.services.rag.langchain_rag import LangChainRAGEngine

# =========================
# 1. 基础配置
# =========================
ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")

UPLOAD_DIR = ROOT_DIR / ".kode" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

CHUNKS_PATH = os.getenv("CHUNKS_PATH", "data/chunks/chunks.jsonl")
TOP_K_DEFAULT = int(os.getenv("TOP_K", "5"))
MAX_FILE_COUNT = int(os.getenv("MAX_FILE_COUNT", "8"))
MAX_FILE_CHARS = int(os.getenv("MAX_FILE_CHARS", "12000"))
MAX_TOTAL_CONTEXT_CHARS = int(os.getenv("MAX_TOTAL_CONTEXT_CHARS", "50000"))

RAG_DB_DIR = os.getenv("RAG_DB_DIR", str(ROOT_DIR / ".kode" / "chroma_rag"))
KG_TRIPLES_PATH = os.getenv("KG_TRIPLES_PATH", str(ROOT_DIR / "data" / "knowhub" / "kg" / "triples.json"))

_ENGINE: LangChainRAGEngine | None = None

app = FastAPI(title="知枢 KnowHub RAG API", version="1.0.0")

# =========================
# 2. 请求模型
# =========================
class RagAskRequest(BaseModel):
    query: str
    top_k: int | None = None
    show_context: bool = True

# =========================
# 3. 引擎与工具函数
# =========================
def get_engine() -> LangChainRAGEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = LangChainRAGEngine(
            persist_dir=RAG_DB_DIR,
            top_k=TOP_K_DEFAULT,
            kg_triples_path=KG_TRIPLES_PATH,
        )
    return _ENGINE

def reset_engine() -> None:
    global _ENGINE
    _ENGINE = None

def safe_filename(name: str) -> str:
    name = Path(name).name
    return name.replace(" ", "_")

def make_upload_path(original_name: str) -> Path:
    file_id = uuid.uuid4().hex[:12]
    return UPLOAD_DIR / f"{file_id}__{safe_filename(original_name)}"

def compact_join(blocks: List[str], max_chars: int) -> str:
    joined = "\n\n".join([b for b in blocks if b.strip()])
    return truncate_text(joined, max_chars)

def remove_path(path: Path, retries: int = 5, delay: float = 0.25) -> bool:
    """
    带重试删除，解决 Windows 文件锁问题。
    """
    if not path.exists():
        return False

    last_err: Exception | None = None

    for _ in range(retries):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            return True
        except Exception as e:
            last_err = e
            time.sleep(delay)

    if last_err is not None:
        raise last_err
    return False

def clear_rag_storage() -> Dict[str, Any]:
    """
    清空 RAG 相关缓存：
    - 先释放引擎，避免 Windows 文件锁
    - 再删除向量库目录 RAG_DB_DIR
    - 再删除上传目录 UPLOAD_DIR
    """
    global _ENGINE

    removed = []
    rag_dir = Path(RAG_DB_DIR)
    upload_dir = Path(UPLOAD_DIR)

    old_engine = _ENGINE
    _ENGINE = None

    try:
        if old_engine is not None:
            vs = getattr(old_engine, "vectorstore", None)
            client = getattr(vs, "_client", None)
            if client is not None and hasattr(client, "close"):
                try:
                    client.close()
                except Exception:
                    pass
    finally:
        del old_engine
        gc.collect()
        time.sleep(0.3)

    if remove_path(rag_dir):
        removed.append(str(rag_dir))

    if remove_path(upload_dir):
        removed.append(str(upload_dir))

    upload_dir.mkdir(parents=True, exist_ok=True)

    return {
        "ok": True,
        "removed": removed,
        "rag_db_dir": str(rag_dir),
        "upload_dir": str(upload_dir),
        "message": "知识库与上传缓存已清空，RAG 引擎已重置。",
    }

async def process_uploads(files: List[UploadFile]) -> List[Dict[str, Any]]:
    if len(files) > MAX_FILE_COUNT:
        raise HTTPException(status_code=400, detail=f"最多允许上传 {MAX_FILE_COUNT} 个文件")

    results: List[Dict[str, Any]] = []

    for f in files:
        raw = await f.read()
        original_name = f.filename or "unknown"

        if not raw:
            results.append({
                "original_name": original_name,
                "saved_path": "",
                "file_size": 0,
                "file_type": "empty",
                "text": "",
                "text_preview": "",
                "warning": "空文件",
                "ok": False,
            })
            continue

        save_path = make_upload_path(original_name)
        save_path.write_bytes(raw)

        extracted = extract_text_from_file(save_path)
        text = extracted.get("text", "")
        warning = extracted.get("warning", "")
        ok = bool(extracted.get("ok", False))

        results.append({
            "original_name": original_name,
            "saved_path": str(save_path),
            "file_size": len(raw),
            "file_type": extracted.get("file_type", "unknown"),
            "text": truncate_text(text, MAX_FILE_CHARS),
            "text_preview": preview_text(text, 1500),
            "warning": warning,
            "ok": ok,
        })

    return results

def ingest_uploaded_files(file_items: List[Dict[str, Any]]) -> Dict[str, Any]:
    saved_paths = [
        item["saved_path"]
        for item in file_items
        if item.get("ok") and item.get("saved_path")
    ]

    if not saved_paths:
        return {
            "ok": True,
            "files_total": len(file_items),
            "files_ok": 0,
            "chunks_total": 0,
            "vector_count": 0,
            "bm25_count": 0,
            "results": [],
            "warning": "没有可入库文件",
        }

    engine = get_engine()
    return engine.ingest_files(saved_paths)

def run_engine(question: str, top_k: Optional[int] = None) -> Dict[str, Any]:
    if top_k is None:
        top_k = TOP_K_DEFAULT

    engine = get_engine()
    return engine.answer(question, top_k=top_k)

# =========================
# 4. 页面
# =========================
@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse(
        """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>知枢 KnowHub 问答面板</title>
  <style>
    body { margin:0; font-family: Arial, "Microsoft YaHei", sans-serif; background:#0b1020; color:#eaf0ff; }
    .wrap { max-width: 1380px; margin: 0 auto; padding: 24px; }
    .top { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom: 16px; }
    h1 { margin:0; font-size: 28px; }
    .badge { padding:10px 14px; border-radius:999px; background:#133; border:1px solid #264; color:#9ef0c0; }
    .grid { display:grid; grid-template-columns: 420px 1fr; gap: 16px; }
    .card { background:#11192f; border:1px solid #243155; border-radius:16px; padding:16px; }
    label { display:block; color:#aab6d8; font-size: 13px; margin:10px 0 6px; }
    textarea, input[type="number"] { width:100%; box-sizing:border-box; background:#0c1428; color:#fff; border:1px solid #2c3b66; border-radius:10px; padding:12px; }
    textarea { min-height: 170px; resize: vertical; }
    input[type="file"] { width:100%; color:#d8e2ff; }
    .btns { display:flex; gap:10px; margin-top: 14px; flex-wrap: wrap; }
    button { border:0; border-radius:10px; padding:12px 16px; cursor:pointer; font-weight:700; }
    .primary { background: linear-gradient(135deg,#5a88ff,#7a5cff); color:#fff; flex:1; }
    .secondary { background:#1a2542; color:#fff; border:1px solid #2c3b66; }
    .status { margin-top:12px; min-height: 22px; color:#9fb0d0; }
    .ok { color:#46d17c; } .err { color:#ff6b6b; } .warn { color:#ffcc66; }
    pre { white-space: pre-wrap; word-break: break-word; background:#0c1428; border:1px solid #2c3b66; border-radius:12px; padding:14px; margin:0; line-height:1.6; }
    details { margin-top: 12px; border:1px solid #2c3b66; border-radius:12px; overflow:hidden; background:#0c1428; }
    summary { cursor:pointer; padding:12px 14px; background:#101a33; }
    .body { padding: 12px 14px; }
    .kv { display:grid; grid-template-columns: 140px 1fr; gap: 8px 12px; font-size: 14px; margin-bottom: 10px; }
    .k { color:#9fb0d0; } .v { word-break: break-all; }
    .filelist { margin-top:10px; border:1px solid #2c3b66; border-radius:12px; padding:12px; background:#0c1428; }
    .small { color:#9fb0d0; font-size:12px; }
    .pill { display:inline-block; padding:2px 8px; border-radius:999px; border:1px solid #2c3b66; background:#101a33; color:#cfe0ff; font-size:12px; margin-left:8px; }
    .scoregrid { display:grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap:8px; margin-top:8px; }
    .scorebox { background:#101a33; border:1px solid #2c3b66; border-radius:10px; padding:8px 10px; font-size:12px; color:#cfe0ff; }
    .scorebox b { color:#fff; }
    @media (max-width: 1100px) { .grid { grid-template-columns:1fr; } .scoregrid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1>知枢 KnowHub 多模态 RAG 问答面板</h1>
        <div class="small">混合检索（BM25 + 向量 + 重排序）+ 知识图谱关联溯源，支持文本 / Word / Excel / PDF / 图片 OCR</div>
      </div>
      <div class="badge" id="healthBadge">检查中...</div>
    </div>

    <div class="grid">
      <div class="card">
        <label>问题</label>
        <textarea id="query">总结这份资料</textarea>

        <label>上传文件</label>
        <input id="files" type="file" multiple />
        <div class="small">可以多选文件；如果选择文件，会先入库，再执行检索问答。</div>
        <div class="filelist" id="selectedFiles">未选择文件</div>

        <label>Top K</label>
        <input id="top_k" type="number" min="1" max="20" value="5" />

        <label style="display:flex;align-items:center;gap:8px;margin-top:12px;">
          <input id="show_context" type="checkbox" checked />
          显示上下文
        </label>

        <div class="btns">
          <button class="primary" id="askBtn">开始问答</button>
          <button class="secondary" id="clearBtn">清空</button>
          <button class="secondary" id="clearKbBtn">清空知识库</button>
        </div>

        <div class="status" id="status"></div>
      </div>

      <div class="card">
        <div class="kv">
          <div class="k">answer_mode</div><div class="v" id="answerMode">-</div>
          <div class="k">model_used</div><div class="v" id="modelUsed">-</div>
          <div class="k">warning</div><div class="v" id="warning">-</div>
          <div class="k">vector_count</div><div class="v" id="vectorCount">-</div>
          <div class="k">bm25_count</div><div class="v" id="bm25Count">-</div>
          <div class="k">reranker</div><div class="v" id="rerankerInfo">-</div>
          <div class="k">知识图谱</div><div class="v" id="kgInfo">-</div>
          <div class="k">bm25_tokens</div><div class="v" id="bm25Tokens">-</div>
        </div>

        <details open>
          <summary>最终答案</summary>
          <div class="body"><pre id="answer">-</pre></div>
        </details>

        <details open>
          <summary>检索结果</summary>
          <div class="body" id="retrieved">-</div>
        </details>

        <details open>
          <summary>知识图谱关联</summary>
          <div class="body" id="kgPanel">-</div>
        </details>

        <details>
          <summary>上下文</summary>
          <div class="body"><pre id="context">-</pre></div>
        </details>

        <details>
          <summary>上传文件解析</summary>
          <div class="body" id="uploadedFiles">-</div>
        </details>

        <details>
          <summary>入库结果</summary>
          <div class="body" id="ingestReport">-</div>
        </details>
      </div>
    </div>
  </div>

<script>
const el = (id) => document.getElementById(id);

function setStatus(text, kind='') {
  const s = el('status');
  s.className = 'status ' + kind;
  s.textContent = text;
}

function setHealth(ok, text) {
  const b = el('healthBadge');
  b.textContent = text;
  b.style.background = ok ? '#143a2d' : '#3a1a1a';
  b.style.color = ok ? '#9ef0c0' : '#ffb0b0';
  b.style.border = ok ? '1px solid #2f6' : '1px solid #f77';
}

function escapeHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function fmt(n) {
  if (n === null || n === undefined || n === '') return '-';
  if (typeof n === 'number') return Number.isInteger(n) ? String(n) : n.toFixed(4);
  return String(n);
}

function renderRetrieved(items) {
  const box = el('retrieved');
  if (!items || !items.length) {
    box.innerHTML = '-';
    return;
  }

  box.innerHTML = items.map((x, i) => {
    const hasScores = ['bm25_score', 'vector_score', 'rerank_score', 'final_score'].some(k => x[k] !== undefined && x[k] !== null);
    return `
      <div style="border:1px solid #2c3b66;border-radius:12px;padding:12px;margin-bottom:10px;background:#0c1428;">
        <div style="display:flex;justify-content:space-between;gap:10px;align-items:flex-start;">
          <div>
            <div><b>#${i+1}</b> ${escapeHtml(x.file_name || x.source_name || x.name || '')}${x.kg_expanded ? '<span class="pill" style="color:#9ef0c0;border-color:#2f6;">图谱补全</span>' : ''}</div>
            <div class="small">chunk_id: ${escapeHtml(x.chunk_id || '-')}</div>
            <div class="small">file_type: ${escapeHtml(x.file_type || '-')}</div>
            <div class="small">source_path: ${escapeHtml(x.source_path || '')}</div>
          </div>
          <div class="pill">final: ${escapeHtml(fmt(x.final_score))}</div>
        </div>

        ${hasScores ? `
          <div class="scoregrid">
            <div class="scorebox"><b>BM25</b><br/>${escapeHtml(fmt(x.bm25_score))}</div>
            <div class="scorebox"><b>Vector</b><br/>${escapeHtml(fmt(x.vector_score))}</div>
            <div class="scorebox"><b>Rerank</b><br/>${escapeHtml(x.rerank_score === null || x.rerank_score === undefined ? '-' : fmt(x.rerank_score))}</div>
            <div class="scorebox"><b>Final</b><br/>${escapeHtml(fmt(x.final_score))}</div>
          </div>
        ` : ''}

        <pre style="margin-top:10px;">${escapeHtml(x.text_preview || x.content || x.text || '')}</pre>
      </div>
    `;
  }).join('');
}

function renderKg(kg) {
  const box = el('kgPanel');
  if (!kg || !kg.enabled) { box.innerHTML = '-'; return; }
  const neighbors = Array.isArray(kg.neighbors) ? kg.neighbors : [];
  const entities = Array.isArray(kg.entities) ? kg.entities : [];
  const documents = Array.isArray(kg.documents) ? kg.documents : [];

  const head = entities.length
    ? `识别到实体：${entities.map(e => escapeHtml(e.name)).join('、')}`
    : '未在图谱中识别到与问题相关的实体。';
  const docLine = documents.length
    ? `<div class="small" style="margin-top:8px;">图谱关联文档：${documents.map(d => escapeHtml(d.name)).join('、')}</div>`
    : '';

  if (!neighbors.length) {
    box.innerHTML = `<div>${head}</div>${docLine}`;
    return;
  }
  const blocks = neighbors.map(n => {
    if (!n.found) return '';
    const ent = n.entity || {};
    const nbrs = (n.neighbors || []).map(b =>
      `<span class="pill">${escapeHtml(b.relation)} → ${escapeHtml(b.name)} (${escapeHtml(b.type)})</span>`
    ).join(' ');
    const docs = (n.docs || []).map(d => escapeHtml(d.name)).join('、');
    return `
      <div style="border:1px solid #2c3b66;border-radius:12px;padding:12px;margin-bottom:10px;background:#0c1428;">
        <div><b>${escapeHtml(ent.name || '')}</b> <span class="pill">${escapeHtml(ent.type || '')}</span></div>
        <div style="margin-top:8px;">${nbrs}</div>
        ${docs ? `<div class="small" style="margin-top:8px;">关联文档：${docs}</div>` : ''}
      </div>`;
  }).join('');
  box.innerHTML = `<div>${head}</div>${docLine}${blocks || '<div class="small" style="margin-top:8px;">未查询到图谱节点。</div>'}`;
}

function renderKgInfo(eng) {
  if (!eng) return;
  el('kgInfo').textContent = eng.kg_enabled
    ? `已加载 | 节点=${(eng.kg_stats && eng.kg_stats.node_count) ?? '-'} 边=${(eng.kg_stats && eng.kg_stats.edge_count) ?? '-'}`
    : `未启用 | ${eng.kg_error || '-'}`;
}

function renderUploadedFiles(items) {
  const box = el('uploadedFiles');
  if (!items || !items.length) {
    box.innerHTML = '-';
    return;
  }
  box.innerHTML = items.map((x, i) => `
    <div style="border:1px solid #2c3b66;border-radius:12px;padding:12px;margin-bottom:10px;background:#0c1428;">
      <div><b>#${i+1}</b> ${escapeHtml(x.original_name || '')}</div>
      <div class="small">
        file_type: ${escapeHtml(x.file_type || '')} |
        size: ${escapeHtml(x.file_size ?? 0)} bytes |
        ok: ${escapeHtml(x.ok ?? false)}
      </div>
      <div class="small">warning: ${escapeHtml(x.warning || '-')}</div>
      <div class="small">saved_path: ${escapeHtml(x.saved_path || '-')}</div>
      <pre style="margin-top:10px;">${escapeHtml(x.text_preview || '')}</pre>
    </div>
  `).join('');
}

function renderIngestReport(report) {
  const box = el('ingestReport');
  if (!report || Object.keys(report).length === 0) {
    box.innerHTML = '-';
    return;
  }

  const results = Array.isArray(report.results) ? report.results : [];
  box.innerHTML = `
    <div style="margin-bottom:12px;">
      <div class="small">ok: ${escapeHtml(report.ok ?? true)}</div>
      <div class="small">files_total: ${escapeHtml(report.files_total ?? 0)}</div>
      <div class="small">files_ok: ${escapeHtml(report.files_ok ?? 0)}</div>
      <div class="small">chunks_total: ${escapeHtml(report.chunks_total ?? 0)}</div>
      <div class="small">vector_count: ${escapeHtml(report.vector_count ?? '-')}</div>
      <div class="small">bm25_count: ${escapeHtml(report.bm25_count ?? '-')}</div>
      <div class="small">warning: ${escapeHtml(report.warning || '-')}</div>
    </div>
    ${results.length ? results.map((x, i) => `
      <div style="border:1px solid #2c3b66;border-radius:12px;padding:12px;margin-bottom:10px;background:#0c1428;">
        <div><b>#${i+1}</b> ${escapeHtml(x.file_path || x.original_name || '')}</div>
        <div class="small">ok: ${escapeHtml(x.ok ?? false)} | file_type: ${escapeHtml(x.file_type || '-')} | chunks: ${escapeHtml(x.chunks ?? 0)}</div>
        <div class="small">warning: ${escapeHtml(x.warning || '-')}</div>
      </div>
    `).join('') : '<div class="small">无明细结果</div>'}
  `;
}

async function checkHealth() {
  try {
    const r = await fetch('/health');
    const data = await r.json();
    if (data.ok) setHealth(true, '服务正常');
    else setHealth(false, '服务异常');

    const eng = data.engine || {};
    el('rerankerInfo').textContent = eng.reranker_enabled
      ? `已加载 | model=${eng.reranker_model || '-'}`
      : `未加载 | ${eng.reranker_error || 'unknown'}`;

    renderKgInfo(eng);
    const sample = Array.isArray(eng.bm25_sample_tokens) ? eng.bm25_sample_tokens : [];
    el('bm25Tokens').textContent = sample.length ? sample.join(' / ') : '-';
  } catch (e) {
    setHealth(false, '服务不可用');
  }
}

function selectedFilesText() {
  const files = el('files').files;
  if (!files || !files.length) return '未选择文件';
  return Array.from(files).map(f => `${f.name} (${f.size} bytes)`).join('<br/>');
}

el('files').addEventListener('change', () => {
  el('selectedFiles').innerHTML = selectedFilesText();
});

async function ask() {
  const query = el('query').value.trim();
  const top_k = Number(el('top_k').value || 5);
  const show_context = el('show_context').checked;
  const files = el('files').files;

  if (!query) {
    setStatus('请输入问题。', 'warn');
    return;
  }

  el('askBtn').disabled = true;
  setStatus('请求中...', '');

  try {
    let resp;
    let data;

    if (files && files.length > 0) {
      const form = new FormData();
      form.append('query', query);
      form.append('top_k', String(top_k));
      form.append('show_context', String(show_context));
      for (const f of files) form.append('files', f);
      resp = await fetch('/rag/ask_with_files', { method: 'POST', body: form });
      data = await resp.json();
    } else {
      resp = await fetch('/rag/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query, top_k, show_context }),
      });
      data = await resp.json();
    }

    if (!resp.ok) throw new Error(data.detail || '请求失败');

    el('answerMode').textContent = data.answer_mode ?? '-';
    el('modelUsed').textContent = data.model_used ?? '-';
    el('warning').textContent = data.warning || '-';
    el('vectorCount').textContent = data.vector_count ?? '-';
    el('bm25Count').textContent = data.bm25_count ?? '-';
    el('answer').textContent = data.answer ?? '-';
    el('context').textContent = data.context || '-';

    renderRetrieved(data.retrieved || []);
    renderKg(data.kg || {});
    renderUploadedFiles(data.uploaded_files || []);
    renderIngestReport(data.ingest_report || {});

    if (data.engine) {
      const eng = data.engine;
      el('rerankerInfo').textContent = eng.reranker_enabled
        ? `已加载 | model=${eng.reranker_model || '-'}`
        : `未加载 | ${eng.reranker_error || 'unknown'}`;
      renderKgInfo(eng);

      const sample = Array.isArray(eng.bm25_sample_tokens) ? eng.bm25_sample_tokens : [];
      el('bm25Tokens').textContent = sample.length ? sample.join(' / ') : '-';
    }

    setStatus('问答完成。', 'ok');
  } catch (e) {
    setStatus('请求失败：' + e.message, 'err');
  } finally {
    el('askBtn').disabled = false;
  }
}

async function clearKnowledgeBase() {
  if (!confirm('确定要清空知识库吗？这会删除向量库和上传缓存。')) {
    return;
  }

  try {
    const resp = await fetch('/rag/clear', { method: 'POST' });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || '清空失败');

    setStatus('知识库已清空。', 'ok');
    el('retrieved').innerHTML = '-';
    el('context').textContent = '-';
    el('answer').textContent = '-';
    el('ingestReport').innerHTML = '-';
    el('uploadedFiles').innerHTML = '-';
    el('warning').textContent = '-';
    el('vectorCount').textContent = '0';
    el('bm25Count').textContent = '0';
    el('rerankerInfo').textContent = '-';
    el('kgInfo').textContent = '-';
    el('kgPanel').innerHTML = '-';
    el('bm25Tokens').textContent = '-';
  } catch (e) {
    setStatus('清空知识库失败：' + e.message, 'err');
  }
}

function clearAll() {
  el('query').value = '';
  el('files').value = '';
  el('selectedFiles').innerHTML = '未选择文件';
  el('answerMode').textContent = '-';
  el('modelUsed').textContent = '-';
  el('warning').textContent = '-';
  el('vectorCount').textContent = '-';
  el('bm25Count').textContent = '-';
  el('rerankerInfo').textContent = '-';
  el('kgInfo').textContent = '-';
  el('bm25Tokens').textContent = '-';
  el('answer').textContent = '-';
  el('context').textContent = '-';
  el('retrieved').innerHTML = '-';
  el('kgPanel').innerHTML = '-';
  el('uploadedFiles').innerHTML = '-';
  el('ingestReport').innerHTML = '-';
  setStatus('已清空。', '');
}

el('askBtn').addEventListener('click', ask);
el('clearBtn').addEventListener('click', clearAll);
el('clearKbBtn').addEventListener('click', clearKnowledgeBase);
el('query').addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') ask();
});

checkHealth();
</script>
</body>
</html>
        """
    )

# =========================
# 5. API
# =========================
@app.get("/health")
def health():
    engine = get_engine()
    engine_health = engine.health()

    return {
        "ok": True,
        "service": "rag_api_langchain",
        "rag_db_dir": str(RAG_DB_DIR),
        "top_k": TOP_K_DEFAULT,
        "upload_dir": str(UPLOAD_DIR),
        "hybrid_retrieval": True,
        "features": {
            "bm25": True,
            "vector": True,
            "rerank": True,
        },
        "engine": engine_health,
    }

@app.post("/admin/llm/reload")
def reload_llm_config():
    """仅用于本机启动中心热切换模型配置，不返回 API Key。"""
    engine = get_engine()
    return engine.reload_llm()

@app.get("/kg/stats")
def kg_stats():
    engine = get_engine()
    if engine.kg_store is None:
        return {"enabled": False, "error": engine.kg_error}
    return {"enabled": True, "stats": engine.kg_store.stats(), "graph": engine.kg_store.export()}

@app.get("/kg/query")
def kg_query(entity: str, hops: int = 1):
    engine = get_engine()
    if engine.kg_store is None:
        raise HTTPException(status_code=404, detail="知识图谱未启用")
    return engine.kg_store.query(entity, hops=max(1, min(int(hops), 3)))

@app.post("/rag/clear")
def rag_clear():
    try:
        result = clear_rag_storage()
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"清空失败: {e}")

@app.post("/rag/ask")
def rag_ask(req: RagAskRequest):
    result = run_engine(req.query, top_k=req.top_k)

    return {
        "ok": True,
        "query": result.get("query", req.query),
        "answer_mode": result.get("answer_mode", "hybrid_bm25_vector_rerank"),
        "answer": result.get("answer", ""),
        "retrieved": result.get("retrieved", []),
        "context": result.get("context", "") if req.show_context else "",
        "model_used": result.get("model_used", ""),
        "warning": result.get("warning", ""),
        "kg": result.get("kg", {}),
        "vector_count": result.get("vector_count", None),
        "bm25_count": result.get("bm25_count", None),
        "engine": get_engine().health(),
        "uploaded_files": [],
        "ingest_report": {},
    }

@app.post("/rag/upload")
async def rag_upload(files: List[UploadFile] = File(...)):
    if not files:
        raise HTTPException(status_code=400, detail="未选择文件")

    items = await process_uploads(files)
    ingest_report = ingest_uploaded_files(items)

    return {
        "ok": True,
        "count": len(items),
        "files": items,
        "ingest_report": ingest_report,
    }

@app.post("/rag/ask_with_files")
async def rag_ask_with_files(
    query: str = Form(...),
    top_k: int = Form(TOP_K_DEFAULT),
    show_context: bool = Form(True),
    files: List[UploadFile] = File(default=[]),
):
    uploaded_files: List[Dict[str, Any]] = []
    ingest_report: Dict[str, Any] = {
        "ok": True,
        "files_total": 0,
        "files_ok": 0,
        "chunks_total": 0,
        "vector_count": 0,
        "bm25_count": 0,
        "results": [],
        "warning": "",
    }

    if files:
        uploaded_files = await process_uploads(files)
        ingest_report = ingest_uploaded_files(uploaded_files)

    result = run_engine(query, top_k=top_k)

    return {
        "ok": True,
        "query": query,
        "augmented_query": query,
        "answer_mode": result.get("answer_mode", "hybrid_bm25_vector_rerank"),
        "answer": result.get("answer", ""),
        "retrieved": result.get("retrieved", []),
        "context": result.get("context", "") if show_context else "",
        "model_used": result.get("model_used", ""),
        "warning": result.get("warning", ""),
        "kg": result.get("kg", {}),
        "vector_count": result.get("vector_count", None),
        "bm25_count": result.get("bm25_count", None),
        "engine": get_engine().health(),
        "uploaded_files": uploaded_files,
        "ingest_report": ingest_report,
    }
